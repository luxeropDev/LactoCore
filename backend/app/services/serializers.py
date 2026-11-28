"""Plain-dict serialisers shared by routes, reports, PDF and the AI layer."""
from __future__ import annotations

from datetime import date
from typing import Any

from app.core.clock import farm_today
from app.etl.normalize import (
    CALVING_COURSE_LABELS,
    DIAGNOSIS_CATEGORY_LABELS,
    ORIGIN_LABELS,
    STATUS_LABELS,
    US_LABELS,
    VET_EVENT_LABELS,
)
from app.models import (
    Animal,
    Calving,
    Departure,
    GroupMovement,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    VeterinaryEvent,
    VeterinaryRecord,
)

SEX_LABELS = {"F": "Самка", "M": "Самец"}
DEPARTURE_LABELS = {"sold": "Продажа", "culled": "Выбраковка", "dead": "Падёж", "other": "Другое"}
RESOLUTION_LABELS = {"resolved": "Сопоставлено", "resolved_low": "Низкая уверенность", "ambiguous": "Неоднозначно",
                     "unresolved": "Не сопоставлено", "manual": "Вручную"}


def age_text(birth: date | None, on: date | None = None) -> str | None:
    if not birth:
        return None
    on = on or farm_today()
    months = (on.year - birth.year) * 12 + on.month - birth.month - (1 if on.day < birth.day else 0)
    if months < 0:
        return None
    if months < 1:
        return f"{max((on - birth).days, 0)} дн."
    y, m = divmod(months, 12)
    if y == 0:
        return f"{m} мес."
    return f"{y} г. {m} мес." if m else f"{y} г."


def age_months(birth: date | None, on: date | None = None) -> int | None:
    if not birth:
        return None
    on = on or farm_today()
    return (on.year - birth.year) * 12 + on.month - birth.month - (1 if on.day < birth.day else 0)


def d(x: date | None) -> str | None:
    return x.isoformat() if x else None


def animal_brief(a: Animal | None) -> dict | None:
    if a is None:
        return None
    return {
        "id": a.id, "name": a.name, "inzh": a.inzh, "inzh_raw": a.inzh_raw, "inzh_status": a.inzh_status,
        "inventory_number": a.inventory_number, "sex": a.sex, "breed": a.breed.name if a.breed else a.breed_raw,
        "birth_date": d(a.birth_date), "age": age_text(a.birth_date, a.departure_date if a.status != "active" else None),
        "group": a.group.name if a.group else a.group_raw, "group_id": a.current_group_id,
        "status": a.status, "status_label": STATUS_LABELS.get(a.status, a.status),
    }


def animal_full(a: Animal) -> dict:
    out = animal_brief(a) or {}
    out.update({
        "public_token": a.public_token,
        "sex_label": SEX_LABELS.get(a.sex or "", "—"),
        "breed_raw": a.breed_raw,
        "mother_id": a.mother_id, "mother_ref_raw": a.mother_ref_raw,
        "father": {"id": a.father.id, "name": a.father.display_name} if a.father else None, "father_ref_raw": a.father_ref_raw,
        "origin_type": a.origin_type, "origin_label": ORIGIN_LABELS.get(a.origin_type or "", a.origin_raw),
        "origin_country": a.origin_country, "foreign_id": a.foreign_id, "arrival_date": d(a.arrival_date),
        "group_raw": a.group_raw, "status_raw": a.status_raw, "departure_date": d(a.departure_date), "notes": a.notes,
        "needs_review": a.needs_review,
        "source": {"sheet": a.source_sheet, "row": a.source_row, "job_id": a.source_job_id, "raw": a.raw},
        "identifiers": [
            {"type": i.id_type, "value": i.value, "raw": i.value_raw, "valid_from": d(i.valid_from), "valid_to": d(i.valid_to), "is_current": i.is_current}
            for i in sorted(a.identifiers, key=lambda x: (x.id_type, x.valid_from or date.min))
        ],
    })
    return out


def _src(o: Any) -> dict:
    return {"sheet": o.source_sheet, "row": o.source_row}


def _res(o: Any) -> dict:
    return {"status": o.resolution_status, "label": RESOLUTION_LABELS.get(o.resolution_status), "confidence": o.resolution_confidence,
            "note": o.resolution_note, "inventory_raw": o.inventory_raw}


def insemination(o: Insemination) -> dict:
    us = sorted(o.ultrasounds, key=lambda u: u.exam_date or date.min)
    last = us[-1] if us else None
    return {
        "id": o.id, "animal_id": o.animal_id, "date": d(o.event_date), "bull": o.bull.display_name if o.bull else o.bull_raw,
        "bull_id": o.bull_id, "bull_raw": o.bull_raw, "semen_type": o.semen_type, "technician": o.technician,
        "heat_detection": o.heat_detection, "attempt_number": o.attempt_number, "notes": o.notes,
        "ultrasound_date": d(last.exam_date) if last else None, "ultrasound_result": last.result if last else None,
        "ultrasound_label": US_LABELS.get(last.result) if last and last.result else (last.result_raw if last else None),
        "source": _src(o), "resolution": _res(o),
    }


def calving(o: Calving) -> dict:
    return {
        "id": o.id, "animal_id": o.animal_id, "date": d(o.event_date), "lactation_number": o.lactation_number,
        "course": o.course, "course_label": CALVING_COURSE_LABELS.get(o.course or "", o.course_raw), "course_raw": o.course_raw,
        "complications": o.complications, "has_complications": o.has_complications, "calf_count": o.calf_count, "notes": o.notes,
        "calves": [{"id": c.id, "sex": c.sex, "sex_raw": c.sex_raw, "weight_kg": c.weight_kg, "inventory_number": c.inventory_number,
                    "is_alive": c.is_alive, "calf_animal_id": c.calf_animal_id} for c in o.calves],
        "source": _src(o), "resolution": _res(o),
    }


def milk(o: MilkMeasurement) -> dict:
    return {
        "id": o.id, "animal_id": o.animal_id, "date": d(o.event_date), "milk_kg": o.milk_kg, "fat_pct": o.fat_pct,
        "protein_pct": o.protein_pct, "scc_thousand": o.scc_thousand, "lactation_number": o.lactation_number,
        "lactation_number_raw": o.lactation_number_raw, "days_in_milk": o.days_in_milk, "is_valid": o.is_valid,
        "source": _src(o), "resolution": _res(o),
    }


def vet_record(o: VeterinaryRecord, full: bool = True) -> dict:
    base = {"id": o.id, "animal_id": o.animal_id, "date": d(o.event_date), "diagnosis": o.diagnosis,
            "category": o.diagnosis_category, "category_label": DIAGNOSIS_CATEGORY_LABELS.get(o.diagnosis_category or ""),
            "source": _src(o), "resolution": _res(o)}
    if full:
        base.update({"treatment": o.treatment, "medication": o.medication, "dose": o.dose, "duration_days": o.duration_days,
                     "end_date": d(o.end_date), "veterinarian": o.veterinarian, "outcome": o.outcome, "notes": o.notes})
    return base


def vet_event(o: VeterinaryEvent) -> dict:
    return {"id": o.id, "date": d(o.event_date), "type": o.event_type, "type_label": VET_EVENT_LABELS.get(o.event_type, o.event_type),
            "title": o.title, "product": o.product, "scope": o.scope, "animal_id": o.animal_id, "group_id": o.group_id,
            "group": o.group.name if o.group else None, "responsible": o.responsible, "animals_count": o.animals_count,
            "notes": o.notes, "source": _src(o), "resolution": _res(o)}


def movement(o: GroupMovement) -> dict:
    return {"id": o.id, "animal_id": o.animal_id, "date": d(o.event_date),
            "from_group": o.from_group.name if o.from_group else o.from_group_raw, "to_group": o.to_group.name if o.to_group else o.to_group_raw,
            "from_group_id": o.from_group_id, "to_group_id": o.to_group_id, "responsible": o.responsible, "reason": o.reason,
            "source": _src(o), "resolution": _res(o)}


def departure(o: Departure) -> dict:
    return {"id": o.id, "animal_id": o.animal_id, "date": d(o.event_date), "type": o.departure_type,
            "type_label": DEPARTURE_LABELS.get(o.departure_type or "", o.departure_type_raw), "type_raw": o.departure_type_raw,
            "reason": o.reason, "destination": o.destination, "weight_kg": o.weight_kg, "source": _src(o), "resolution": _res(o)}


def restriction(o: MilkRestriction) -> dict:
    today = farm_today()
    effective = o.status
    if o.status == "active" and o.end_date and o.end_date < today:
        effective = "expired"
    days_left = (o.end_date - today).days if o.end_date and o.status == "active" else None
    return {"id": o.id, "animal_id": o.animal_id, "vet_record_id": o.vet_record_id, "medication": o.medication,
            "start_date": d(o.start_date), "end_date": d(o.end_date), "basis": o.basis, "status": o.status, "effective_status": effective,
            "days_left": days_left,
            # No verified end date: milk stays excluded until a veterinarian sets the end or lifts it. Never inferred.
            "end_unverified": o.status == "active" and o.end_date is None,
            "created_by": o.created_by_name, "created_at": o.created_at.isoformat() if o.created_at else None,
            "closed_by": o.closed_by_name, "closed_at": o.closed_at.isoformat() if o.closed_at else None, "close_note": o.close_note,
            "history": o.history or []}


def restriction_covers(o: MilkRestriction, on: date) -> bool:
    """Was milk from this animal under this restriction on the given farm date?"""
    if o.status == "cancelled" or o.start_date is None or on < o.start_date:
        return False
    if o.end_date and on > o.end_date:
        return False
    if o.status == "lifted" and o.closed_at and on > o.closed_at.date():
        return False
    return True
