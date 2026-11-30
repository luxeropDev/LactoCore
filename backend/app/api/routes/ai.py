"""AI assistant API: questions, conversations, status, provider configuration and diagnostics."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import context as C
from app.ai.datasets import catalog_summary
from app.ai.nlu import classifier_info
from app.ai.nlu_data import SKILLS
from app.ai.orchestrator import _env, handle, suggestions
from app.ai.providers import registry as providers
from app.ai.providers.security import EndpointError, SecretsUnavailable, encrypt, hint, validate_endpoint
from app.ai.safety import LIMITER
from app.core.deps import CurrentUser, client_ip, require
from app.core.i18n import get_lang, to_source_language, track_misses
from app.core.permissions import P
from app.db.session import get_db
from app.models import AIConversation, AIQueryLog
from app.services.audit import audit

router = APIRouter(prefix="/api/ai", tags=["ai"])


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    conversation_id: str | None = Field(None, max_length=36)
    length: Literal["short", "normal", "long"] | None = None
    skill: str | None = Field(None, max_length=48, description="Выбор варианта при уточнении (из списка навыков)")


@router.post("/query", summary="Вопрос на естественном языке → проверенный запрос только на чтение → ответ")
def ask(body: AskIn, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    wait = LIMITER.check(current.id)
    if wait:
        raise HTTPException(429, f"Слишком много вопросов подряд. Повторите через {wait} с.", headers={"Retry-After": str(wait)})
    lang = get_lang()
    # The local NLU understands Russian. In the Kazakh UI, suggested/follow-up questions arrive in Kazakh and are mapped
    # back to their Russian source wording; the answer is then composed in Russian and translated phrase by phrase.
    question = to_source_language(body.question) if lang == "kk" else body.question
    misses = track_misses()
    result = handle(db, current, question, body.conversation_id, body.length, body.skill)
    if lang != "ru" and isinstance(result, dict):
        # honest flag for the UI: some generated sentences have no Kazakh template yet and are shown in Russian
        result["language"] = {"requested": lang, "complete": not misses, "untranslated_phrases": len(misses)}
    return result


@router.get("/status", summary="Режим работы, доступные возможности и стартовые вопросы")
def status(db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    cfg = providers.load(db)
    env = _env(db, current, "", "normal")
    models = None
    if current.has(P.ML_READ):
        models = [s.meta() for s in env.states().values()]
    return {
        "mode": {"active": cfg.active_mode, "provider_model": cfg.model if cfg.active_mode != "local" else None,
                 "share": cfg.share if cfg.active_mode != "local" else None, "source": cfg.source},
        "local": {"nlu": classifier_info(), "description": "Локальный разбор русского языка, проверенные запросы к базе и локальная генерация ответа."},
        "suggestions": suggestions(env),
        "skills": [{"name": k, "title": v["title"]} for k, v in SKILLS.items() if k not in ("out_of_scope", "greeting")],
        "models": models,
        "data": {"as_of": env.qctx.as_of.isoformat(), "reference_date": env.qctx.ref.isoformat(), "origin": env.origin, "demo": env.demo},
        "limits": {"context_ttl_minutes": C.CONTEXT_TTL_MINUTES, "max_messages": C.MAX_MESSAGES},
    }


@router.get("/history", summary="Последние вопросы пользователя")
def history(db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    rows = db.scalars(select(AIQueryLog).where(AIQueryLog.user_id == current.id).order_by(AIQueryLog.created_at.desc()).limit(30))
    return [{"question": r.question, "status": r.status, "engine": r.engine, "rows": r.row_count, "skill": r.skill, "at": r.created_at.isoformat()}
            for r in rows]


# ------------------------------------------------------------------------------------------------ conversations

@router.get("/conversations", summary="Диалоги пользователя")
def conversations(db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    rows = db.scalars(select(AIConversation).where(AIConversation.user_id == current.id).order_by(AIConversation.updated_at.desc()).limit(50))
    return [{"id": c.id, "title": c.title, "messages": c.message_count, "updated_at": c.updated_at.isoformat() if c.updated_at else None}
            for c in rows]


@router.get("/conversations/{cid}", summary="Сообщения диалога и активный контекст")
def conversation(cid: str, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    return C.conversation_view(db, C.get_conversation(db, current.id, cid))


@router.post("/conversations/{cid}/clear", summary="Очистить диалог (сообщения и контекст)")
def clear_conversation(cid: str, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    conv = C.get_conversation(db, current.id, cid)
    C.clear(db, conv)
    db.commit()
    return {"ok": True}


@router.delete("/conversations/{cid}", summary="Удалить свой диалог")
def delete_conversation(cid: str, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    conv = C.get_conversation(db, current.id, cid)
    db.delete(conv)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ provider (manager)

class ProviderIn(BaseModel):
    enabled: bool = False
    mode: Literal["local", "hybrid", "external"] = "local"
    provider_type: Literal["openai_compatible"] = "openai_compatible"
    base_url: str = Field("", max_length=300)
    model: str = Field("", max_length=120, pattern=r"^[A-Za-z0-9._:/@\-]*$")
    api_key: str | None = Field(None, max_length=400, description="Новый ключ; пусто — оставить прежний")
    clear_key: bool = False
    timeout_s: float = Field(20.0, ge=2, le=60)
    share_question: bool = False
    share_aggregates: bool = False
    share_records: bool = False
    consent: bool = Field(False, description="Подтверждение: понимаю, какие категории данных будут отправляться провайдеру")


@router.get("/provider", summary="Настройки внешнего провайдера (без ключа)")
def get_provider(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    return providers.load(db).public()


@router.put("/provider", summary="Сохранить настройки внешнего провайдера")
def put_provider(body: ProviderIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    cfg = providers.load(db)
    if cfg.source == "environment":
        cfg = providers.ProviderConfig()
    base = ""
    if body.base_url:
        try:
            base = validate_endpoint(body.base_url)
        except EndpointError as e:
            raise HTTPException(422, str(e)) from None
    sends = body.enabled and body.mode != "local"
    if sends and not (base and body.model):
        raise HTTPException(422, "Для внешнего режима укажите адрес API и модель")
    if sends and not body.share_question:
        raise HTTPException(422, "Без разрешения отправлять текст вопроса внешний режим невозможен — выберите «Локальный»")
    if body.share_records and not body.share_aggregates:
        raise HTTPException(422, "Передача записей по животным требует и передачи агрегированных показателей")
    if sends and not body.consent:
        raise HTTPException(422, "Подтвердите согласие на передачу выбранных категорий данных внешнему провайдеру")
    if body.api_key:
        try:
            cfg.api_key_enc = encrypt(body.api_key.strip())
        except SecretsUnavailable as e:
            raise HTTPException(422, str(e)) from None
        cfg.key_hint = hint(body.api_key.strip())
    elif body.clear_key:
        cfg.api_key_enc, cfg.key_hint = None, None
    prev_share = dict(cfg.share)
    cfg.enabled, cfg.mode, cfg.provider_type, cfg.base_url, cfg.model, cfg.timeout_s = (body.enabled, body.mode, body.provider_type, base,
                                                                                         body.model.strip(), body.timeout_s)
    cfg.share = {"question": body.share_question, "aggregates": body.share_aggregates, "records": body.share_records}
    if sends and (body.consent and (cfg.consent is None or prev_share != cfg.share)):
        cfg.consent = {"by": current.user.username, "at": datetime.now(UTC).isoformat(), "share": cfg.share}
    if not sends:
        cfg.consent = None
    cfg.updated_by, cfg.updated_at = current.user.username, datetime.now(UTC).isoformat()
    cfg.source = "settings"
    providers.save(db, cfg)
    audit(db, current, "ai.provider.update", "settings", "ai_provider",
          {"enabled": cfg.enabled, "mode": cfg.mode, "base_url": cfg.base_url, "model": cfg.model, "share": cfg.share,
           "key_changed": bool(body.api_key or body.clear_key)}, client_ip(request))
    db.commit()
    return cfg.public()


@router.post("/provider/test", summary="Проверить соединение (без передачи данных фермы)")
def test_provider(request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    wait = LIMITER.check(current.id)
    if wait:
        raise HTTPException(429, f"Повторите через {wait} с.")
    cfg = providers.load(db)
    if not cfg.base_url or not cfg.model:
        raise HTTPException(422, "Сначала сохраните адрес API и модель")
    res = providers.test_connection(cfg)
    if cfg.source == "settings":
        cfg.last_test = res
        providers.save(db, cfg)
    audit(db, current, "ai.provider.test", "settings", "ai_provider", {"ok": res["ok"], "error": res["error"]}, client_ip(request))
    db.commit()
    return res


@router.delete("/provider", summary="Сбросить настройки: полностью локальный режим, ключ удаляется")
def reset_provider(request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    providers.reset(db)
    audit(db, current, "ai.provider.reset", "settings", "ai_provider", {}, client_ip(request))
    db.commit()
    return providers.load(db).public()


# ------------------------------------------------------------------------------------------------ diagnostics (manager)

@router.get("/diagnostics", summary="Наблюдаемость ассистента: качество разбора, задержки, провайдер, откаты")
def diagnostics(days: int = 7, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    days = max(1, min(days, 90))
    since = datetime.now(UTC) - timedelta(days=days)
    base = select(AIQueryLog).where(AIQueryLog.created_at >= since)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    by_status = dict(db.execute(select(AIQueryLog.status, func.count()).where(AIQueryLog.created_at >= since).group_by(AIQueryLog.status)).all())
    by_skill = db.execute(select(AIQueryLog.skill, func.count(), func.avg(AIQueryLog.confidence), func.avg(AIQueryLog.duration_ms))
                          .where(AIQueryLog.created_at >= since, AIQueryLog.skill.is_not(None)).group_by(AIQueryLog.skill)
                          .order_by(func.count().desc()).limit(40)).all()
    lat = db.execute(select(func.percentile_cont(0.5).within_group(AIQueryLog.duration_ms), func.percentile_cont(0.95).within_group(AIQueryLog.duration_ms))
                     .where(AIQueryLog.created_at >= since)).one()
    fallbacks = dict(db.execute(select(AIQueryLog.fallback, func.count()).where(AIQueryLog.created_at >= since, AIQueryLog.fallback.is_not(None))
                                .group_by(AIQueryLog.fallback)).all())
    provider_calls = db.scalar(select(func.count()).where(AIQueryLog.created_at >= since, AIQueryLog.provider_used.is_(True))) or 0
    low = db.scalar(select(func.count()).where(AIQueryLog.created_at >= since, AIQueryLog.confidence < 0.30)) or 0
    misses = db.execute(select(AIQueryLog.question, AIQueryLog.status, AIQueryLog.confidence, AIQueryLog.created_at)
                        .where(AIQueryLog.created_at >= since, AIQueryLog.status.in_(["not_understood", "clarify", "invalid_plan", "error"]))
                        .order_by(AIQueryLog.created_at.desc()).limit(15)).all()
    env = _env(db, current, "", "normal")
    return {
        "period_days": days, "total": total, "by_status": by_status,
        "latency_ms": {"p50": round(lat[0]) if lat[0] is not None else None, "p95": round(lat[1]) if lat[1] is not None else None},
        "low_confidence": low, "provider_calls": provider_calls, "fallbacks": fallbacks,
        "skills": [{"skill": s, "count": n, "avg_confidence": round(c, 3) if c is not None else None, "avg_ms": round(ms) if ms else None}
                   for s, n, c, ms in by_skill],
        "recent_misses": [{"question": q[:120], "status": st, "confidence": c, "at": at.isoformat()} for q, st, c, at in misses],
        "nlu": classifier_info(), "provider": providers.load(db).public(),
        "models": [s.meta() for s in env.states().values()], "datasets": catalog_summary(),
    }
