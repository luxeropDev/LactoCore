from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.routes.animals import tabular_response
from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P, can_resolve_category
from app.db.session import get_db
from app.models import Animal, Anomaly, User
from app.services import serializers as S
from app.services.anomalies import CATEGORY_LABELS, detect_anomalies
from app.services.audit import audit

router = APIRouter(prefix="/api/anomalies", tags=["data-quality"])
SEV = case((Anomaly.severity == "critical", 0), (Anomaly.severity == "high", 1), (Anomaly.severity == "medium", 2), else_=3)


def _ser(a: Anomaly, animal: Animal | None, assignee: str | None = None) -> dict:
    return {"id": a.id, "code": a.code, "category": a.category, "category_label": CATEGORY_LABELS.get(a.category), "severity": a.severity,
            "title": a.title, "description": a.description, "suggested_action": a.suggested_action, "animal": S.animal_brief(animal),
            "entity_type": a.entity_type, "entity_id": a.entity_id, "source_sheet": a.source_sheet, "source_row": a.source_row,
            "details": a.details, "status": a.status, "resolution_note": a.resolution_note, "assigned_to_id": a.assigned_to_id,
            "assigned_to": assignee, "resolved_by": a.resolved_by_name, "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "detected_at": a.detected_at.isoformat() if a.detected_at else None}


def _query(category, severity, status, code, q, animal_id):
    stmt = select(Anomaly, Animal).outerjoin(Animal, Animal.id == Anomaly.animal_id)
    if category:
        stmt = stmt.where(Anomaly.category.in_(category.split(",")))
    if severity:
        stmt = stmt.where(Anomaly.severity.in_(severity.split(",")))
    if status and status != "all":
        stmt = stmt.where(Anomaly.status.in_(status.split(",")))
    if code:
        stmt = stmt.where(Anomaly.code == code)
    if animal_id:
        stmt = stmt.where(Anomaly.animal_id == animal_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where((Anomaly.title.ilike(like)) | (Anomaly.description.ilike(like)) | (Animal.inventory_number == q) | (Animal.inzh.ilike(like)))
    return stmt


@router.get("", summary="Список аномалий данных")
def list_anomalies(category: str | None = None, severity: str | None = None, status: str | None = "open,reviewed", code: str | None = None,
                   q: str | None = None, animal_id: int | None = None, sort: Literal["severity", "detected", "category"] = "severity",
                   page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                   db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.QUALITY_READ))):
    stmt = _query(category, severity, status, code, q, animal_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = {"severity": [SEV, Anomaly.detected_at.desc()], "detected": [Anomaly.detected_at.desc()], "category": [Anomaly.category, SEV]}[sort]
    rows = db.execute(stmt.order_by(*order, Anomaly.id).offset((page - 1) * page_size).limit(page_size)).all()
    users = {u.id: u.full_name for u in db.scalars(select(User))}
    return {"items": [_ser(a, an, users.get(a.assigned_to_id)) for a, an in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/summary", summary="Сводка качества данных")
def summary(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.QUALITY_READ))):
    by_status = dict(db.execute(select(Anomaly.status, func.count()).group_by(Anomaly.status)).all())
    open_q = select(Anomaly).where(Anomaly.status.in_(["open", "reviewed"])).subquery()
    by_sev = dict(db.execute(select(open_q.c.severity, func.count()).group_by(open_q.c.severity)).all())
    by_cat = dict(db.execute(select(open_q.c.category, func.count()).group_by(open_q.c.category)).all())
    by_code = [{"code": c, "title": t, "category": cat, "severity": s, "count": n} for c, t, cat, s, n in db.execute(
        select(open_q.c.code, func.min(open_q.c.title), func.min(open_q.c.category), func.min(open_q.c.severity), func.count())
        .group_by(open_q.c.code).order_by(func.count().desc()))]
    animals_total = db.scalar(select(func.count(Animal.id)))
    affected = db.scalar(select(func.count(func.distinct(open_q.c.animal_id))))
    return {"by_status": by_status, "by_severity": by_sev, "by_category": by_cat, "by_code": by_code, "categories": CATEGORY_LABELS,
            "animals_total": animals_total, "animals_affected": affected,
            "clean_share": round(100 * (1 - affected / animals_total), 1) if animals_total else None,
            "last_check": db.scalar(select(func.max(Anomaly.last_seen_at)))}


class AnomalyPatch(BaseModel):
    status: Literal["open", "reviewed", "resolved", "dismissed"] | None = None
    resolution_note: str | None = Field(None, max_length=2000)
    assigned_to_id: int | None = None


@router.patch("/{anomaly_id}", summary="Изменить статус/назначение/комментарий")
def update_anomaly(anomaly_id: int, body: AnomalyPatch, request: Request, db: Session = Depends(get_db),
                   current: CurrentUser = Depends(require(P.QUALITY_RESOLVE))):
    a = db.get(Anomaly, anomaly_id)
    if not a:
        raise HTTPException(404, "Запись не найдена")
    if not can_resolve_category(current.roles, a.category):
        raise HTTPException(403, "Ваша роль не может закрывать замечания этой категории")
    if body.status in ("resolved", "dismissed") and not (body.resolution_note or a.resolution_note):
        raise HTTPException(422, "Укажите комментарий: что проверено и какое решение принято")
    old = a.status
    if body.status:
        a.status = body.status
        if body.status in ("resolved", "dismissed"):
            a.resolved_by_id, a.resolved_by_name, a.resolved_at = current.id, current.name, datetime.now(UTC)
    if body.resolution_note is not None:
        a.resolution_note = body.resolution_note
    if "assigned_to_id" in body.model_fields_set:
        if body.assigned_to_id and not db.get(User, body.assigned_to_id):
            raise HTTPException(422, "Пользователь не найден")
        a.assigned_to_id = body.assigned_to_id
    if body.status and body.status != old:
        from app.ml.service import feedback_from_anomaly

        feedback_from_anomaly(db, a, body.status, a.resolution_note, current.id, current.name)
    audit(db, current, "anomaly.update", "anomaly", a.id, {"status": [old, a.status], "note": body.resolution_note}, client_ip(request))
    db.commit()
    animal = db.get(Animal, a.animal_id) if a.animal_id else None
    return _ser(a, animal)


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    status: Literal["reviewed", "resolved", "dismissed"]
    resolution_note: str = Field(min_length=2, max_length=2000)


@router.post("/bulk", summary="Массовое изменение статуса")
def bulk(body: BulkIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.QUALITY_RESOLVE))):
    done, skipped = 0, 0
    now = datetime.now(UTC)
    for a in db.scalars(select(Anomaly).where(Anomaly.id.in_(body.ids))):
        if not can_resolve_category(current.roles, a.category):
            skipped += 1
            continue
        if a.status != body.status:
            from app.ml.service import feedback_from_anomaly

            feedback_from_anomaly(db, a, body.status, body.resolution_note, current.id, current.name)
        a.status, a.resolution_note = body.status, body.resolution_note
        if body.status != "reviewed":
            a.resolved_by_id, a.resolved_by_name, a.resolved_at = current.id, current.name, now
        done += 1
    audit(db, current, "anomaly.bulk", "anomaly", None, {"ids": body.ids[:50], "status": body.status, "count": done}, client_ip(request))
    db.commit()
    return {"updated": done, "skipped": skipped}


@router.post("/rescan", summary="Перепроверить данные всего стада")
def rescan(request: Request, background: bool = Query(False, description="Выполнить как фоновую задачу (рекомендуется для больших стад)"),
           db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.QUALITY_RESOLVE))):
    if background:
        from app.services import jobs

        job = jobs.enqueue(db, "quality.rescan", {}, current, dedupe_key="quality.rescan")
        audit(db, current, "anomaly.rescan_queued", "job", job.id, None, client_ip(request))
        db.commit()
        jobs.notify()
        return {"job": jobs.job_dict(job)}
    stats = detect_anomalies(db)
    audit(db, current, "anomaly.rescan", "anomaly", None, stats, client_ip(request))
    db.commit()
    return stats


@router.get("/export", summary="Экспорт списка аномалий")
def export(fmt: Literal["csv", "xlsx"] = "xlsx", category: str | None = None, severity: str | None = None, status: str | None = "open,reviewed",
           db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.EXPORT))):
    rows = db.execute(_query(category, severity, status, None, None, None).order_by(SEV, Anomaly.id).limit(50000)).all()
    headers = ["ID", "Важность", "Категория", "Код", "Заголовок", "Описание", "Инв. №", "ИНЖ", "Лист", "Строка", "Рекомендация", "Статус", "Комментарий"]
    data = [[a.id, a.severity, CATEGORY_LABELS.get(a.category), a.code, a.title, a.description, an.inventory_number if an else None,
             an.inzh if an else None, a.source_sheet, a.source_row, a.suggested_action, a.status, a.resolution_note] for a, an in rows]
    return tabular_response("lactocore-data-quality", headers, data, fmt)


@router.get("/users", summary="Пользователи для назначения")
def assignees(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.QUALITY_RESOLVE))):
    return [{"id": u.id, "name": u.full_name, "roles": u.role_codes} for u in db.scalars(select(User).where(User.is_active.is_(True)))]
