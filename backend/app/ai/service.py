"""Orchestration: question → intent (LLM or rules) → validated params → read-only query → answer."""
from __future__ import annotations

import logging
import time
from datetime import date, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai.intents import CATALOG, Ctx, catalog_for_llm, compile_sql
from app.ai.llm import LLMProvider
from app.ai.parser import parse
from app.core.config import get_settings
from app.core.deps import CurrentUser
from app.db.session import engine
from app.models import AIQueryLog
from app.services.analytics import data_as_of

SUGGESTIONS = [
    "Сколько животных находится в группе Сухостой?",
    "Покажи коров с осложнениями при последнем отёле.",
    "Какие животные имеют неполную историю?",
    "Покажи животных, которые были перемещены в госпиталь за последний месяц.",
    "Какие коровы имеют высокий уровень соматических клеток в последних измерениях?",
    "Сколько осеменений было зарегистрировано в текущем году?",
    "Покажи животных с отсутствующей родословной.",
    "Какая оплодотворяемость в 2025 году?",
    "Сколько коров выбраковано в 2025 году?",
    "Топ-10 коров по удою",
]


_engine_cache: dict[str, Engine] = {}


def _ai_engine() -> Engine:
    """Optionally a separate connection with a read-only database role (AI_DATABASE_URL)."""
    url = get_settings().ai_database_url
    if not url:
        return engine
    if url not in _engine_cache:
        _engine_cache[url] = create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)
    return _engine_cache[url]


def assert_read_only(sql: str) -> None:
    """Defence in depth: the SQL comes from our own builders, but verify anyway."""
    import re

    low = sql.lower()
    if not low.lstrip().startswith(("select", "with")):
        raise ValueError("Разрешены только запросы SELECT")
    if ";" in low.strip().rstrip(";"):
        raise ValueError("Несколько инструкций запрещены")
    for w in ("insert", "update", "delete", "drop", "alter", "truncate", "grant", "revoke", "create", "copy", "users", "audit_logs"):
        if re.search(rf"\b{w}\b", low):
            raise ValueError(f"Запрещённая операция или объект: {w}")
    if "password" in low:
        raise ValueError("Доступ к учётным данным запрещён")


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if hasattr(v, "__float__") and not isinstance(v, (int, float, bool)):
        return float(v)
    return v


def answer(db: Session, user: CurrentUser, question: str) -> dict[str, Any]:
    s = get_settings()
    t0 = time.monotonic()
    as_of = data_as_of(db)
    llm = LLMProvider()
    engine_used = "rules"
    parsed: tuple[str, dict] | None = None
    notes: list[str] = []
    if llm.enabled:
        res = llm.extract_intent(question, catalog_for_llm(user.permissions), as_of.isoformat())
        if res and res.get("intent") in CATALOG:
            parsed = (res["intent"], res.get("params") or {})
            engine_used = f"llm:{llm.model}"
        elif res and res.get("intent") == "unknown":
            engine_used = f"llm:{llm.model}"
        else:
            notes.append("Внешняя модель недоступна — использован встроенный разбор запросов.")
    if parsed is None and not engine_used.startswith("llm"):
        parsed = parse(question, as_of)
    log = AIQueryLog(user_id=user.id, question=question[:2000], engine=engine_used, status="unknown")
    if parsed is None:
        log.status = "not_understood"
        db.add(log)
        db.commit()
        return {"status": "not_understood", "engine": engine_used,
                "answer": "Не удалось уверенно сопоставить вопрос с доступными запросами. Я отвечаю только на вопросы о данных учёта "
                          "и не делаю прогнозов и диагнозов. Попробуйте переформулировать или выберите один из примеров.",
                "suggestions": SUGGESTIONS[:5], "notes": notes}
    name, raw_params = parsed
    intent = CATALOG[name]
    if not user.has(intent.permission):
        log.status, log.intent = "forbidden", {"intent": name}
        db.add(log)
        db.commit()
        return {"status": "forbidden", "engine": engine_used, "intent": name,
                "answer": "Этот запрос относится к данным, недоступным для вашей роли.", "notes": notes}
    try:
        params = intent.params(**{k: v for k, v in raw_params.items() if v is not None})
    except ValidationError as e:
        log.status, log.intent = "invalid_params", {"intent": name, "params": raw_params}
        db.add(log)
        db.commit()
        return {"status": "invalid_params", "engine": engine_used, "intent": name,
                "answer": "Параметры запроса не прошли проверку: " + "; ".join(err["msg"] for err in e.errors()), "notes": notes}
    stmt, columns, title, intent_notes = intent.build(params, Ctx(as_of=as_of))
    stmt = stmt.limit(s.ai_max_rows + 1) if stmt._limit_clause is None else stmt
    sql = compile_sql(stmt)
    assert_read_only(sql)
    try:
        with _ai_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(s.ai_query_timeout_ms)}"))
            result = conn.execute(stmt)
            keys = list(result.keys())
            rows = [{k: _jsonable(v) for k, v in zip(keys, r)} for r in result.fetchall()]
            conn.rollback()
    except DBAPIError as e:
        timeout = "statement timeout" in str(e.orig or e).lower() or "canceling statement" in str(e.orig or e).lower()
        log.status, log.intent = ("timeout" if timeout else "db_error"), {"intent": name, "params": params.model_dump()}
        db.add(log)
        db.commit()
        logging.getLogger("boviid.ai").warning("AI query failed: %s", type(e).__name__)
        return {"status": "error", "engine": engine_used, "intent": name,
                "answer": ("Запрос выполнялся дольше допустимого и был остановлен. Сузьте период или условия." if timeout
                           else "Не удалось выполнить запрос к базе данных. Попробуйте позже."), "notes": notes}
    truncated = len(rows) > s.ai_max_rows
    rows = rows[: s.ai_max_rows]
    summary = summarize(name, title, rows, columns, truncated)
    dur = int((time.monotonic() - t0) * 1000)
    log.status, log.intent, log.row_count, log.duration_ms = "ok", {"intent": name, "params": params.model_dump()}, len(rows), dur
    db.add(log)
    db.commit()
    return {
        "status": "ok", "engine": engine_used, "intent": name, "intent_description": intent.description, "params": params.model_dump(),
        "title": title, "answer": summary, "columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated,
        "sql": sql, "tables": intent.tables, "notes": notes + intent_notes + [f"Данные актуальны на {as_of:%d.%m.%Y} (последняя дата записей)."],
        "duration_ms": dur,
    }


def summarize(name: str, title: str, rows: list[dict], columns: list[dict], truncated: bool) -> str:
    """Fact-only summaries built from the result set (no free-form generation)."""
    if not rows:
        return f"{title}: по данным учёта записей не найдено."
    if len(rows) == 1 and "count" in rows[0] and len(rows[0]) <= 2:
        extra = f" (у {rows[0]['animals']} животных)" if "animals" in rows[0] else ""
        return f"{title}: {rows[0]['count']}{extra}."
    if name == "conception_rate":
        r = rows[0]
        if not r.get("diagnosed"):
            return f"{title}: нет осеменений с внесённым результатом УЗИ — показатель не может быть рассчитан."
        return f"{title}: {r['rate']}% ({r['pregnant']} стельных из {r['diagnosed']} осеменений с результатом УЗИ; всего осеменений {r['inseminations']})."
    if name in ("group_distribution", "status_counts"):
        total = sum(r["count"] for r in rows)
        top = ", ".join(f"{r.get('group') or r.get('status')}: {r['count']}" for r in rows[:4])
        return f"{title}. Всего {total}. Наибольшие: {top}."
    if name == "diagnoses":
        total = sum(r["count"] for r in rows)
        return f"{title}: {total} записей, {len(rows)} различных диагнозов. Чаще всего: {rows[0]['diagnosis']} ({rows[0]['count']})."
    n = f"{len(rows)}{'+' if truncated else ''}"
    return f"{title}: найдено {n} {'запись' if len(rows) == 1 else 'записей'}." + (" Показаны первые результаты." if truncated else "")
