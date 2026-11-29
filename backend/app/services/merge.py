"""Manual merge of duplicate animal records.

Never automatic: a person compares both records, sees conflicts, chooses the canonical record and
field values, and confirms. All events, identifiers, restrictions, predictions and offspring links
of the duplicate are re-pointed to the canonical animal inside one transaction; the duplicate row is
kept with ``status = merged`` and ``merged_into_id`` (nothing is deleted). The exact list of moved
rows and both "before" snapshots are stored so the merge can be undone (compensating action).
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    Animal,
    AnimalIdentifier,
    AnimalMerge,
    Anomaly,
    Calf,
    Calving,
    Departure,
    GroupMovement,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    MLPrediction,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)
from app.services import serializers as S

MOVABLE = {  # table key → (model, column)
    "inseminations": (Insemination, Insemination.animal_id),
    "ultrasound_results": (UltrasoundResult, UltrasoundResult.animal_id),
    "calvings": (Calving, Calving.animal_id),
    "milk_measurements": (MilkMeasurement, MilkMeasurement.animal_id),
    "veterinary_records": (VeterinaryRecord, VeterinaryRecord.animal_id),
    "veterinary_events": (VeterinaryEvent, VeterinaryEvent.animal_id),
    "milk_restrictions": (MilkRestriction, MilkRestriction.animal_id),
    "group_movements": (GroupMovement, GroupMovement.animal_id),
    "animal_departures": (Departure, Departure.animal_id),
    "animal_identifiers": (AnimalIdentifier, AnimalIdentifier.animal_id),
    "anomaly_records": (Anomaly, Anomaly.animal_id),
    "ml_predictions": (MLPrediction, MLPrediction.animal_id),
    "offspring": (Animal, Animal.mother_id),
    "calves": (Calf, Calf.calf_animal_id),
}
LABELS = {"inseminations": "Осеменения", "ultrasound_results": "УЗИ", "calvings": "Отёлы", "milk_measurements": "Контрольные дойки",
          "veterinary_records": "Ветзаписи", "veterinary_events": "Ветмероприятия", "milk_restrictions": "Ограничения на молоко",
          "group_movements": "Перемещения", "animal_departures": "Выбытия", "animal_identifiers": "Идентификаторы",
          "anomaly_records": "Замечания качества", "ml_predictions": "ML-результаты", "offspring": "Потомки", "calves": "Записи о приплоде"}
FIELDS = ["inzh", "inzh_raw", "inzh_status", "inventory_number", "name", "sex", "breed_id", "breed_raw", "birth_date", "mother_id", "father_bull_id",
          "origin_type", "origin_country", "foreign_id", "arrival_date", "current_group_id", "status", "status_raw", "departure_date", "notes"]
CHOOSABLE = ["inzh", "inventory_number", "name", "sex", "breed_id", "birth_date", "mother_id", "father_bull_id", "origin_type", "arrival_date",
             "current_group_id", "status", "departure_date", "notes"]
COUPLED = {"inzh": ["inzh_raw", "inzh_status"], "breed_id": ["breed_raw"], "status": ["status_raw"]}


class MergeError(Exception):
    pass


def _snap(a: Animal) -> dict:
    return {f: (v.isoformat() if isinstance(v, date) else v) for f in FIELDS + ["merged_into_id", "needs_review"] for v in [getattr(a, f)]}


def _restore(a: Animal, snap: dict) -> None:
    for f, v in snap.items():
        if f.startswith("_"):
            continue
        if f in ("birth_date", "arrival_date", "departure_date") and isinstance(v, str):
            v = date.fromisoformat(v)
        setattr(a, f, v)


def _counts(db: Session, animal_id: int) -> dict[str, int]:
    return {k: db.scalar(select(func.count()).select_from(model).where(col == animal_id)) or 0 for k, (model, col) in MOVABLE.items()}


def _val(v):
    return v.isoformat() if isinstance(v, date) else v


def preview(db: Session, source: Animal, target: Animal) -> dict[str, Any]:
    if source.id == target.id:
        raise MergeError("Нельзя объединить запись саму с собой")
    for x in (source, target):
        if x.status == "merged":
            raise MergeError(f"Запись #{x.id} уже объединена с другой")
    if source.mother_id == target.id or target.mother_id == source.id:
        raise MergeError("Одна запись указана матерью другой — это разные животные")
    diffs = []
    for f in CHOOSABLE:
        sv, tv = getattr(source, f), getattr(target, f)
        if sv != tv:
            diffs.append({"field": f, "source": _val(sv), "target": _val(tv), "default": "target" if tv is not None else "source"})
    conflicts = []

    def conflict(code, sev, text):
        conflicts.append({"code": code, "severity": sev, "message": text})

    if source.sex and target.sex and source.sex != target.sex:
        conflict("SEX", "critical", "Разный пол записей")
    if source.inzh and target.inzh and source.inzh != target.inzh:
        conflict("INZH", "high", f"Разные ИНЖ: {source.inzh} и {target.inzh}. Сохранится выбранный, второй останется в истории.")
    if source.birth_date and target.birth_date and source.birth_date != target.birth_date:
        days = abs((source.birth_date - target.birth_date).days)
        conflict("BIRTH", "high" if days > 31 else "medium", f"Даты рождения различаются на {days} дн.")
    dep = [db.scalar(select(func.count(Departure.id)).where(Departure.animal_id == x.id)) for x in (source, target)]
    if all(dep):
        conflict("DEPARTURES", "high", "У обеих записей есть выбытие — после объединения потребуется оставить одно")
    calv = sorted(d for (d,) in db.execute(select(Calving.event_date).where(Calving.animal_id.in_([source.id, target.id]),
                                                                            Calving.event_date.is_not(None))))
    short = [(a, b) for a, b in zip(calv, calv[1:]) if 0 <= (b - a).days < 300]
    if short:
        conflict("CALVING_INTERVAL", "high", f"После объединения {len(short)} межотёльных интервала(ов) < 300 дн. (напр. {short[0][0]:%d.%m.%Y} и {short[0][1]:%d.%m.%Y})")
    same_day = db.scalar(select(func.count()).select_from(
        select(MilkMeasurement.event_date).where(MilkMeasurement.animal_id.in_([source.id, target.id]))
        .group_by(MilkMeasurement.event_date).having(func.count(func.distinct(MilkMeasurement.animal_id)) > 1).subquery())) or 0
    if same_day:
        conflict("MILK_SAME_DAY", "medium", f"{same_day} дат с контрольной дойкой в обеих записях — дубли останутся и будут отмечены в контроле качества")
    birth = min([d for d in (source.birth_date, target.birth_date) if d], default=None)
    if birth:
        early = sum(db.scalar(select(func.count()).select_from(model).where(col == source.id, model.event_date < birth)) or 0
                    for key, (model, col) in MOVABLE.items() if hasattr(model, "event_date") and key in ("inseminations", "calvings", "milk_measurements"))
        if early:
            conflict("EVENT_BEFORE_BIRTH", "high", f"{early} событий дубликата раньше даты рождения")
    return {"source": {**S.animal_brief(source), "counts": _counts(db, source.id)}, "target": {**S.animal_brief(target), "counts": _counts(db, target.id)},
            "differences": diffs, "conflicts": conflicts, "labels": LABELS,
            "requires_acknowledgement": any(c["severity"] in ("critical", "high") for c in conflicts),
            "blocking": any(c["severity"] == "critical" for c in conflicts)}


def execute(db: Session, source: Animal, target: Animal, choices: dict[str, str], note: str, acknowledge: bool, user_id: int | None,
            user_name: str) -> AnimalMerge:
    pv = preview(db, source, target)
    if pv["blocking"]:
        raise MergeError("Объединение невозможно: " + "; ".join(c["message"] for c in pv["conflicts"] if c["severity"] == "critical"))
    if pv["requires_acknowledgement"] and not acknowledge:
        raise MergeError("Есть существенные расхождения — подтвердите, что проверили их")
    bad = [f for f, v in choices.items() if f not in CHOOSABLE or v not in ("source", "target")]
    if bad:
        raise MergeError(f"Недопустимый выбор полей: {', '.join(bad)}")
    t_before, s_before = _snap(target), _snap(source)
    # field values: explicit choice, otherwise target value with gaps filled from the duplicate
    applied = {}
    for f in CHOOSABLE:
        pick = choices.get(f) or ("target" if getattr(target, f) is not None else "source")
        if pick == "source":
            applied[f] = "source"
            for g in [f] + COUPLED.get(f, []):
                setattr(target, g, getattr(source, g))
    s_before["_ident_current"] = list(db.scalars(select(AnimalIdentifier.id).where(AnimalIdentifier.animal_id == source.id,
                                                                                   AnimalIdentifier.is_current.is_(True))))
    moved: dict[str, list[int]] = {}
    for key, (model, col) in MOVABLE.items():
        ids = list(db.scalars(select(model.id).where(col == source.id)))
        if ids:
            db.execute(update(model).where(model.id.in_(ids)).values({col.key: target.id}))
            moved[key] = ids
    # identifiers that came from the duplicate stay as history, not as current numbers
    if moved.get("animal_identifiers"):
        db.execute(update(AnimalIdentifier).where(AnimalIdentifier.id.in_(moved["animal_identifiers"]),
                                                  ~((AnimalIdentifier.id_type == "inventory") & (AnimalIdentifier.value == (target.inventory_number or "")))
                                                  ).values(is_current=False))
    if source.inzh and source.inzh != target.inzh:
        db.add(AnimalIdentifier(animal_id=target.id, id_type="inzh", value=source.inzh, value_raw=source.inzh_raw, is_current=False,
                                source=f"Объединение с записью #{source.id}"))
    source.status, source.status_raw, source.merged_into_id, source.needs_review = "merged", "Объединена (дубликат)", target.id, False
    rec = AnimalMerge(source_id=source.id, target_id=target.id, moved=moved, target_before=t_before, source_before=s_before, field_choices=applied,
                      conflicts=pv["conflicts"], note=note, user_id=user_id, user_name=user_name)
    db.add(rec)
    db.flush()
    from app.etl.pipeline import rebuild_lactations

    rebuild_lactations(db, [target.id, source.id])
    # identity findings about the pair are re-evaluated by the incremental check after commit
    db.execute(update(Anomaly).where(Anomaly.animal_id == target.id, Anomaly.code.in_(["POSSIBLE_DUPLICATE", "INZH_DUPLICATE"]),
                                     Anomaly.status.in_(["open", "reviewed"]))
               .values(status="resolved", resolved_by_name=user_name, resolved_at=datetime.now(UTC),
                       resolution_note=f"Записи объединены вручную (#{source.id} → #{target.id}): {note}"))
    return rec


def undo(db: Session, rec: AnimalMerge, user_name: str) -> AnimalMerge:
    if rec.status != "done":
        raise MergeError("Объединение уже отменено")
    later = db.scalar(select(func.count(AnimalMerge.id)).where(AnimalMerge.id > rec.id, AnimalMerge.status == "done",
                                                               or_(AnimalMerge.target_id.in_([rec.target_id, rec.source_id]),
                                                                   AnimalMerge.source_id.in_([rec.target_id, rec.source_id]))))
    if later:
        raise MergeError("После этого объединения выполнены другие с участием этих записей — сначала отмените их")
    for key, ids in (rec.moved or {}).items():
        model, col = MOVABLE[key]
        db.execute(update(model).where(model.id.in_(ids)).values({col.key: rec.source_id}))
    if rec.source_before:
        src = db.get(Animal, rec.source_id)
        tgt = db.get(Animal, rec.target_id)
        _restore(src, rec.source_before)
        _restore(tgt, rec.target_before)
        cur = rec.source_before.get("_ident_current") or []
        if cur:
            db.execute(update(AnimalIdentifier).where(AnimalIdentifier.id.in_(cur)).values(is_current=True))
    db.execute(update(AnimalIdentifier).where(AnimalIdentifier.animal_id == rec.target_id,
                                              AnimalIdentifier.source == f"Объединение с записью #{rec.source_id}").values(animal_id=rec.source_id))
    rec.status, rec.undone_at, rec.undone_by = "undone", datetime.now(UTC), user_name
    db.flush()
    from app.etl.pipeline import rebuild_lactations

    rebuild_lactations(db, [rec.target_id, rec.source_id])
    return rec


def merge_dict(m: AnimalMerge) -> dict:
    return {"id": m.id, "source_id": m.source_id, "target_id": m.target_id, "status": m.status, "moved": {k: len(v) for k, v in (m.moved or {}).items()},
            "field_choices": m.field_choices, "conflicts": m.conflicts, "note": m.note, "user": m.user_name,
            "created_at": m.created_at.isoformat() if m.created_at else None, "undone_at": m.undone_at.isoformat() if m.undone_at else None,
            "undone_by": m.undone_by}


def candidates(db: Session, limit: int = 50) -> list[dict]:
    """Open identity findings that point at duplicate records (the only source of merge suggestions)."""
    rows = db.scalars(select(Anomaly).where(Anomaly.code.in_(["POSSIBLE_DUPLICATE", "INZH_DUPLICATE"]), Anomaly.status.in_(["open", "reviewed"]))
                      .order_by(Anomaly.severity, Anomaly.id).limit(limit)).all()
    out = []
    for a in rows:
        ids = [i for i in (a.details or {}).get("animal_ids", []) if i]
        animals = [x for x in db.scalars(select(Animal).where(Animal.id.in_(ids), Animal.status != "merged"))]
        if len(animals) >= 2:
            out.append({"anomaly_id": a.id, "code": a.code, "title": a.title, "description": a.description, "severity": a.severity,
                        "animals": [S.animal_brief(x) for x in animals]})
    return out
