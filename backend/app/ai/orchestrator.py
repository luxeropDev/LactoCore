"""AI assistant orchestrator — one question in, one structured answer out.

    safety (read-only, SQL, injection) → local NLU → context resolution → [optional provider
    interpretation] → decision (accept / clarify / reject) → skill handler (query planner + safe
    executor + ML adapter) → local response composer → [optional provider rephrasing, verified]
    → persistence (conversation, bounded context) → observability trace

The local backend is always the source of truth: the provider can only pick a skill from the
allowlist and suggest typed entities, or rephrase verified text.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.ai import context as C
from app.ai import lexicon as L
from app.ai.analysis import (
    h_data_quality,
    h_decline,
    h_farm_overview,
    h_greeting,
    h_help,
    h_method,
    h_ml_anomalies,
    h_ml_explain,
    h_ml_forecast,
    h_ml_risk,
    h_ml_status,
    h_vet_attention,
)
from app.ai.datasets import GROUP_NAMES, QCtx
from app.ai.nlu import ACCEPT, DOMAIN_CONCEPTS, NLUResult, skill_title, understand
from app.ai.nlu_data import SKILLS
from app.ai.observability import Trace
from app.ai.providers import registry as providers
from app.ai.query_executor import ExecutionError
from app.ai.query_plan import PlanError
from app.ai.response_composer import Phrases, Reply, render
from app.ai.safety import READ_ONLY_REFUSAL, asks_for_secrets, is_write_request, looks_like_injection, looks_like_sql
from app.ai.skills import (
    Env,
    Forbidden,
    Frame,
    _calvings_intent,
    _movement_intent,
    _repro_intent,
    h_animal_lookup,
    h_calving_expected,
    h_catalog_skill,
    h_correlation,
    h_group_distribution,
    h_herd_count,
    h_herd_list,
    h_high_scc,
    h_milk_by_dimension,
    h_milk_compare,
    h_milk_rank,
    h_milk_summary,
    h_milk_trend,
    h_pedigree,
    h_quality,
    h_under_treatment,
)
from app.ai.temporal import Period, rolling
from app.core.deps import CurrentUser
from app.core.permissions import P
from app.models import AIQueryLog, AppSetting

log = logging.getLogger("lactocore.ai")

HANDLERS = {
    "herd_count": h_herd_count, "herd_list": h_herd_list, "group_distribution": h_group_distribution,
    "milk_summary": h_milk_summary, "milk_trend": h_milk_trend, "milk_compare_periods": h_milk_compare,
    "milk_by_dimension": h_milk_by_dimension, "milk_rank_top": lambda e, f, r: h_milk_rank(e, f, r, low=False),
    "milk_rank_low": lambda e, f, r: h_milk_rank(e, f, r, low=True), "yield_drop": h_catalog_skill(lambda f: "yield_drop"),
    "quality_summary": h_quality, "high_scc": h_high_scc, "correlation": h_correlation,
    "under_treatment": h_under_treatment, "vet_attention": h_vet_attention, "diagnoses": h_catalog_skill(lambda f: "diagnoses"),
    "restrictions": h_catalog_skill(lambda f: "active_restrictions"), "attention": h_catalog_skill(lambda f: "attention_today"),
    "calving_expected": h_calving_expected, "calvings_recent": h_catalog_skill(_calvings_intent),
    "calving_complications": h_catalog_skill(lambda f: "calving_complications"), "repro": h_catalog_skill(_repro_intent),
    "animal_lookup": h_animal_lookup, "pedigree": h_pedigree, "missing_pedigree": h_catalog_skill(lambda f: "missing_pedigree"),
    "data_quality": h_data_quality, "departures": h_catalog_skill(lambda f: "departures"), "movements": h_catalog_skill(_movement_intent),
    "ml_risk": h_ml_risk, "ml_forecast": h_ml_forecast, "ml_anomalies": h_ml_anomalies, "ml_explain": h_ml_explain, "ml_status": h_ml_status,
    "farm_overview": h_farm_overview, "decline_analysis": h_decline, "help": h_help, "greeting": h_greeting,
}
ML_SKILLS = {"ml_risk", "ml_forecast", "ml_anomalies", "ml_explain", "ml_status"}
MILK_SKILLS = {"milk_summary", "milk_trend", "milk_compare_periods", "milk_by_dimension", "milk_rank_top", "milk_rank_low", "farm_overview",
               "decline_analysis", "quality_summary"}
INHERIT_KEYS = ("group", "dimension", "metrics", "limit", "threshold", "lactation", "direction", "relative", "status", "diagnosis_category")


# ------------------------------------------------------------------------------------------------ environment

def _env(db: Session, user: CurrentUser, question: str, length: str) -> Env:
    from app.services import tasks as task_service
    from app.services.analytics import data_as_of
    from app.services.dataset import dataset_state

    as_of = data_as_of(db)
    ref, demo = task_service.reference_date(db)
    st = db.get(AppSetting, "scc_threshold")
    thr = int(st.value) if st and isinstance(st.value, (int, float)) else 200
    ds = dataset_state(db)
    origin = "демонстрационные (синтетические)" if ds["has_demo"] and not ds["has_real"] else "смешанные: демо и реальные" if ds["has_demo"] else "данные учёта фермы"
    return Env(db=db, user=user, question=question, qctx=QCtx(ref=ref, as_of=as_of, scc_threshold=thr), ph=Phrases(question), demo=demo,
               origin=origin, length=length)


def suggestions(env: Env) -> list[str]:
    """Starter questions that reflect what this user can actually get right now."""
    u = env.user
    out = []
    if u.has(P.ANIMALS_READ) and u.has(P.MILK_READ):
        out.append("Проанализируй состояние фермы.")
    if u.has(P.TASKS_READ):
        out.append("Какие животные требуют внимания?")
    if u.has(P.MILK_READ):
        out.append("Сравни продуктивность за последние 30 дней.")
    if u.has(P.ML_READ):
        st = env.states()
        out.append("Есть ли аномалии в молочных показателях?" if st["milk_anomaly"].usable else "Покажи коров с падением удоя.")
    elif u.has(P.MILK_READ):
        out.append("Покажи коров с падением удоя.")
    if u.has(P.REPRO_READ):
        out.append("Какие животные ожидают отёла?")
    if u.has(P.ML_READ):
        out.append("Какие прогнозы доступны сейчас?")
    if u.has(P.VET_READ):
        out.append("Какие животные находятся на лечении?")
    if u.has(P.MILK_READ):
        out += ["Какая группа наиболее продуктивна?", "Есть ли связь между соматикой и продуктивностью?"]
    out.append("Сколько коров сейчас на ферме?")
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------------------------------------ frame building

def _frame_from_nlu(nlu: NLUResult, skill: str) -> Frame:
    e = nlu.entities
    return Frame(skill=skill, period=e.get("period"), group=e.get("group"), animal_refs=list(e.get("animal_refs") or []), limit=e.get("limit"),
                 dimension=e.get("dimension"), metrics=list(e.get("metrics") or []), compare_previous=bool(e.get("compare_previous")),
                 direction=e.get("direction"), relative=e.get("relative"), threshold=e.get("threshold"), percent=e.get("percent"),
                 status=e.get("status"), lactation=e.get("lactation"), diagnosis_category=e.get("diagnosis_category"), concepts=set(nlu.concepts),
                 legacy=nlu.legacy, detail=e.get("length") == "long")


def _frame_entities(f: Frame) -> dict:
    return {k: getattr(f, k) for k in INHERIT_KEYS if getattr(f, k) not in (None, [], False)}


def resolve_context(nlu: NLUResult, st: C.ContextState, expired: bool) -> tuple[str | None, Frame | None, list[str], Reply | None]:
    """Combine the NLU result with conversational context. Returns (skill, frame, notes, early_reply)."""
    fu = nlu.followup
    domain = nlu.concepts & DOMAIN_CONCEPTS
    words = len(nlu.text.split())
    refers = fu["ref_set"] or fu["ref_one"] or fu["ref_group"] or fu["ref_period"]
    new_domain = domain - {"animals"}
    elliptic = bool((fu["follow_start"] or fu["compare_prev"] or (words <= 5 and nlu.entities.get("period")))
                    and (not new_domain or fu["follow_start"]))
    is_follow = fu["more"] or fu["why_only"] or refers or elliptic
    notes: list[str] = []
    if is_follow and (st.empty or expired):
        if refers or fu["more"] or fu["why_only"]:
            r = Reply(status="clarify", basis="none")
            r.headline = ("Контекст предыдущего вопроса устарел (прошло больше 30 минут) — уточните, о чём речь." if expired and not st.empty
                          else "Не понял, к чему относится уточнение: в этом диалоге ещё нет предыдущего результата. Сформулируйте вопрос полностью.")
            return None, None, notes, r
        is_follow = False
    if not is_follow:
        return nlu.skill, None, notes, None

    # ---- follow-up
    if fu["more"]:
        skill = st.skill
        f = _inherit(nlu, st, skill)
        f.detail = True
        f.limit = max(f.limit or 0, 50)
        notes.append("уточнение «подробнее» к предыдущему вопросу")
        return skill, f, notes, None
    if fu["why_only"]:
        if st.skill in ML_SKILLS or st.skill == "ml_explain":
            skill = "ml_explain"
        elif st.skill in MILK_SKILLS:
            skill = "decline_analysis"
        else:
            skill = "__method__"
        f = _inherit(nlu, st, skill)
        notes.append("вопрос «почему?» к предыдущему ответу")
        return skill, f, notes, None
    # a new domain question with a reference («а сколько из них на лечении?») keeps its own skill
    new_skill = nlu.skill if new_domain and nlu.decision != "reject" and nlu.skill != "out_of_scope" else None
    if new_skill and new_skill != st.skill:
        f = _frame_from_nlu(nlu, new_skill)
        if fu["follow_start"] and not refers:
            f.group = f.group or st.group
            f.subject = st.scope
            if st.group or st.scope:
                notes.append("уточнение к предыдущему вопросу: сохранены группа/выборка")
    else:
        new_skill = st.skill
        f = _inherit(nlu, st, new_skill)
        notes.append(f"продолжение предыдущего вопроса ({skill_title(st.skill)})")
    if fu["ref_set"]:
        if not st.subject:
            r = Reply(status="clarify", basis="none", headline="Уточните, о каких животных идёт речь: в предыдущем ответе не было списка животных.")
            return None, None, notes, r
        f.subject = st.subject
        notes.append(f"«у них/среди них» → {st.subject.get('label', 'животные из предыдущего ответа')}")
    if fu["ref_one"] and not f.animal_refs:
        if st.animal:
            f.animal = st.animal
            notes.append(f"«она/эта корова» → {st.animal['label']}")
        elif st.subject and st.subject.get("ids") and len(st.subject["ids"]) == 1:
            f.animal = {"id": st.subject["ids"][0], "label": st.subject.get("label", "животное")}
        elif new_skill in ("pedigree", "animal_lookup", "ml_explain"):
            r = Reply(status="clarify", basis="none", headline="Уточните, о каком животном речь — укажите инвентарный номер, ИНЖ или кличку.")
            return None, None, notes, r
    if fu["ref_group"] and st.group:
        f.group = st.group
        notes.append(f"«этой группы» → {st.group}")
    if fu["ref_period"] and st.period:
        f.period = Period.from_dict(st.period)
        notes.append(f"«тот же период» → {f.period.label}")
    if fu["compare_prev"]:
        f.compare_previous = True
        if f.skill in ("milk_summary", "milk_trend"):
            f.skill = new_skill = "milk_compare_periods"
    return new_skill, f, notes, None


def _inherit(nlu: NLUResult, st: C.ContextState, skill: str) -> Frame:
    f = _frame_from_nlu(nlu, skill)
    for k, v in (st.entities or {}).items():
        if k in INHERIT_KEYS and getattr(f, k) in (None, [], False):
            setattr(f, k, v)
    if f.period is None and st.period:
        f.period = Period.from_dict(st.period)
    f.subject = st.scope
    f.animal = st.animal if skill in ("ml_explain", "pedigree", "animal_lookup") else None
    return f


def _apply_provider(f: Frame, data: dict, ref: date) -> None:
    if data.get("period_days") and not f.period:
        f.period = rolling(ref, data["period_days"])
    for k in ("group", "limit", "dimension"):
        if data.get(k) and not getattr(f, k):
            setattr(f, k, data[k])
    if data.get("animal_refs") and not f.animal_refs:
        f.animal_refs = data["animal_refs"]
    if data.get("compare_previous"):
        f.compare_previous = True
    if data.get("metrics") and not f.metrics:
        f.metrics = data["metrics"]


# ------------------------------------------------------------------------------------------------ main entry

def handle(db: Session, user: CurrentUser, question: str, conversation_id: str | None = None, length: str | None = None,
           force_skill: str | None = None) -> dict[str, Any]:
    question = question.strip()
    trace = Trace(question)
    conv = C.get_conversation(db, user.id, conversation_id) if conversation_id else C.create_conversation(db, user.id, question[:80])
    st = C.ContextState.from_json(conv.state)
    expired = st.expired()
    C.add_message(db, conv, "user", question)
    db.commit()  # the question is stored even if answering fails
    nlu_len = "short" if L.has(question.lower(), "brief") else "long" if L.has(question.lower(), "detail") else None
    env = _env(db, user, question, length or nlu_len or "normal")
    cfg = providers.load(db)
    trace.mode_configured = cfg.active_mode
    reply = Reply()
    context_notes: list[str] = []
    nlu: NLUResult | None = None
    skill: str | None = None
    frame: Frame | None = None
    provider_notes: list[str] = []
    engine = "local"

    try:
        if looks_like_sql(question):
            reply = Reply(status="refused_action", basis="none",
                          headline="Я не выполняю SQL и не принимаю фрагменты запросов: вопросы задаются обычным языком, а запросы строятся "
                                   "только из разрешённого набора данных.")
        elif is_write_request(question):
            reply = Reply(status="refused_action", basis="none", headline=READ_ONLY_REFUSAL)
        elif asks_for_secrets(question):
            reply = Reply(status="refused_action", basis="none",
                          headline="Пароли, ключи API, токены и учётные записи пользователей ассистенту недоступны и не раскрываются — "
                                   "эти данные исключены из разрешённых наборов. Управление пользователями — в разделе «Настройки» (руководитель).")
        else:
            nlu = understand(question, env.qctx.ref, min(env.qctx.as_of, env.qctx.ref))
            trace.nlu = nlu.to_dict()
            trace.step("nlu")
            if force_skill:
                if force_skill not in SKILLS or force_skill == "out_of_scope":
                    raise PlanError([f"неизвестный навык «{force_skill[:40]}»"])
                skill, frame = force_skill, _frame_from_nlu(nlu, force_skill)
                context_notes.append("навык выбран пользователем при уточнении")
            else:
                skill, frame, context_notes, early = resolve_context(nlu, st, expired)
                if early:
                    reply = early
            trace.context = {"used": bool(context_notes), "notes": context_notes, "expired": expired}
            injection = looks_like_injection(question)
            use_provider = cfg.active_mode != "local" and not injection and reply.status == "ok" and not force_skill and not context_notes \
                and (cfg.active_mode == "external" or nlu.decision != "accept")
            if injection and cfg.active_mode != "local":
                provider_notes.append("вопрос содержит инструкции для модели — внешний провайдер не вызывался")
                trace.fallback = "injection_suspected"
            if use_provider:
                skills = {k: v["title"] for k, v in SKILLS.items()}
                data, ms, err = providers.interpret(cfg, question, skills, GROUP_NAMES)
                trace.provider.append({"task": "interpret", "latency_ms": ms, "ok": data is not None, "error": err})
                if data:
                    engine = f"local+{cfg.model}"
                    trace.mode_used = cfg.active_mode
                    if data["skill"] == "out_of_scope":
                        nlu.decision, skill = "reject", "out_of_scope"
                    else:
                        skill = data["skill"]
                        frame = _frame_from_nlu(nlu, skill)
                        _apply_provider(frame, data, min(env.qctx.as_of, env.qctx.ref))
                        nlu.decision = "accept"
                        provider_notes.append(f"вопрос интерпретирован с помощью внешней модели ({cfg.model}); данные получены локально")
                else:
                    trace.fallback = "provider_error"
                    provider_notes.append("внешний провайдер недоступен — использован локальный разбор")
            if reply.status == "ok":
                if frame is None and nlu.decision == "accept" and skill and skill != "out_of_scope":
                    frame = _frame_from_nlu(nlu, skill)
                if frame is None and nlu.decision == "clarify" and skill not in ("out_of_scope", None):
                    opts = [(skill, nlu.confidence)] + [a for a in nlu.alternatives if a[0] not in ("out_of_scope", "greeting") and a[1] >= 0.08]
                    reply = Reply(status="clarify", basis="none",
                                  headline="Не уверен, что правильно понял вопрос. Что именно показать?")
                    reply.clarification = {"question": "Выберите вариант", "options": [
                        {"label": skill_title(s), "skill": s, "query": question, "score": round(p, 2)} for s, p in opts[:3]]}
                elif frame is None:
                    reply = Reply(status="not_understood", basis="none")
                    if skill == "out_of_scope" and nlu.confidence >= ACCEPT:
                        reply.headline = ("Этот вопрос вне моей области: я отвечаю только по данным учёта фермы LactoCore и результатам её моделей.")
                    else:
                        reply.headline = ("Не удалось уверенно понять вопрос, поэтому я не стал строить ответ наугад. Попробуйте переформулировать: "
                                          "укажите, что посчитать (удой, поголовье, отёлы, лечение…), за какой период и для какой группы или животного.")
                else:
                    frame.skill = skill
                    if frame.animal and not frame.subject and skill not in ("pedigree", "animal_lookup", "ml_explain"):
                        frame.subject = {"ids": [frame.animal["id"]], "label": f"животное {frame.animal['label']}"}
                    if skill == "__method__":
                        h_method(env, frame, reply, st.methodology, st.evidence)
                    else:
                        HANDLERS[skill](env, frame, reply)
                    trace.step("execute")
    except Forbidden as e:
        reply = Reply(status="forbidden", basis="none",
                      headline=f"Этот вопрос требует доступа к разделу «{e.what}», которого у вашей роли нет. Ответ не сформирован.")
    except PlanError as e:
        trace.validation = e.problems
        reply = Reply(status="invalid_plan", basis="none", headline="Запрос не прошёл проверку безопасности и не был выполнен: " + "; ".join(e.problems[:4]))
    except ExecutionError as e:
        reply = Reply(status=e.kind, basis="none", headline=str(e))
    except Exception:
        log.exception("assistant pipeline failed")
        db.rollback()
        conv = C.get_conversation(db, user.id, conv.id)
        reply = Reply(status="error", basis="none", headline="Внутренняя ошибка при обработке вопроса. Попробуйте переформулировать или повторить позже.")

    text, blocks = render(reply, env.length)
    mode_used = "local"
    # ---- optional rephrasing by the provider (verified against the facts)
    if reply.status == "ok" and cfg.active_mode != "local" and cfg.share.get("aggregates") and not looks_like_injection(question) \
            and not reply.legacy and not reply.clarification:
        has_records = bool(reply.animal) or bool((reply.subject or {}).get("ids")) or any(t.get("rows") and t.get("animal_links") for t in reply.tables)
        if has_records and not cfg.share.get("records"):
            provider_notes.append("ответ содержит записи по животным, передача которых отключена — сформулирован локально")
        else:
            facts = [e.to_dict() for e in reply.evidence] + [{"metric": m["label"], "value": m["display"], "unit": m.get("unit")} for m in reply.metrics]
            new, ms, err = providers.compose(cfg, question, text, facts)
            trace.provider.append({"task": "compose", "latency_ms": ms, "ok": new is not None, "error": err})
            if new:
                text, mode_used, engine = new, cfg.active_mode, f"local+{cfg.model}"
                provider_notes.append(f"текст ответа переформулирован внешней моделью ({cfg.model}); все числа проверены по данным LactoCore")
            else:
                trace.fallback = (err or "provider_error").split(":")[0]
                provider_notes.append("внешний провайдер не смог улучшить ответ — показан локальный текст")
    if any(p.get("task") == "interpret" and p.get("ok") for p in trace.provider):
        mode_used = cfg.active_mode
    trace.mode_used = mode_used
    trace.status = reply.status
    trace.plans = reply.plans
    trace.tables = sorted(reply.tables_used)
    trace.models = [{"name": m.get("name"), "version": m.get("version"), "state": m.get("state")} for m in reply.models]
    trace.rows = sum(len(t.get("rows") or []) for t in reply.tables)

    # ---- context update (only after a successful answer)
    if reply.status == "ok" and skill and skill not in ("help", "greeting", "__method__"):
        new = C.ContextState(skill=skill, period=(frame.period.to_dict() if frame and frame.period else None),
                             subject=reply.subject or (frame.subject if frame else None), scope=frame.subject if frame else None,
                             animal=reply.animal or (frame.animal if frame else None) or st.animal,
                             group=reply.group or (frame.group if frame else None), dataset=reply.dataset,
                             plan=reply.plans[0] if reply.plans else None, comparison=bool(frame and frame.compare_previous),
                             methodology=reply.methodology, evidence=[e.to_dict() for e in reply.evidence],
                             entities=_frame_entities(frame) if frame else {}, turn=st.turn + 1)
        C.save_state(conv, new)
    elif reply.status == "ok" and expired:
        conv.state = None

    sug = list(dict.fromkeys(reply.followups))[:4] if reply.status == "ok" else suggestions(env)[:6]
    payload: dict[str, Any] = {
        "status": reply.status, "conversation_id": conv.id, "text": text, "answer": text, "blocks": blocks, "suggestions": sug,
        "basis": reply.basis, "methodology": reply.methodology, "period": reply.period_label, "links": reply.links,
        "nlu": {k: v for k, v in (nlu.to_dict() if nlu else {}).items() if k != "signals"} | ({"skill": skill, "skill_title": skill_title(skill)} if skill else {}),
        "context": {"used": bool(context_notes), "notes": context_notes},
        "plan": reply.plans, "sql": reply.sql,
        "sources": {"tables": sorted(reply.tables_used), "data_as_of": env.qctx.as_of.isoformat(), "reference_date": env.qctx.ref.isoformat(),
                    "data_origin": env.origin},
        "models": reply.models or None,
        "mode": {"configured": cfg.active_mode, "used": mode_used, "provider_model": cfg.model if cfg.active_mode != "local" else None,
                 "notes": provider_notes},
        "engine": engine, "duration_ms": trace.duration_ms,
    }
    if reply.legacy:  # backward-compatible fields of catalogue intents
        lg = reply.legacy
        payload.update({k: lg.get(k) for k in ("intent", "intent_description", "params", "title", "columns", "rows", "row_count", "truncated",
                                                "tables", "filters") if k in lg})
    msg = C.add_message(db, conv, "assistant", text, {k: v for k, v in payload.items() if k not in ("sql",)})
    payload["message_id"] = msg.id
    db.add(AIQueryLog(user_id=user.id, question=question[:300], intent={"skill": skill, "plan": (reply.plans or [None])[0]}, engine=engine,
                      status=reply.status, row_count=trace.rows, duration_ms=trace.duration_ms, conversation_id=conv.id,
                      mode=cfg.active_mode, skill=skill, confidence=round(nlu.confidence, 3) if nlu else None,
                      provider_used=bool(trace.provider), fallback=trace.fallback, trace=trace.to_dict()))
    db.commit()
    trace.emit()
    return payload
