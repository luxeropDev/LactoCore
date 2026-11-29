"""Manual identity resolution: link events the importer could not attribute confidently.

The importer never guesses: rows whose animal is ambiguous (reused inventory number, duplicated
INZh, date outside every lifecycle) keep ``animal_id = NULL`` or a low-confidence link. Here an
authorised user reviews the candidates and decides. The source row and the original values stay
untouched; the decision is stored on the event (``resolution_status = manual``) and in the audit log.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P, can_resolve_category
from app.db.session import get_db
from app.etl.normalize import inventory_key, normalize_inzh
from app.models import (
    Animal,
    AnimalIdentifier,
    Calving,
    Departure,
    GroupMovement,
    ImportSourceRecord,
    Insemination,
    MilkMeasurement,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)
from app.services import serializers as S
from app.services.audit import audit

router = APIRouter(prefix="/api/identity", tags=["identity"])

# entity type → (model, label, data-quality category used for role scope, read permission, female only)
ENTITIES = {
    "insemination": (Insemination, "Осеменение", "reproduction", P.REPRO_READ, True),
    "calving": (Calving, "Отёл", "reproduction", P.CALVING_READ, True),
    "milk": (MilkMeasurement, "Контрольная дойка", "productivity", P.MILK_READ, True),
    "vet_record": (VeterinaryRecord, "Ветеринарная запись", "veterinary", P.VET_READ, False),
    "vet_event": (VeterinaryEvent, "Ветмероприятие", "veterinary", P.VET_EVENTS_READ, False),
    "movement": (GroupMovement, "Перемещение", "lifecycle", P.MOVEMENTS_READ, False),
    "departure": (Departure, "Выбытие", "lifecycle", P.DEPARTURES_READ, False),
}
OPEN_STATUSES = ("unresolved", "ambiguous", "resolved_low")


def _item(etype: str, o, animals: dict[int, Animal]) -> dict:
    _model, label, category, _perm, _f = ENTITIES[etype]
    return {"entity_type": etype, "entity_label": label, "category": category, "id": o.id, "date": S.d(o.event_date),
            "inventory_raw": o.inventory_raw, "inzh_raw": o.inzh_raw, "status": o.resolution_status,
            "status_label": S.RESOLUTION_LABELS.get(o.resolution_status), "confidence": o.resolution_confidence, "note": o.resolution_note,
            "source": {"sheet": o.source_sheet, "row": o.source_row, "job_id": o.source_job_id}, "raw": o.raw,
            "animal": S.animal_brief(animals.get(o.animal_id)) if o.animal_id else None}


@router.get("/unresolved", summary="События, требующие ручного сопоставления с животным")
def unresolved(entity_type: str | None = None, status: str | None = Query(None, description="unresolved,ambiguous,resolved_low"),
               q: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
               db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.QUALITY_READ))):
    statuses = [s for s in (status or "").split(",") if s in OPEN_STATUSES] or list(OPEN_STATUSES)
    rows: list[tuple[str, object]] = []
    counts: dict[str, int] = {}
    for etype, (model, _label, _cat, perm, _f) in ENTITIES.items():
        if entity_type and etype != entity_type:
            continue
        if not current.has(perm):  # e.g. operators never see veterinary rows
            continue
        stmt = select(model).where(model.resolution_status.in_(statuses))
        if model is VeterinaryEvent:
            stmt = stmt.where(VeterinaryEvent.scope == "animal")
        if q:
            stmt = stmt.where(or_(model.inventory_raw == q.strip(), model.inzh_raw.ilike(f"%{q.strip()}%")))
        found = db.scalars(stmt.order_by(model.event_date.desc().nulls_last()).limit(5000)).unique().all()
        counts[etype] = len(found)
        rows += [(etype, o) for o in found]
    rows.sort(key=lambda r: (r[1].event_date or date.min, r[1].id), reverse=True)
    total = len(rows)
    chunk = rows[(page - 1) * page_size: page * page_size]
    ids = {o.animal_id for _e, o in chunk if o.animal_id}
    animals = {a.id: a for a in db.scalars(select(Animal).where(Animal.id.in_(ids)))} if ids else {}
    return {"items": [_item(e, o, animals) for e, o in chunk], "total": total, "page": page, "page_size": page_size, "by_entity": counts}


def _get(db: Session, etype: str, entity_id: int, current: CurrentUser):
    if etype not in ENTITIES:
        raise HTTPException(404, "Неизвестный тип события")
    model, _label, _cat, perm, _f = ENTITIES[etype]
    if not current.has(perm):
        raise HTTPException(403, "Недостаточно прав для просмотра этого журнала")
    o = db.get(model, entity_id)
    if not o:
        raise HTTPException(404, "Событие не найдено")
    return o


def _lifecycle(a: Animal) -> tuple[date | None, date | None]:
    start = a.arrival_date if a.origin_type in ("purchase", "import") and a.arrival_date else (a.birth_date or a.arrival_date)
    return start, a.departure_date


@router.get("/{entity_type}/{entity_id}/candidates", summary="Кандидаты для сопоставления события")
def candidates(entity_type: str, entity_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.QUALITY_READ))):
    o = _get(db, entity_type, entity_id, current)
    inv = inventory_key(o.inventory_raw)
    inzh = normalize_inzh(o.inzh_raw).value if o.inzh_raw else None
    conds = []
    if inv:
        hist = select(AnimalIdentifier.animal_id).where(AnimalIdentifier.id_type == "inventory", AnimalIdentifier.value == inv)
        conds += [Animal.inventory_number == inv, Animal.id.in_(hist)]
    if inzh:
        conds.append(Animal.inzh == inzh)
    found = db.scalars(select(Animal).where(or_(*conds)).limit(50)).all() if conds else []
    d = o.event_date
    out = []
    for a in found:
        start, end = _lifecycle(a)
        alive = None
        if d:
            alive = (start is None or start - timedelta(days=2) <= d) and (end is None or d <= end + timedelta(days=2))
        periods = [{"value": i.value, "valid_from": S.d(i.valid_from), "valid_to": S.d(i.valid_to)} for i in a.identifiers if i.id_type == "inventory"]
        reasons = []
        if inv and (a.inventory_number == inv or any(p["value"] == inv for p in periods)):
            reasons.append(f"инв. № {inv}")
        if inzh and a.inzh == inzh:
            reasons.append("ИНЖ совпадает")
        if alive is True:
            reasons.append("числилось в стаде на дату события")
        elif alive is False:
            reasons.append("на дату события не числилось в стаде")
        out.append({**S.animal_brief(a), "lifecycle": {"start": S.d(start), "end": S.d(end)}, "on_farm_at_event": alive,
                    "inventory_periods": periods, "match_reasons": reasons})
    out.sort(key=lambda c: (c["on_farm_at_event"] is not True, c["id"]))
    animals = {a.id: a for a in found}
    if o.animal_id and o.animal_id not in animals:
        linked = db.get(Animal, o.animal_id)
        if linked:
            animals[linked.id] = linked
    return {"event": _item(entity_type, o, animals), "candidates": out}


class ResolveIn(BaseModel):
    action: Literal["link", "confirm", "unlink"]
    animal_id: int | None = None
    note: str = Field(min_length=3, max_length=1000, description="Основание решения: что проверено")


@router.post("/{entity_type}/{entity_id}/resolve", summary="Сопоставить событие с животным вручную")
def resolve(entity_type: str, entity_id: int, body: ResolveIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
            current: CurrentUser = Depends(require(P.QUALITY_RESOLVE))):
    o = _get(db, entity_type, entity_id, current)
    _model, label, category, _perm, female = ENTITIES[entity_type]
    if not can_resolve_category(current.roles, category):
        raise HTTPException(403, "Ваша роль не может сопоставлять события этого журнала")
    old_animal, old_status, old_note = o.animal_id, o.resolution_status, o.resolution_note
    stamp = f"{current.name}, {datetime.now(UTC):%d.%m.%Y}"
    if body.action == "link":
        if not body.animal_id:
            raise HTTPException(422, "Укажите животное")
        a = db.get(Animal, body.animal_id)
        if not a:
            raise HTTPException(422, "Животное не найдено")
        if female and a.sex == "M":
            raise HTTPException(422, f"{label} применимо только к самкам")
        if o.event_date and a.birth_date and o.event_date < a.birth_date:
            raise HTTPException(422, f"Дата события ({o.event_date:%d.%m.%Y}) раньше рождения животного ({a.birth_date:%d.%m.%Y})")
        o.animal_id = a.id
        o.resolution_status, o.resolution_confidence = "manual", 1.0
        o.resolution_note = f"Сопоставлено вручную ({stamp}): {body.note}" + (f" · исходно: {old_note}" if old_note else "")
    elif body.action == "confirm":
        if not o.animal_id:
            raise HTTPException(422, "Событие не связано с животным — подтверждать нечего")
        o.resolution_status, o.resolution_confidence = "manual", 1.0
        o.resolution_note = f"Связь подтверждена ({stamp}): {body.note}" + (f" · исходно: {old_note}" if old_note else "")
    else:
        o.animal_id = None
        o.resolution_status, o.resolution_confidence = "unresolved", 0.0
        o.resolution_note = f"Связь снята вручную ({stamp}): {body.note}" + (f" · исходно: {old_note}" if old_note else "")
    if isinstance(o, Insemination):
        for u in db.scalars(select(UltrasoundResult).where(UltrasoundResult.insemination_id == o.id)):
            u.animal_id = o.animal_id
    side: dict = {}
    if isinstance(o, Departure) and body.action == "link" and o.event_date:
        a = db.get(Animal, o.animal_id)
        if a.departure_date is None or o.event_date < a.departure_date:
            a.departure_date = o.event_date
            for ident in a.identifiers:
                if ident.id_type == "inventory" and ident.valid_to is None:
                    ident.valid_to = o.event_date
        if a.status == "active" and o.departure_type in ("sold", "culled", "dead"):
            side["status"] = [a.status, o.departure_type]
            a.status, a.status_raw = o.departure_type, S.STATUS_LABELS[o.departure_type]
    # reflect the decision in the import ledger so the import review list no longer shows the row
    for rec in db.scalars(select(ImportSourceRecord).where(ImportSourceRecord.entity_type == entity_type, ImportSourceRecord.entity_id == o.id,
                                                           ImportSourceRecord.status == "review")):
        if o.resolution_status == "manual":
            rec.status, rec.message = "imported", f"{rec.message or ''} → решено вручную: {stamp}".strip()
    db.flush()
    if isinstance(o, (Calving, MilkMeasurement)):
        from app.etl.pipeline import rebuild_lactations

        affected = [x for x in {old_animal, o.animal_id} if x]
        if affected:
            rebuild_lactations(db, affected)
    if o.resolution_status == "manual":
        from app.models import Anomaly

        fp = f"UNRESOLVED:{entity_type}:{o.id}"
        an = db.scalar(select(Anomaly).where(Anomaly.fingerprint == fp, Anomaly.status.in_(["open", "reviewed"])))
        if an:
            an.status, an.resolved_by_id, an.resolved_by_name, an.resolved_at = "resolved", current.id, current.name, datetime.now(UTC)
            an.resolution_note = f"Событие сопоставлено вручную: {body.note}"
    audit(db, current, "identity.resolve", entity_type, o.id,
          {"action": body.action, "animal_id": [old_animal, o.animal_id], "status": [old_status, o.resolution_status], "note": body.note, **side},
          client_ip(request))
    db.commit()
    from app.api.routes.events import recheck_quality

    bg.add_task(recheck_quality, old_animal, o.animal_id)
    animals = {o.animal_id: db.get(Animal, o.animal_id)} if o.animal_id else {}
    return _item(entity_type, o, animals)
