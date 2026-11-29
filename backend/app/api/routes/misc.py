"""Reports, AI assistant, audit log, settings/users and the public QR verification page."""
from __future__ import annotations

import io
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.intents import CATALOG
from app.ai.llm import LLMProvider
from app.ai.service import SUGGESTIONS, answer
from app.api.routes.animals import tabular_response
from app.core.clock import farm_today
from app.core.config import get_settings
from app.core.deps import CurrentUser, client_ip, get_current_user, require
from app.core.permissions import ROLE_LABELS, ROLE_PERMISSIONS, P
from app.db.session import get_db
from app.etl.normalize import BREEDS, GROUPS, STATUS_LABELS
from app.models import AIQueryLog, Animal, AppSetting, AuditLog, ImportJob, User
from app.pdf.passport import build_table_pdf
from app.services import analytics, screening
from app.services import serializers as S
from app.services.audit import audit
from app.services.dataset import dataset_state

# ============================================================================ reports
reports = APIRouter(prefix="/api/reports", tags=["reports"])


def _pdf(name: str, data: bytes):
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


@reports.get("/herd", summary="Отчёт о структуре стада (PDF/XLSX)")
def herd_report(request: Request, fmt: Literal["pdf", "xlsx"] = "pdf", db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.REPORTS))):
    d = analytics.dashboard(db, 12)
    rows = [[g["name"], g["count"]] for g in d["groups"]] + [["", ""]] + [[s["label"], s["count"]] for s in d["statuses"]]
    audit(db, current, "report.herd", "report", None, {"fmt": fmt}, client_ip(request))
    db.commit()
    k = d["kpis"]
    if fmt == "xlsx":
        return tabular_response("lactocore-herd", ["Показатель", "Голов"], [["Активное поголовье", k["active"]], ["Дойные коровы", k["dairy_cows"]],
                                                                         ["Тёлки", k["heifers"]], ["Телята", k["calves"]], ["", ""]] + rows, "xlsx")
    return _pdf("lactocore-herd", build_table_pdf(
        "Структура стада", f"{get_settings().farm_name} · данные на {date.fromisoformat(d['as_of']):%d.%m.%Y}", ["Группа / статус", "Голов"], rows, [130, 50],
        [f"Активное поголовье: {k['active']}; дойные коровы: {k['dairy_cows']}; тёлки: {k['heifers']}; телята: {k['calves']}; в госпитале: {k['hospital']}."]
        + (["Отчёт сформирован на демонстрационных данных."] if d["dataset"]["is_demo"] else [])))


@reports.get("/productivity", summary="Отчёт о продуктивности по месяцам")
def productivity_report(fmt: Literal["pdf", "xlsx"] = "pdf", months: int = Query(24, ge=1, le=120), db: Session = Depends(get_db),
                        current: CurrentUser = Depends(require(P.REPORTS, P.MILK_READ))):
    data = analytics.monthly_productivity(db, months)
    headers = ["Месяц", "Доек", "Коров", "Ср. удой, кг", "Жир, %", "Белок, %", "СОМК, тыс./мл", "Доля СОМК > 200, %"]
    rows = [[r["month"], r["tests"], r["cows"], r["avg_milk"], r["avg_fat"], r["avg_protein"], r["avg_scc"], r["share_scc_over_200"]] for r in data]
    if fmt == "xlsx":
        return tabular_response("lactocore-productivity", headers, rows, "xlsx")
    return _pdf("lactocore-productivity", build_table_pdf("Продуктивность стада", f"Контрольные дойки за {months} мес.", headers, rows,
                                                       [22, 16, 16, 24, 20, 20, 30, 32], ["Недопустимые значения исключены из средних."]))


@reports.get("/veterinary", summary="Ветеринарный отчёт")
def vet_report(fmt: Literal["pdf", "xlsx"] = "pdf", year: int | None = None, db: Session = Depends(get_db),
               current: CurrentUser = Depends(require(P.REPORTS, P.VET_READ))):
    a = analytics.herd_analytics(db, year)["veterinary"]
    headers = ["Диагноз", "Случаев"]
    rows = [[x["diagnosis"], x["count"]] for x in a["top_diagnoses"]] + [["", ""]] + [[f"Категория: {x['label']}", x["count"]] for x in a["by_category"]]
    if fmt == "xlsx":
        return tabular_response("lactocore-veterinary", headers, rows, "xlsx")
    return _pdf("lactocore-veterinary", build_table_pdf("Ветеринарный отчёт", f"{'За ' + str(year) + ' год' if year else 'За весь период'}", headers, rows, [130, 50]))


@reports.get("/screening", summary="Отчёт скрининга (объяснимые правила)")
def screening_report(fmt: Literal["pdf", "xlsx"] = "pdf", db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.REPORTS, P.MILK_READ))):
    r = screening.screen(db, "medium")
    headers = ["Инв. №", "Кличка", "Группа", "Балл", "Уровень", "Сработавшие правила"]
    rows = [[i["animal"]["inventory_number"], i["animal"]["name"], i["animal"]["group"], i["score"], {"high": "высокий", "medium": "средний"}[i["level"]],
             "; ".join(f"{c['label']} ({c['evidence']})" for c in i["contributions"])] for i in r["items"] if i["animal"]]
    if fmt == "xlsx":
        return tabular_response("lactocore-screening", headers, rows, "xlsx")
    return _pdf("lactocore-screening", build_table_pdf("Скрининг вымени и продуктивности", f"{r['version']} · последняя дойка {r['as_of']}", headers, rows,
                                                    [16, 22, 24, 12, 16, 90], [r["disclaimer"]]))


@reports.get("/data-quality", summary="Отчёт о качестве данных")
def dq_report(fmt: Literal["pdf", "xlsx"] = "pdf", db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.REPORTS, P.QUALITY_READ))):
    from app.models import Anomaly
    from app.services.anomalies import CATEGORY_LABELS

    rows = [[CATEGORY_LABELS.get(c, c), t, s, n] for c, t, s, n in db.execute(
        select(Anomaly.category, func.min(Anomaly.title), func.min(Anomaly.severity), func.count()).where(Anomaly.status.in_(["open", "reviewed"]))
        .group_by(Anomaly.category, Anomaly.code).order_by(Anomaly.category, func.count().desc()))]
    headers = ["Категория", "Проблема", "Важность", "Открыто"]
    if fmt == "xlsx":
        return tabular_response("lactocore-data-quality-summary", headers, rows, "xlsx")
    return _pdf("lactocore-data-quality", build_table_pdf("Качество данных", "Открытые замечания по категориям", headers, rows, [34, 100, 22, 24]))


# ============================================================================ AI
ai = APIRouter(prefix="/api/ai", tags=["ai"])


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)


@ai.post("/query", summary="Вопрос на естественном языке → безопасный запрос только на чтение")
def ask(body: AskIn, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    return answer(db, current, body.question)


@ai.get("/status")
def ai_status(current: CurrentUser = Depends(require(P.AI_QUERY))):
    llm = LLMProvider()
    return {"llm_enabled": llm.enabled, "provider": llm.provider if llm.enabled else None, "model": llm.model if llm.enabled else None,
            "fallback": "Встроенный разбор запросов (правила)", "suggestions": SUGGESTIONS,
            "intents": [{"name": i.name, "description": i.description, "allowed": current.has(i.permission), "examples": i.examples} for i in CATALOG.values()]}


@ai.get("/history")
def ai_history(db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.AI_QUERY))):
    rows = db.scalars(select(AIQueryLog).where(AIQueryLog.user_id == current.id).order_by(AIQueryLog.created_at.desc()).limit(30))
    return [{"question": r.question, "status": r.status, "engine": r.engine, "rows": r.row_count, "at": r.created_at.isoformat()} for r in rows]


# ============================================================================ audit
audit_router = APIRouter(prefix="/api/audit", tags=["audit"])


@audit_router.get("", summary="Журнал аудита")
def audit_log(user: str | None = None, action: str | None = None, entity_type: str | None = None, date_from: date | None = None,
              date_to: date | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, le=200),
              db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.AUDIT_READ))):
    stmt = select(AuditLog)
    if user:
        stmt = stmt.where(AuditLog.username == user)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"{action}%"))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if date_from:
        stmt = stmt.where(func.date(AuditLog.created_at) >= date_from)
    if date_to:
        stmt = stmt.where(func.date(AuditLog.created_at) <= date_to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    actions = [a for (a,) in db.execute(select(AuditLog.action).distinct().order_by(AuditLog.action))]
    return {"total": total, "page": page, "page_size": page_size, "actions": actions,
            "items": [{"id": r.id, "at": r.created_at.isoformat(), "user": r.username, "action": r.action, "entity_type": r.entity_type,
                       "entity_id": r.entity_id, "meta": r.meta, "ip": r.ip} for r in rows]}


# ============================================================================ settings & users
settings_router = APIRouter(prefix="/api/settings", tags=["settings"])

DEFAULTS = {"farm_name": None, "farm_region": "Северо-Казахстанская область", "date_format": "DD.MM.YYYY", "scc_threshold": 200,
            "registry_page_size": 25, "language": "ru"}


@settings_router.get("", summary="Настройки фермы, справочники, параметры импорта и ИИ")
def get_settings_view(db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)):
    s = get_settings()
    stored = {x.key: x.value for x in db.scalars(select(AppSetting))}
    farm = {**DEFAULTS, "farm_name": s.farm_name, **stored}
    llm = LLMProvider()
    return {
        "farm": farm,
        "identifiers": {"inzh_pattern": s.inzh_pattern, "rules": [
            "Пробелы, дефисы и точки удаляются; регистр приводится к верхнему.",
            "Кириллические буквы, похожие на латинские (К, Т…), заменяются латинскими.",
            "Отсутствующий префикс KZ восстанавливается только для формата T + 9 цифр (помечается как «восстановлен»).",
            "Усечённые и иные некорректные номера не используются для сопоставления и выносятся на проверку.",
            "Инвентарные номера не считаются уникальными: события связываются по дате и жизненному циклу животного."]},
        "import": {"max_upload_mb": s.max_upload_mb, "sheets": ["Реестр", "Осеменения", "Отёлы", "Контрольные дойки", "Ветжурнал", "Ветмероприятия",
                                                                 "Перемещения", "Выбытие", "Быки"],
                   "date_formats": ["ДД.ММ.ГГГГ", "ДД.ММ.ГГ", "ДД/ММ/ГГГГ", "ГГГГ-ММ-ДД", "серийные даты Excel"],
                   "idempotency": "Повторная загрузка того же файла не создаёт дублей (реестр строк по хэшу)."},
        "dictionaries": {"groups": [{"code": c, "name": n, "category": cat, "patterns": p} for c, n, cat, _s, p in GROUPS],
                         "breeds": [{"code": c, "name": n, "aliases": a} for c, n, a in BREEDS], "statuses": STATUS_LABELS},
        "ai": {"provider": s.ai_provider, "model": s.ai_model if llm.enabled else None, "enabled": llm.enabled, "key_configured": bool(s.ai_api_key),
               "query_timeout_ms": s.ai_query_timeout_ms, "max_rows": s.ai_max_rows,
               "note": "Ключ API задаётся только переменными окружения (AI_PROVIDER, AI_API_KEY, AI_MODEL, AI_BASE_URL) и не хранится в базе."},
        "roles": [{"code": r.value, "label": ROLE_LABELS[r], "permissions": sorted(p.value for p in ROLE_PERMISSIONS[r])} for r in ROLE_PERMISSIONS],
        "can_edit": current.has(P.SETTINGS_WRITE),
    }


class FarmSettingsIn(BaseModel):
    farm_name: str | None = Field(None, max_length=200)
    farm_region: str | None = Field(None, max_length=200)
    scc_threshold: int | None = Field(None, ge=50, le=1000)
    registry_page_size: int | None = Field(None, ge=10, le=200)


@settings_router.put("", summary="Изменить настройки фермы (руководитель)")
def put_settings(body: FarmSettingsIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    changed = {}
    for k, v in body.model_dump(exclude_unset=True).items():
        row = db.get(AppSetting, k)
        if row:
            row.value = v
        else:
            db.add(AppSetting(key=k, value=v))
        changed[k] = v
    audit(db, current, "settings.update", "settings", None, changed, client_ip(request))
    db.commit()
    return {"ok": True, "changed": changed}


@settings_router.get("/users", summary="Пользователи и роли (руководитель)")
def users(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.USERS_READ))):
    return [{"id": u.id, "username": u.username, "full_name": u.full_name, "position": u.position, "roles": u.role_codes,
             "is_active": u.is_active, "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None} for u in db.scalars(select(User).order_by(User.id))]


@settings_router.get("/system", summary="Состояние данных")
def system(db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    last = db.scalars(select(ImportJob).where(ImportJob.status == "completed").order_by(ImportJob.finished_at.desc()).limit(1)).first()
    return {"animals": db.scalar(select(func.count(Animal.id))), "data_as_of": analytics.data_as_of(db).isoformat(),
            "last_import": {"filename": last.filename, "is_demo": last.is_demo, "at": last.finished_at.isoformat() if last.finished_at else None} if last else None,
            "is_demo": dataset_state(db)["has_demo"],
            "version": "1.0.0"}


# ============================================================================ public verification (QR)
public = APIRouter(prefix="/api/public", tags=["public"])


def _mask(v: str | None) -> str | None:
    if not v:
        return None
    return v[:3] + "•" * max(0, len(v) - 7) + v[-4:] if len(v) > 7 else v


@public.get("/verify/{token}", summary="Публичная проверка паспорта по QR (ограниченный набор данных)")
def verify(token: str, db: Session = Depends(get_db)):
    if len(token) != 36:
        raise HTTPException(404, "Паспорт не найден")
    a = db.scalar(select(Animal).where(Animal.public_token == token))
    if not a:
        raise HTTPException(404, "Паспорт не найден")
    # Deliberately excludes veterinary data, employees, owners and exact identifiers.
    return {"valid": True, "farm": get_settings().farm_name, "inzh_masked": _mask(a.inzh), "breed": a.breed.name if a.breed else None,
            "sex": S.SEX_LABELS.get(a.sex or ""), "birth_year": a.birth_date.year if a.birth_date else None,
            "status": STATUS_LABELS.get(a.status), "checked_at": farm_today().isoformat(), "animal_id": a.id}
