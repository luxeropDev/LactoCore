"""Operational journals: reproduction, calvings, productivity, veterinary, events, movements, departures, milk safety."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P
from app.db.session import SessionLocal, get_db
from app.etl.normalize import diagnosis_category
from app.etl.pipeline import rebuild_lactations
from app.models import (
    Animal,
    AnimalIdentifier,
    Bull,
    Calf,
    Calving,
    Departure,
    GroupMovement,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    TechGroup,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)
from app.services import serializers as S
from app.services.analytics import data_as_of, monthly_productivity
from app.services.anomalies import detect_anomalies
from app.services.audit import audit

router = APIRouter(tags=["journals"])


def recheck_quality(*animal_ids: int | None) -> None:
    """Incremental re-check after a form: only the affected animals (and records sharing their identifiers).

    A full-herd scan is a separate operation (import, «Перепроверить», scheduled ``quality.rescan`` job).
    """
    ids = [i for i in animal_ids if i]
    if not ids:
        return
    db = SessionLocal()
    try:
        detect_anomalies(db, animal_ids=ids)
        db.commit()
    except Exception:
        db.rollback()
        import logging

        logging.getLogger("lactocore").exception("incremental quality check failed for %s", ids)
    finally:
        db.close()


# --------------------------------------------------------------------------- helpers

def _active_animal(db: Session, animal_id: int, female: bool = False) -> Animal:
    a = db.get(Animal, animal_id)
    if not a:
        raise HTTPException(404, "Животное не найдено")
    if a.status != "active":
        raise HTTPException(422, f"Животное выбыло ({S.STATUS_LABELS.get(a.status, a.status)}) — регистрация событий невозможна")
    if female and a.sex == "M":
        raise HTTPException(422, "Событие применимо только к самкам")
    return a


def _check_date(a: Animal, d: date, label: str = "Дата") -> None:
    if d > farm_today():
        raise HTTPException(422, f"{label} не может быть в будущем")
    if a.birth_date and d < a.birth_date:
        raise HTTPException(422, f"{label} раньше даты рождения животного ({a.birth_date:%d.%m.%Y})")


def _filtered(stmt: Select, model, db: Session, date_from: date | None, date_to: date | None, q: str | None, group_id: int | None,
              resolution: str | None, page: int, page_size: int, extra_order=None):
    stmt = stmt.outerjoin(Animal, Animal.id == model.animal_id)
    if date_from:
        stmt = stmt.where(model.event_date >= date_from)
    if date_to:
        stmt = stmt.where(model.event_date <= date_to)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Animal.inventory_number == q.strip(), Animal.inzh.ilike(like), Animal.name.ilike(like), model.inventory_raw == q.strip()))
    if group_id:
        stmt = stmt.where(Animal.current_group_id == group_id)
    if resolution == "issues":
        stmt = stmt.where(model.resolution_status != "resolved")
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    stmt = stmt.order_by(model.event_date.desc().nulls_last(), model.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).unique().all()
    ids = {r.animal_id for r in rows if r.animal_id}
    animals = {a.id: S.animal_brief(a) for a in db.scalars(select(Animal).where(Animal.id.in_(ids)))} if ids else {}
    return rows, animals, total


def _page(items, total, page, page_size):
    return {"items": items, "total": total, "page": page, "page_size": page_size}




# --------------------------------------------------------------------------- reproduction

@router.get("/api/reproduction", summary="Журнал осеменений и УЗИ")
def list_inseminations(date_from: date | None = None, date_to: date | None = None, q: str | None = None, group_id: int | None = None,
                       resolution: str | None = None, bull_id: int | None = None, result: str | None = None,
                       page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                       db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.REPRO_READ))):
    stmt = select(Insemination)
    if bull_id:
        stmt = stmt.where(Insemination.bull_id == bull_id)
    if result == "none":
        stmt = stmt.where(~Insemination.id.in_(select(UltrasoundResult.insemination_id).where(UltrasoundResult.result.is_not(None))))
    elif result:
        stmt = stmt.where(Insemination.id.in_(select(UltrasoundResult.insemination_id).where(UltrasoundResult.result == result)))
    rows, animals, total = _filtered(stmt, Insemination, db, date_from, date_to, q, group_id, resolution, page, page_size)
    return _page([{**S.insemination(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size)


@router.get("/api/reproduction/summary")
def reproduction_summary(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.REPRO_READ))):
    """Dashboard reproduction tile (docs/metrics.md).

    Year = calendar year of the data reference date (data_as_of). inseminations = all inseminations of that year;
    diagnosed = those with at least one ultrasound result; conception_rate = pregnant / diagnosed (inseminations without a
    recorded ultrasound are excluded from the denominator — never assumed open). awaiting_diagnosis = inseminations of
    active animals performed 28–90 days before data_as_of that still have no ultrasound result.
    """
    as_of = data_as_of(db)
    year = as_of.year
    has = func.count(func.distinct(UltrasoundResult.insemination_id)).filter(UltrasoundResult.result.is_not(None))
    preg = func.count(func.distinct(UltrasoundResult.insemination_id)).filter(UltrasoundResult.result == "pregnant")
    total, diag, pregnant = db.execute(select(func.count(func.distinct(Insemination.id)), has, preg).select_from(Insemination)
                                       .outerjoin(UltrasoundResult, UltrasoundResult.insemination_id == Insemination.id)
                                       .where(func.extract("year", Insemination.event_date) == year)).one()
    monthly = [{"month": m.date().isoformat()[:7], "count": n} for m, n in db.execute(
        select(func.date_trunc("month", Insemination.event_date).label("m"), func.count()).where(Insemination.event_date > as_of - timedelta(days=365))
        .group_by("m").order_by("m"))]
    awaiting = db.scalar(select(func.count(Insemination.id)).join(Animal, Animal.id == Insemination.animal_id).where(
        Animal.status == "active", Insemination.event_date <= as_of - timedelta(days=28), Insemination.event_date > as_of - timedelta(days=90),
        ~Insemination.id.in_(select(UltrasoundResult.insemination_id).where(UltrasoundResult.result.is_not(None)))))
    return {"year": year, "as_of": as_of.isoformat(), "inseminations": total, "diagnosed": diag, "pregnant": pregnant,
            "conception_rate": round(100 * pregnant / diag, 1) if diag else None, "monthly": monthly, "awaiting_diagnosis": awaiting}


class InseminationIn(BaseModel):
    animal_id: int
    date: date
    bull_id: int | None = None
    semen_type: str | None = Field(None, max_length=32)
    technician: str | None = Field(None, max_length=128)
    heat_detection: str | None = Field(None, max_length=64)
    notes: str | None = None
    acknowledge_relationship: bool = Field(False, description="Подтверждаю осеменение несмотря на предупреждение о родстве")


@router.post("/api/reproduction", status_code=201, summary="Зарегистрировать осеменение (с проверкой родства)")
def create_insemination(body: InseminationIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                        current: CurrentUser = Depends(require(P.REPRO_WRITE))):
    a = _active_animal(db, body.animal_id, female=True)
    _check_date(a, body.date)
    bull = db.get(Bull, body.bull_id) if body.bull_id else None
    if body.bull_id and not bull:
        raise HTTPException(422, "Бык не найден в справочнике")
    rel = None
    if bull:
        from app.services.genealogy import relationship_check

        rel = relationship_check(db, a, bull)
        if rel["level"] == "warning" and not body.acknowledge_relationship:
            # not a hard ban (farm rules decide) — but never silently: the user must confirm having seen it
            raise HTTPException(409, {"code": "RELATIONSHIP_WARNING", "message": rel["message"], "check": rel})
    ins = Insemination(animal_id=a.id, event_date=body.date, bull_id=body.bull_id, bull_raw=bull.display_name if bull else None,
                       semen_type=body.semen_type, technician=body.technician or current.name, heat_detection=body.heat_detection,
                       notes=body.notes, resolution_status="manual", resolution_confidence=1.0, inventory_raw=a.inventory_number, created_by_id=current.id)
    db.add(ins)
    db.flush()
    audit(db, current, "insemination.create", "insemination", ins.id,
          {"animal_id": a.id, "date": body.date.isoformat(), "relationship": rel["level"] if rel else None,
           "offspring_inbreeding": rel["offspring_inbreeding"] if rel else None, "acknowledged": body.acknowledge_relationship}, client_ip(request))
    db.commit()
    bg.add_task(recheck_quality, a.id)
    return {**S.insemination(ins), "relationship_check": rel}


class UltrasoundIn(BaseModel):
    exam_date: date
    result: Literal["pregnant", "open", "doubtful"]
    examiner: str | None = None


@router.post("/api/reproduction/{insemination_id}/ultrasound", status_code=201, summary="Внести результат УЗИ")
def add_ultrasound(insemination_id: int, body: UltrasoundIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                   current: CurrentUser = Depends(require(P.REPRO_WRITE))):
    ins = db.get(Insemination, insemination_id)
    if not ins:
        raise HTTPException(404, "Осеменение не найдено")
    if ins.event_date and body.exam_date < ins.event_date:
        raise HTTPException(422, "Дата УЗИ раньше даты осеменения")
    if body.exam_date > farm_today():
        raise HTTPException(422, "Дата УЗИ в будущем")
    u = UltrasoundResult(animal_id=ins.animal_id, insemination_id=ins.id, exam_date=body.exam_date, result=body.result,
                         result_raw=S.US_LABELS[body.result], examiner=body.examiner or current.name, created_by_id=current.id)
    db.add(u)
    audit(db, current, "ultrasound.create", "insemination", ins.id, {"result": body.result}, client_ip(request))
    db.commit()
    db.refresh(ins)
    bg.add_task(recheck_quality, ins.animal_id)
    return S.insemination(ins)


# --------------------------------------------------------------------------- calvings

@router.get("/api/calvings", summary="Журнал отёлов")
def list_calvings(date_from: date | None = None, date_to: date | None = None, q: str | None = None, group_id: int | None = None,
                  resolution: str | None = None, complications: bool | None = None, twins: bool | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                  db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.CALVING_READ))):
    stmt = select(Calving)
    if complications:
        stmt = stmt.where(Calving.has_complications.is_(True))
    if twins:
        stmt = stmt.where(Calving.calf_count > 1)
    rows, animals, total = _filtered(stmt, Calving, db, date_from, date_to, q, group_id, resolution, page, page_size)
    return _page([{**S.calving(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size)


class CalfIn(BaseModel):
    sex: Literal["F", "M"] | None = None
    weight_kg: float | None = Field(None, gt=5, lt=90)
    inventory_number: str | None = Field(None, max_length=32)
    is_alive: bool = True


class CalvingIn(BaseModel):
    animal_id: int
    date: date
    course: Literal["normal", "assisted", "difficult", "caesarean"] = "normal"
    complications: str | None = None
    notes: str | None = None
    calves: list[CalfIn] = Field(default_factory=lambda: [CalfIn()], min_length=1, max_length=4)
    register_calves: bool = Field(True, description="Создать записи живых телят с инв. № в реестре")
    move_to_fresh: bool = Field(True, description="Перевести корову в группу «Новотельные»")


@router.post("/api/calvings", status_code=201, summary="Зарегистрировать отёл (в т.ч. двойню)")
def create_calving(body: CalvingIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                   current: CurrentUser = Depends(require(P.CALVING_WRITE))):
    a = _active_animal(db, body.animal_id, female=True)
    _check_date(a, body.date, "Дата отёла")
    prev = db.scalars(select(Calving).where(Calving.animal_id == a.id).order_by(Calving.event_date.desc()).limit(1)).first()
    if prev and prev.event_date and (body.date - prev.event_date).days < 300:
        raise HTTPException(422, f"Предыдущий отёл {prev.event_date:%d.%m.%Y} — интервал менее 300 дней")
    lact = (prev.lactation_number or db.scalar(select(func.count()).select_from(Calving).where(Calving.animal_id == a.id))) + 1 if prev else 1
    c = Calving(animal_id=a.id, event_date=body.date, lactation_number=lact, course=body.course, course_raw=S.CALVING_COURSE_LABELS[body.course],
                complications=body.complications, has_complications=bool(body.complications) or body.course in ("difficult", "caesarean"),
                calf_count=len(body.calves), notes=body.notes, resolution_status="manual", resolution_confidence=1.0,
                inventory_raw=a.inventory_number, created_by_id=current.id)
    for cf in body.calves:
        c.calves.append(Calf(sex=cf.sex, sex_raw={"F": "тёлочка", "M": "бычок"}.get(cf.sex or "", None), weight_kg=cf.weight_kg,
                             inventory_number=cf.inventory_number, is_alive=cf.is_alive))
    db.add(c)
    db.flush()
    created = []
    if body.register_calves and current.has(P.CALVING_WRITE):
        for calf in c.calves:
            if calf.is_alive and calf.inventory_number:
                if db.scalar(select(Animal.id).where(Animal.inventory_number == calf.inventory_number, Animal.status == "active")):
                    raise HTTPException(409, f"Инв. № телёнка {calf.inventory_number} уже занят")
                prof = db.scalar(select(TechGroup.id).where(TechGroup.code == "PROF"))
                ca = Animal(inventory_number=calf.inventory_number, sex=calf.sex, birth_date=body.date, mother_id=a.id, breed_id=a.breed_id,
                            origin_type="own", status="active", current_group_id=prof, inzh_status="missing", created_by_id=current.id,
                            father_bull_id=_last_bull(db, a.id, body.date))
                db.add(ca)
                db.flush()
                db.add(AnimalIdentifier(animal_id=ca.id, id_type="inventory", value=calf.inventory_number, value_raw=calf.inventory_number,
                                        valid_from=body.date, source="Регистрация при отёле"))
                calf.calf_animal_id = ca.id
                created.append(ca.id)
    if body.move_to_fresh:
        fresh = db.scalar(select(TechGroup.id).where(TechGroup.code == "NOV"))
        if fresh and a.current_group_id != fresh:
            db.add(GroupMovement(animal_id=a.id, event_date=body.date, from_group_id=a.current_group_id, to_group_id=fresh, reason="Отёл",
                                 responsible=current.name, resolution_status="manual", resolution_confidence=1.0, inventory_raw=a.inventory_number,
                                 created_by_id=current.id))
            a.current_group_id = fresh
    rebuild_lactations(db, [a.id])
    audit(db, current, "calving.create", "calving", c.id, {"animal_id": a.id, "calves": len(body.calves), "registered_calves": created}, client_ip(request))
    db.commit()
    bg.add_task(recheck_quality, a.id, *created)
    return S.calving(c)


def _last_bull(db: Session, animal_id: int, calving_date: date) -> int | None:
    return db.scalar(select(Insemination.bull_id).where(Insemination.animal_id == animal_id, Insemination.event_date <= calving_date - timedelta(days=250),
                                                        Insemination.event_date >= calving_date - timedelta(days=300)).order_by(Insemination.event_date.desc()).limit(1))


# --------------------------------------------------------------------------- productivity

@router.get("/api/productivity", summary="Контрольные дойки")
def list_milk(date_from: date | None = None, date_to: date | None = None, q: str | None = None, group_id: int | None = None,
              resolution: str | None = None, invalid: bool | None = None, scc_over: float | None = None,
              page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
              db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.MILK_READ))):
    stmt = select(MilkMeasurement)
    if invalid:
        stmt = stmt.where(MilkMeasurement.is_valid.is_(False))
    if scc_over:
        stmt = stmt.where(MilkMeasurement.scc_thousand > scc_over)
    rows, animals, total = _filtered(stmt, MilkMeasurement, db, date_from, date_to, q, group_id, resolution, page, page_size)
    restr: dict[int, list[MilkRestriction]] = {}
    for r in db.scalars(select(MilkRestriction).where(MilkRestriction.animal_id.in_(set(animals)))) if animals else []:
        restr.setdefault(r.animal_id, []).append(r)

    def flag(m: MilkMeasurement) -> bool:
        return bool(m.event_date and any(S.restriction_covers(r, m.event_date) for r in restr.get(m.animal_id, [])))

    return _page([{**S.milk(r), "animal": animals.get(r.animal_id), "under_restriction": flag(r)} for r in rows], total, page, page_size)


@router.get("/api/productivity/summary")
def productivity_summary(months: int = Query(24, ge=0, le=120), db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.MILK_READ))):
    return {"monthly": monthly_productivity(db, months or None), "as_of": data_as_of(db).isoformat()}


class MilkIn(BaseModel):
    animal_id: int
    date: date
    milk_kg: float = Field(ge=0, le=80)
    fat_pct: float | None = Field(None, ge=1.5, le=9)
    protein_pct: float | None = Field(None, ge=1.5, le=6.5)
    scc_thousand: float | None = Field(None, ge=1, le=20000)


@router.post("/api/productivity", status_code=201, summary="Внести контрольную дойку")
def create_milk(body: MilkIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                current: CurrentUser = Depends(require(P.MILK_WRITE))):
    a = _active_animal(db, body.animal_id, female=True)
    _check_date(a, body.date)
    if db.scalar(select(MilkMeasurement.id).where(MilkMeasurement.animal_id == a.id, MilkMeasurement.event_date == body.date)):
        raise HTTPException(409, "Контрольная дойка за эту дату уже внесена")
    m = MilkMeasurement(animal_id=a.id, event_date=body.date, milk_kg=body.milk_kg, fat_pct=body.fat_pct, protein_pct=body.protein_pct,
                        scc_thousand=body.scc_thousand, is_valid=True, resolution_status="manual", resolution_confidence=1.0,
                        inventory_raw=a.inventory_number, created_by_id=current.id)
    db.add(m)
    db.flush()
    rebuild_lactations(db, [a.id])
    audit(db, current, "milk.create", "milk", m.id, {"animal_id": a.id}, client_ip(request))
    from app.api.routes.ml import schedule_animal_inference
    from app.services import jobs

    schedule_animal_inference(db, a.id, current)
    db.commit()
    jobs.notify()
    bg.add_task(recheck_quality, a.id)
    active = [r for r in db.scalars(select(MilkRestriction).where(MilkRestriction.animal_id == a.id)) if S.restriction_covers(r, body.date)]
    out = S.milk(m)
    if active:
        out["restriction_warning"] = (f"На {body.date:%d.%m.%Y} действует ограничение на молоко ({active[0].medication}). "
                                      "Контрольная дойка записана, но молоко не направлять в общий сбор.")
    return out


# --------------------------------------------------------------------------- veterinary

@router.get("/api/veterinary", summary="Ветеринарный журнал")
def list_vet(date_from: date | None = None, date_to: date | None = None, q: str | None = None, group_id: int | None = None,
             resolution: str | None = None, category: str | None = None, incomplete: bool | None = None,
             page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
             db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.VET_READ))):
    stmt = select(VeterinaryRecord)
    if category:
        stmt = stmt.where(VeterinaryRecord.diagnosis_category == category)
    if incomplete:
        stmt = stmt.where(or_(VeterinaryRecord.diagnosis.is_(None), VeterinaryRecord.medication.is_(None)))
    rows, animals, total = _filtered(stmt, VeterinaryRecord, db, date_from, date_to, q, group_id, resolution, page, page_size)
    return _page([{**S.vet_record(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size)


class VetRestrictionIn(BaseModel):
    """Milk withdrawal decided together with the treatment (one transaction)."""

    end_date: date | None = Field(None, description="Только если срок выведения подтверждён инструкцией/наставлением")
    open_ended: bool = Field(False, description="Срок неизвестен — ограничение действует до снятия ветврачом")
    basis: str = Field(min_length=5, max_length=1000, description="Основание: инструкция к препарату, номер, срок выведения")
    medication_id: int | None = Field(None, description="Запись справочника препаратов, на которую опирается срок")

    @model_validator(mode="after")
    def _mode(self):
        if not self.open_ended and not self.end_date:
            raise ValueError("Укажите подтверждённую дату окончания ограничения или отметьте «срок неизвестен»")
        if self.open_ended and self.end_date:
            raise ValueError("Для ограничения без срока дата окончания не указывается")
        return self


class VetIn(BaseModel):
    animal_id: int
    date: date
    diagnosis: str = Field(min_length=2, max_length=255)
    treatment: str | None = None
    medication: str | None = Field(None, max_length=255)
    dose: str | None = Field(None, max_length=64)
    duration_days: int | None = Field(None, ge=1, le=120)
    outcome: str | None = Field(None, max_length=64)
    notes: str | None = None
    move_to_hospital: bool = False
    restriction: VetRestrictionIn | None = None
    restriction_not_required: str | None = Field(None, min_length=3, max_length=500,
                                                 description="Почему ограничение на молоко не требуется (если препарат указан)")

    @model_validator(mode="after")
    def _restriction_decision(self):
        if self.restriction and self.restriction_not_required:
            raise ValueError("Выберите одно: установить ограничение или указать, почему оно не требуется")
        if self.restriction and self.restriction.end_date and self.restriction.end_date < self.date:
            raise ValueError("Дата окончания ограничения раньше даты лечения")
        return self


@router.post("/api/veterinary", status_code=201, summary="Зарегистрировать заболевание/лечение и решение по молоку (только ветврач)")
def create_vet(body: VetIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.VET_WRITE))):
    a = _active_animal(db, body.animal_id)
    _check_date(a, body.date)
    if body.medication and not body.restriction and not body.restriction_not_required:
        # The treatment and the milk decision are one workflow: a medication without a decision is not accepted.
        raise HTTPException(422, "Указан препарат: установите ограничение на молоко или укажите, почему оно не требуется")
    if body.restriction and not current.has(P.RESTRICTIONS_WRITE):
        raise HTTPException(403, "Недостаточно прав для установки ограничения на молоко")
    med_ref = None
    if body.restriction and body.restriction.medication_id:
        from app.models import Medication

        med_ref = db.get(Medication, body.restriction.medication_id)
        if not med_ref:
            raise HTTPException(422, "Препарат не найден в справочнике")
    v = VeterinaryRecord(animal_id=a.id, event_date=body.date, diagnosis=body.diagnosis, diagnosis_category=diagnosis_category(body.diagnosis),
                         treatment=body.treatment, medication=body.medication, dose=body.dose, duration_days=body.duration_days,
                         end_date=body.date + timedelta(days=body.duration_days - 1) if body.duration_days else None,
                         veterinarian=current.name, outcome=body.outcome, notes=body.notes, resolution_status="manual",
                         resolution_confidence=1.0, inventory_raw=a.inventory_number, created_by_id=current.id)
    db.add(v)
    if body.move_to_hospital:
        hosp = db.scalar(select(TechGroup.id).where(TechGroup.code == "HOSP"))
        if hosp and a.current_group_id != hosp:
            db.add(GroupMovement(animal_id=a.id, event_date=body.date, from_group_id=a.current_group_id, to_group_id=hosp,
                                 reason=f"Лечение: {body.diagnosis.lower()}", responsible=current.name, resolution_status="manual",
                                 resolution_confidence=1.0, inventory_raw=a.inventory_number, created_by_id=current.id))
            a.current_group_id = hosp
    db.flush()
    restriction = None
    if body.restriction:
        r = body.restriction
        now = datetime.now(UTC).isoformat()
        source = {"vet_record_id": v.id, "medication_ref": {"id": med_ref.id, "name": med_ref.name, "withdrawal_days": med_ref.milk_withdrawal_days,
                                                           "source": med_ref.source, "verified": med_ref.verified} if med_ref else None}
        restriction = MilkRestriction(animal_id=a.id, vet_record_id=v.id, medication=body.medication or body.treatment or body.diagnosis,
                                      start_date=body.date, end_date=r.end_date, basis=r.basis, status="active", created_by_id=current.id,
                                      created_by_name=current.name,
                                      history=[{"at": now, "by": current.name, "action": "Установлено при регистрации лечения",
                                                "end_date": r.end_date.isoformat() if r.end_date else None,
                                                "open_ended": r.open_ended, "source": source}])
        db.add(restriction)
        db.flush()
    audit(db, current, "vet_record.create", "vet_record", v.id,
          {"animal_id": a.id, "diagnosis": body.diagnosis, "restriction_id": restriction.id if restriction else None,
           "restriction_not_required": body.restriction_not_required}, client_ip(request))
    if restriction:
        audit(db, current, "restriction.create", "restriction", restriction.id,
              {"animal_id": a.id, "medication": restriction.medication, "vet_record_id": v.id, "open_ended": body.restriction.open_ended},
              client_ip(request))
    db.commit()  # treatment, movement and restriction are committed together or not at all
    bg.add_task(recheck_quality, a.id)
    out = S.vet_record(v)
    out["restriction"] = S.restriction(restriction) if restriction else None
    return out


class VetPatch(BaseModel):
    diagnosis: str | None = None
    treatment: str | None = None
    medication: str | None = None
    dose: str | None = None
    duration_days: int | None = Field(None, ge=1, le=120)
    outcome: str | None = None
    notes: str | None = None


@router.patch("/api/veterinary/{record_id}", summary="Исправить ветеринарную запись (только ветврач)")
def update_vet(record_id: int, body: VetPatch, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
               current: CurrentUser = Depends(require(P.VET_WRITE))):
    v = db.get(VeterinaryRecord, record_id)
    if not v:
        raise HTTPException(404, "Запись не найдена")
    changes = {}
    for k, val in body.model_dump(exclude_unset=True).items():
        if getattr(v, k) != val:
            changes[k] = [getattr(v, k), val]
            setattr(v, k, val)
    if "diagnosis" in changes:
        v.diagnosis_category = diagnosis_category(v.diagnosis)
    if "duration_days" in changes and v.event_date and v.duration_days:
        v.end_date = v.event_date + timedelta(days=v.duration_days - 1)
    audit(db, current, "vet_record.update", "vet_record", v.id, {"changes": changes}, client_ip(request))
    db.commit()
    bg.add_task(recheck_quality, v.animal_id)
    return S.vet_record(v)


# --------------------------------------------------------------------------- vet events

@router.get("/api/veterinary-events", summary="Ветмероприятия: вакцинации, исследования, обработки")
def list_vet_events(date_from: date | None = None, date_to: date | None = None, q: str | None = None, event_type: str | None = None,
                    group_id: int | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                    db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.VET_EVENTS_READ))):
    stmt = select(VeterinaryEvent)
    if event_type:
        stmt = stmt.where(VeterinaryEvent.event_type == event_type)
    if group_id:
        stmt = stmt.where(VeterinaryEvent.group_id == group_id)
    if date_from:
        stmt = stmt.where(VeterinaryEvent.event_date >= date_from)
    if date_to:
        stmt = stmt.where(VeterinaryEvent.event_date <= date_to)
    if q:
        stmt = stmt.where(or_(VeterinaryEvent.title.ilike(f"%{q}%"), VeterinaryEvent.product.ilike(f"%{q}%"), VeterinaryEvent.inventory_raw == q))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(VeterinaryEvent.event_date.desc().nulls_last(), VeterinaryEvent.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    ids = {r.animal_id for r in rows if r.animal_id}
    animals = {a.id: S.animal_brief(a) for a in db.scalars(select(Animal).where(Animal.id.in_(ids)))} if ids else {}
    by_type = dict(db.execute(select(VeterinaryEvent.event_type, func.count()).group_by(VeterinaryEvent.event_type)).all())
    return {**_page([{**S.vet_event(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size), "by_type": by_type}


class VetEventIn(BaseModel):
    date: date
    event_type: Literal["vaccination", "test", "exam", "treatment", "other"]
    title: str = Field(min_length=2, max_length=255)
    product: str | None = None
    scope: Literal["animal", "group", "herd"] = "group"
    animal_id: int | None = None
    group_id: int | None = None
    animals_count: int | None = Field(None, ge=1)
    notes: str | None = None

    @model_validator(mode="after")
    def _scope(self):
        if self.scope == "animal" and not self.animal_id:
            raise ValueError("Для индивидуального мероприятия укажите животное")
        if self.scope == "group" and not self.group_id:
            raise ValueError("Для группового мероприятия укажите группу")
        return self


@router.post("/api/veterinary-events", status_code=201, summary="Зарегистрировать ветмероприятие (ветврач)")
def create_vet_event(body: VetEventIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.VET_EVENTS_WRITE))):
    if body.date > farm_today():
        raise HTTPException(422, "Дата в будущем")
    count = body.animals_count
    if body.scope == "group" and not count:
        count = db.scalar(select(func.count(Animal.id)).where(Animal.current_group_id == body.group_id, Animal.status == "active"))
    a = _active_animal(db, body.animal_id) if body.animal_id else None
    ev = VeterinaryEvent(event_date=body.date, event_type=body.event_type, title=body.title, product=body.product, scope=body.scope,
                         animal_id=a.id if a else None, group_id=body.group_id if body.scope == "group" else None, responsible=current.name,
                         animals_count=count, notes=body.notes, resolution_status="manual", created_by_id=current.id,
                         inventory_raw=a.inventory_number if a else None)
    db.add(ev)
    db.flush()
    audit(db, current, "vet_event.create", "vet_event", ev.id, {"scope": body.scope, "title": body.title}, client_ip(request))
    db.commit()
    return S.vet_event(ev)


# --------------------------------------------------------------------------- movements

@router.get("/api/movements", summary="Перемещения между группами")
def list_movements(date_from: date | None = None, date_to: date | None = None, q: str | None = None, group_id: int | None = None,
                   to_group_id: int | None = None, resolution: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                   db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.MOVEMENTS_READ))):
    stmt = select(GroupMovement)
    if to_group_id:
        stmt = stmt.where(GroupMovement.to_group_id == to_group_id)
    rows, animals, total = _filtered(stmt, GroupMovement, db, date_from, date_to, q, group_id, resolution, page, page_size)
    return _page([{**S.movement(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size)


class MovementIn(BaseModel):
    animal_id: int
    date: date
    to_group_id: int
    reason: str | None = Field(None, max_length=500)


@router.post("/api/movements", status_code=201, summary="Перевести животное в другую группу")
def create_movement(body: MovementIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                    current: CurrentUser = Depends(require(P.MOVEMENTS_WRITE))):
    a = _active_animal(db, body.animal_id)
    _check_date(a, body.date)
    if not db.get(TechGroup, body.to_group_id):
        raise HTTPException(422, "Группа не найдена")
    if body.to_group_id == a.current_group_id:
        raise HTTPException(422, "Животное уже находится в этой группе")
    last = db.scalar(select(func.max(GroupMovement.event_date)).where(GroupMovement.animal_id == a.id))
    m = GroupMovement(animal_id=a.id, event_date=body.date, from_group_id=a.current_group_id, to_group_id=body.to_group_id, reason=body.reason,
                      responsible=current.name, resolution_status="manual", resolution_confidence=1.0, inventory_raw=a.inventory_number,
                      created_by_id=current.id)
    db.add(m)
    if not last or body.date >= last:
        a.current_group_id = body.to_group_id
    db.flush()
    audit(db, current, "movement.create", "movement", m.id, {"animal_id": a.id, "to_group_id": body.to_group_id}, client_ip(request))
    db.commit()
    bg.add_task(recheck_quality, a.id)
    return S.movement(m)


# --------------------------------------------------------------------------- departures

@router.get("/api/departures", summary="Выбытие")
def list_departures(date_from: date | None = None, date_to: date | None = None, q: str | None = None, type: str | None = None,
                    resolution: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
                    db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.DEPARTURES_READ))):
    stmt = select(Departure)
    if type:
        stmt = stmt.where(Departure.departure_type == type)
    rows, animals, total = _filtered(stmt, Departure, db, date_from, date_to, q, None, resolution, page, page_size)
    by_type = dict(db.execute(select(Departure.departure_type, func.count()).group_by(Departure.departure_type)).all())
    return {**_page([{**S.departure(r), "animal": animals.get(r.animal_id)} for r in rows], total, page, page_size), "by_type": by_type}


class DepartureIn(BaseModel):
    animal_id: int
    date: date
    type: Literal["sold", "culled", "dead"]
    reason: str = Field(min_length=2, max_length=500)
    destination: str | None = Field(None, max_length=255)
    weight_kg: float | None = Field(None, gt=10, lt=1500)


@router.post("/api/departures", status_code=201, summary="Зарегистрировать выбытие (статус синхронизируется)")
def create_departure(body: DepartureIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
                     current: CurrentUser = Depends(require(P.DEPARTURES_WRITE))):
    a = _active_animal(db, body.animal_id)
    _check_date(a, body.date, "Дата выбытия")
    last_event = max([x for x in [db.scalar(select(func.max(m.event_date)).where(m.animal_id == a.id))
                                  for m in (Insemination, Calving, MilkMeasurement, VeterinaryRecord, GroupMovement)] if x], default=None)
    if last_event and body.date < last_event:
        raise HTTPException(422, f"Дата выбытия раньше последнего события животного ({last_event:%d.%m.%Y})")
    dep = Departure(animal_id=a.id, event_date=body.date, departure_type=body.type, departure_type_raw=S.DEPARTURE_LABELS[body.type],
                    reason=body.reason, destination=body.destination, weight_kg=body.weight_kg, resolution_status="manual",
                    resolution_confidence=1.0, inventory_raw=a.inventory_number, inzh_raw=a.inzh, created_by_id=current.id)
    db.add(dep)
    old_status = a.status
    a.status = body.type
    a.status_raw = S.STATUS_LABELS[body.type]
    a.departure_date = body.date
    for ident in a.identifiers:
        if ident.id_type == "inventory" and ident.is_current and ident.valid_to is None:
            ident.valid_to = body.date
    db.flush()
    audit(db, current, "departure.create", "departure", dep.id, {"animal_id": a.id, "status": [old_status, body.type]}, client_ip(request))
    db.commit()
    bg.add_task(recheck_quality, a.id)
    return S.departure(dep)


# --------------------------------------------------------------------------- milk safety

@router.get("/api/milk-safety", summary="Ограничения на молоко, связанные с лечением")
def list_restrictions(status: Literal["active", "all", "closed"] = "active", q: str | None = None,
                      db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.RESTRICTIONS_READ))):
    today = farm_today()
    stmt = select(MilkRestriction).join(Animal, Animal.id == MilkRestriction.animal_id)
    if status == "active":
        stmt = stmt.where(MilkRestriction.status == "active")
    elif status == "closed":
        stmt = stmt.where(MilkRestriction.status != "active")
    if q:
        stmt = stmt.where(or_(Animal.inventory_number == q, Animal.name.ilike(f"%{q}%"), Animal.inzh.ilike(f"%{q}%")))
    rows = db.scalars(stmt.order_by(MilkRestriction.status, MilkRestriction.end_date.asc().nulls_last())).all()
    animals = {a.id: S.animal_brief(a) for a in db.scalars(select(Animal).where(Animal.id.in_({r.animal_id for r in rows})))} if rows else {}
    items = [{**S.restriction(r), "animal": animals.get(r.animal_id)} for r in rows]
    # Counts shown in the header bell, the milk-safety page and «Ограничения на молоко сегодня» (docs/metrics.md):
    # active = status 'active' and not past its confirmed end date (no end date = open-ended, counts as active);
    # expired_open = status still 'active' but end_date < farm today — milk stays restricted until a vet lifts it;
    # ending_soon = active with ≤ 2 days left. Dates use FARM_TIMEZONE.
    active = [i for i in items if i["effective_status"] == "active"]
    return {"items": items, "today": today.isoformat(), "counts": {"active": len(active), "expired_open": sum(1 for i in items if i["effective_status"] == "expired"),
                                                                   "ending_soon": sum(1 for i in active if i["days_left"] is not None and i["days_left"] <= 2)}}


class RestrictionIn(BaseModel):
    animal_id: int
    vet_record_id: int | None = None
    medication: str = Field(min_length=2, max_length=255)
    start_date: date
    end_date: date | None = Field(None, description="Только если срок подтверждён инструкцией к препарату")
    basis: str = Field(min_length=5, max_length=1000, description="Основание: инструкция/наставление, номер, указанный срок выведения")

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("Дата окончания раньше даты начала")
        return self


@router.post("/api/milk-safety", status_code=201, summary="Установить подтверждённое ограничение на молоко (ветврач)")
def create_restriction(body: RestrictionIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.RESTRICTIONS_WRITE))):
    a = _active_animal(db, body.animal_id)
    if body.vet_record_id:
        v = db.get(VeterinaryRecord, body.vet_record_id)
        if not v or v.animal_id != a.id:
            raise HTTPException(422, "Ветеринарная запись не относится к этому животному")
    now = datetime.now(UTC).isoformat()
    r = MilkRestriction(animal_id=a.id, vet_record_id=body.vet_record_id, medication=body.medication, start_date=body.start_date,
                        end_date=body.end_date, basis=body.basis, status="active", created_by_id=current.id, created_by_name=current.name,
                        history=[{"at": now, "by": current.name, "action": "Установлено", "end_date": body.end_date.isoformat() if body.end_date else None}])
    db.add(r)
    db.flush()
    audit(db, current, "restriction.create", "restriction", r.id, {"animal_id": a.id, "medication": body.medication}, client_ip(request))
    db.commit()
    return S.restriction(r)


class RestrictionAction(BaseModel):
    action: Literal["lift", "cancel", "extend"]
    note: str = Field(min_length=2, max_length=1000)
    end_date: date | None = None


@router.post("/api/milk-safety/{restriction_id}/action", summary="Снять, отменить или продлить ограничение (ветврач)")
def restriction_action(restriction_id: int, body: RestrictionAction, request: Request, db: Session = Depends(get_db),
                       current: CurrentUser = Depends(require(P.RESTRICTIONS_WRITE))):
    r = db.get(MilkRestriction, restriction_id)
    if not r:
        raise HTTPException(404, "Ограничение не найдено")
    if r.status != "active":
        raise HTTPException(422, "Ограничение уже закрыто")
    now = datetime.now(UTC)
    hist = list(r.history or [])
    if body.action == "extend":
        if not body.end_date or body.end_date < r.start_date:
            raise HTTPException(422, "Укажите корректную новую дату окончания")
        r.end_date = body.end_date
        hist.append({"at": now.isoformat(), "by": current.name, "action": "Срок изменён", "end_date": body.end_date.isoformat(), "note": body.note})
    else:
        r.status = "lifted" if body.action == "lift" else "cancelled"
        r.closed_by_name, r.closed_at, r.close_note = current.name, now, body.note
        hist.append({"at": now.isoformat(), "by": current.name, "action": "Снято" if body.action == "lift" else "Отменено", "note": body.note})
    r.history = hist
    audit(db, current, f"restriction.{body.action}", "restriction", r.id, {"note": body.note}, client_ip(request))
    db.commit()
    return S.restriction(r)


@router.get("/api/milk-safety/today", summary="Кого сегодня нельзя доить в общий танк (мобильный список)")
def restrictions_today(q: str | None = None, group_id: int | None = None, db: Session = Depends(get_db),
                       _: CurrentUser = Depends(require(P.RESTRICTIONS_READ))):
    """Every restriction that is not formally closed by a veterinarian.

    An expired period is still listed (as «срок истёк — ожидает снятия»): milk goes back to the tank only after a
    veterinarian lifts the restriction, never automatically.
    """
    today = farm_today()
    stmt = select(MilkRestriction, Animal).join(Animal, Animal.id == MilkRestriction.animal_id).where(
        MilkRestriction.status == "active", MilkRestriction.start_date <= today, Animal.status == "active")
    if group_id:
        stmt = stmt.where(Animal.current_group_id == group_id)
    if q:
        stmt = stmt.where(or_(Animal.inventory_number == q.strip(), Animal.name.ilike(f"%{q.strip()}%"), Animal.inzh.ilike(f"%{q.strip()}%")))
    rows = db.execute(stmt.order_by(Animal.current_group_id, Animal.inventory_number)).all()
    items = [{**S.restriction(r), "animal": S.animal_brief(a)} for r, a in rows]
    groups: dict[str, int] = {}
    for i in items:
        g = (i["animal"] or {}).get("group") or "Без группы"
        groups[g] = groups.get(g, 0) + 1
    return {"today": today.isoformat(), "items": items, "total": len(items), "by_group": groups,
            "animals": len({i["animal_id"] for i in items}),
            "expired_awaiting_lift": sum(1 for i in items if i["effective_status"] == "expired")}


@router.get("/api/animals/{animal_id}/restrictions", summary="История ограничений на молоко животного")
def animal_restrictions(animal_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.RESTRICTIONS_READ))):
    rows = db.scalars(select(MilkRestriction).where(MilkRestriction.animal_id == animal_id).order_by(MilkRestriction.start_date.desc())).all()
    return {"items": [S.restriction(r) for r in rows]}


# --------------------------------------------------------------------------- medication reference

class MedicationIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    active_substance: str | None = Field(None, max_length=255)
    milk_withdrawal_days: int | None = Field(None, ge=0, le=365)
    source: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _source(self):
        if self.milk_withdrawal_days is not None and not (self.source and len(self.source.strip()) >= 5):
            raise ValueError("Срок выведения указывается только вместе с источником (инструкция, номер регистрации)")
        return self


def _med(m) -> dict:
    return {"id": m.id, "name": m.name, "active_substance": m.active_substance, "milk_withdrawal_days": m.milk_withdrawal_days,
            "source": m.source, "verified": m.verified, "verified_by": m.verified_by,
            "updated_at": m.updated_at.isoformat() if m.updated_at else None}


@router.get("/api/medications", summary="Справочник препаратов хозяйства (сроки выведения — только из подтверждённого источника)")
def list_medications(q: str | None = None, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.RESTRICTIONS_READ))):
    from app.models import Medication

    stmt = select(Medication)
    if q:
        stmt = stmt.where(Medication.name.ilike(f"%{q.strip()}%"))
    return {"items": [_med(m) for m in db.scalars(stmt.order_by(Medication.name).limit(200))]}


@router.post("/api/medications", status_code=201, summary="Добавить/обновить препарат (ветврач)")
def upsert_medication(body: MedicationIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.RESTRICTIONS_WRITE))):
    from app.models import Medication

    m = db.scalar(select(Medication).where(func.lower(Medication.name) == body.name.strip().lower()))
    before = _med(m) if m else None
    if not m:
        m = Medication(name=body.name.strip())
        db.add(m)
    m.active_substance, m.milk_withdrawal_days, m.source = body.active_substance, body.milk_withdrawal_days, body.source
    m.verified = body.milk_withdrawal_days is not None
    m.verified_by = current.name if m.verified else None
    db.flush()
    audit(db, current, "medication.upsert", "medication", m.id, {"before": before, "after": body.model_dump()}, client_ip(request))
    db.commit()
    return _med(m)

