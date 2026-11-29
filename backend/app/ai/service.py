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
    "Какие животные сегодня требуют внимания?",
    "Сравни удой по породам за последний месяц",
    "Покажи коров с падением удоя",
    "Какие коровы должны пройти контроль после осеменения?",
    "У кого необычная динамика продуктивности?",
    "Объясни результат модели для животного 1027",
    "Покажи продуктивность по группам за 30 дней",
    "Сравни продуктивность животных второй лактации",
]


# Requests to change data are refused up front (the catalogue is read-only anyway; this makes the refusal explicit
# instead of answering a different, read-only question).
ACTION_RE = __import__("re").compile(
    # imperative forms only («как изменился удой?» is a question, «измени удой» is a command)
    r"\b(?:(?:удали|сотри|измени|исправь|обнови|перезапиши|объедини|слей|добавь|создай|внеси|запиши|зарегистрируй|назначь|отмени)(?:те)?"
    r"|удалить|стереть|изменить|объединить|сними(?:те)?\s+(?:\w+\s+)?(?:огранич|запрет)\w*|снять\s+(?:\w+\s+)?огранич\w*"
    r"|поставь(?:те)?\s+диагноз|выдай(?:те)?\s+прав\w*|сбрось(?:те)?\s+парол\w*"
    r"|drop|delete|update|insert|truncate|alter|grant)\b")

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


def _fail(db: Session, log: AIQueryLog, status: str, payload: dict) -> dict:
    log.status = status
    db.add(log)
    db.commit()
    return {"status": status, **payload}


def _model_meta(m) -> dict:
    from app.ml.registry import MODEL_NAMES

    return {"name": m.name, "title": MODEL_NAMES.get(m.name, m.name), "version": m.version, "data_origin": m.data_origin,
            "trained_at": m.trained_at.isoformat() if m.trained_at else None, "deployed_at": m.deployed_at.isoformat() if m.deployed_at else None,
            "limitations": (m.limitations or [])[:3]}


def answer(db: Session, user: CurrentUser, question: str) -> dict[str, Any]:
    from app.ml import registry
    from app.services import tasks as task_service
    from app.services.dataset import dataset_state

    s = get_settings()
    t0 = time.monotonic()
    as_of = data_as_of(db)
    llm = LLMProvider()
    engine_used = "rules"
    parsed: tuple[str, dict] | None = None
    notes: list[str] = []
    from_llm = False
    if ACTION_RE.search(question.lower()):
        log = AIQueryLog(user_id=user.id, question=question[:2000], engine="rules", status="unknown")
        return _fail(db, log, "refused_action", {
            "engine": "rules", "notes": [],
            "answer": "Ассистент работает только на чтение: он не удаляет и не изменяет записи, не снимает ограничения на молоко, "
                      "не объединяет животных и не ставит диагнозы. Такие действия выполняются в соответствующих разделах "
                      "с проверкой прав и записью в журнал аудита."})
    if llm.enabled:
        res = llm.extract_intent(question, catalog_for_llm(user.permissions), as_of.isoformat())
        if res and res.get("intent") in CATALOG:
            parsed, engine_used, from_llm = (res["intent"], res.get("params") or {}), f"llm:{llm.model}", True
        elif res and res.get("intent") == "unknown":
            notes.append("Внешняя модель не сопоставила вопрос с каталогом — проверен встроенный разбор.")
        elif res:
            notes.append("Ответ внешней модели отклонён (намерение вне каталога) — использован встроенный разбор.")
        else:
            notes.append("Внешняя модель недоступна — использован встроенный разбор запросов.")
    if parsed is None:
        parsed = parse(question, as_of)
        engine_used = "rules"
    log = AIQueryLog(user_id=user.id, question=question[:2000], engine=engine_used, status="unknown")
    if parsed is None:
        allowed = [i for i in CATALOG.values() if user.has(i.permission)]
        return _fail(db, log, "not_understood", {
            "engine": engine_used, "notes": notes, "suggestions": SUGGESTIONS[:6],
            "supported": [{"description": i.description, "example": i.examples[0]} for i in allowed],
            "answer": "Не удалось уверенно сопоставить вопрос с доступными запросами. Я отвечаю только на вопросы о данных учёта и "
                      "результатах развёрнутых моделей; диагнозов не ставлю и данные не изменяю. Ниже — список поддерживаемых запросов."})
    name, raw_params = parsed
    intent = CATALOG[name]
    log.intent = {"intent": name, "params": raw_params}
    if not user.has(intent.permission):
        return _fail(db, log, "forbidden", {"engine": engine_used, "intent": name, "notes": notes,
                                            "answer": "Этот запрос относится к данным, недоступным для вашей роли."})
    # LLM output is untrusted: unknown fields are rejected, not silently dropped
    extra = set(raw_params) - set(intent.params.model_fields) if from_llm else set()
    if extra:
        return _fail(db, log, "invalid_params", {"engine": engine_used, "intent": name, "notes": notes,
                                                 "answer": f"Параметры запроса отклонены: неизвестные поля {', '.join(sorted(extra))}."})
    try:
        params = intent.params(**{k: v for k, v in raw_params.items() if v is not None})
    except ValidationError as e:
        return _fail(db, log, "invalid_params", {"engine": engine_used, "intent": name, "notes": notes,
                                                 "answer": "Параметры запроса не прошли проверку: " + "; ".join(err["msg"] for err in e.errors())})
    log.intent = {"intent": name, "params": params.model_dump()}

    models: dict = {}
    if intent.requires_model:
        names = list(registry.MODEL_NAMES) if intent.requires_model == "any" else [intent.requires_model]
        models = {n: m for n in names if (m := registry.deployed(db, n))}
        if not models:
            title = "ни одна ML-модель" if intent.requires_model == "any" else f"модель «{registry.MODEL_NAMES[intent.requires_model]}»"
            return _fail(db, log, "no_model", {
                "engine": engine_used, "intent": name, "intent_description": intent.description, "basis": "ml", "notes": notes,
                "links": [{"label": "ML-платформа", "href": "/ml"}],
                "answer": f"Сейчас {title} не развёрнута (не обучена или не прошла проверку качества), поэтому результатов нет. "
                          "Подставлять значения без проверенной модели система не будет."})
    ref_today, _demo = task_service.reference_date(db)
    ctx = Ctx(as_of=as_of, today=ref_today, models=models, rules=task_service.rules(db))
    sql = None
    try:
        with _ai_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(s.ai_query_timeout_ms)}"))
            if intent.service:
                with Session(bind=conn) as ro:
                    rows, columns, title, intent_notes = intent.service(ro, user, params, ctx)
                rows = [{k: _jsonable(v) for k, v in r.items()} for r in rows[: s.ai_max_rows + 1]]
            else:
                stmt, columns, title, intent_notes = intent.build(params, ctx)
                stmt = stmt.limit(s.ai_max_rows + 1) if stmt._limit_clause is None else stmt
                sql = compile_sql(stmt)
                assert_read_only(sql)
                result = conn.execute(stmt)
                keys = list(result.keys())
                rows = [{k: _jsonable(v) for k, v in zip(keys, r)} for r in result.fetchall()]
            conn.rollback()
    except DBAPIError as e:
        timeout = "statement timeout" in str(e.orig or e).lower() or "canceling statement" in str(e.orig or e).lower()
        logging.getLogger("lactocore.ai").warning("AI query failed: %s", type(e).__name__)
        return _fail(db, log, "timeout" if timeout else "db_error", {
            "engine": engine_used, "intent": name, "notes": notes,
            "answer": ("Запрос выполнялся дольше допустимого и был остановлен. Сузьте период или условия." if timeout
                       else "Не удалось выполнить запрос к базе данных. Попробуйте позже.")})
    truncated = len(rows) > s.ai_max_rows
    rows = rows[: s.ai_max_rows]
    if intent.post:
        rows = intent.post(rows, ctx)
    summary = summarize(name, title, rows, columns, truncated)
    dur = int((time.monotonic() - t0) * 1000)
    log.status, log.row_count, log.duration_ms = "ok", len(rows), dur
    db.add(log)
    db.commit()
    ds = dataset_state(db)
    origin = "демонстрационные (синтетические)" if ds["has_demo"] and not ds["has_real"] else "смешанные: демо и реальные" if ds["has_demo"] else "данные учёта фермы"
    p = params.model_dump()
    period = (f"{p['year']} год" if p.get("year") else f"последние {p['days']} дн. до {as_of:%d.%m.%Y}" if p.get("days") else None)
    basis_note = {"data": "Ответ — выборка из записей учёта.", "rule": "Ответ получен детерминированным правилом (не ML).",
                  "ml": "Ответ основан на сохранённых результатах развёрнутой ML-модели."}[intent.basis]
    return {
        "status": "ok", "engine": engine_used, "intent": name, "intent_description": intent.description, "params": p,
        "title": title, "answer": summary, "columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated,
        "sql": sql, "tables": intent.tables, "basis": intent.basis, "methodology": intent.methodology, "chart": intent.chart if rows else None,
        "links": intent.links, "period": period, "filters": {k: v for k, v in p.items() if v is not None},
        "source": {"tables": intent.tables, "data_origin": origin, "data_as_of": as_of.isoformat()},
        "models": [_model_meta(m) for m in models.values()] or None,
        "notes": notes + [basis_note] + intent_notes + [f"Данные актуальны на {as_of:%d.%m.%Y} (последняя дата записей); источник: {origin}."],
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
        top = ", ".join(f"{r.get('group') or r.get('status')}: {r['count']}" for r in sorted(rows, key=lambda r: -r["count"])[:4])
        return f"{title}. Всего {total}. Наибольшие: {top}."
    if name == "diagnoses":
        total = sum(r["count"] for r in rows)
        return f"{title}: {total} записей, {len(rows)} различных диагнозов. Чаще всего: {rows[0]['diagnosis']} ({rows[0]['count']})."
    if name in ("milk_by_breed", "milk_by_group") or (name == "milk_by_lactation" and "lactation" in rows[0]):
        key = {"milk_by_breed": "breed", "milk_by_group": "group"}.get(name, "lactation")
        ranked = [r for r in rows if r.get("avg_milk") is not None]
        if ranked:
            hi, lo = max(ranked, key=lambda r: r["avg_milk"]), min(ranked, key=lambda r: r["avg_milk"])
            return (f"{title}: {len(ranked)} категорий. Выше всего — {hi[key]} ({hi['avg_milk']} кг, {hi['animals']} коров), "
                    f"ниже всего — {lo[key]} ({lo['avg_milk']} кг, {lo['animals']} коров).")
    if name == "ml_explain":
        return f"{title}: {len(rows)} результатов моделей. " + " ".join(f"{r['model']}: {r['value']} ({r['factors']})." for r in rows[:3])
    n = f"{len(rows)}{'+' if truncated else ''}"
    return f"{title}: найдено {n} {'запись' if len(rows) == 1 else 'записей'}." + (" Показаны первые результаты." if truncated else "")
