"""Extraction of ML datasets from the farm database + dataset diagnostics.

Only validated (``is_valid``) control milkings that are linked to an animal are used; merged
duplicate records are excluded. ``data_origin`` tells whether the rows come from the synthetic
demo workbook, from real imports/manual entry, or both — it is stored with every model.
"""
from __future__ import annotations

from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Animal, ImportJob, MilkMeasurement, VeterinaryRecord


def _frame(rows, cols) -> pd.DataFrame:
    return pd.DataFrame([tuple(r) for r in rows], columns=cols)


def load(db: Session, animal_ids: list[int] | None = None, since=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    mq = (select(MilkMeasurement.id, MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.milk_kg, MilkMeasurement.fat_pct,
                 MilkMeasurement.protein_pct, MilkMeasurement.scc_thousand, MilkMeasurement.lactation_number, MilkMeasurement.days_in_milk,
                 MilkMeasurement.source_job_id)
          .join(Animal, Animal.id == MilkMeasurement.animal_id)
          .where(MilkMeasurement.is_valid.is_(True), MilkMeasurement.event_date.is_not(None), MilkMeasurement.milk_kg.is_not(None),
                 Animal.status != "merged", Animal.sex.is_distinct_from("M")))
    aq = select(Animal.id, Animal.birth_date, Animal.breed_id).where(Animal.status != "merged")
    vq = select(VeterinaryRecord.animal_id, VeterinaryRecord.event_date, VeterinaryRecord.diagnosis_category).where(
        VeterinaryRecord.animal_id.is_not(None), VeterinaryRecord.event_date.is_not(None))
    if animal_ids is not None:
        mq = mq.where(MilkMeasurement.animal_id.in_(animal_ids))
        aq = aq.where(Animal.id.in_(animal_ids))
        vq = vq.where(VeterinaryRecord.animal_id.in_(animal_ids))
    if since is not None:
        mq = mq.where(MilkMeasurement.event_date >= since)
    milk = _frame(db.execute(mq.order_by(MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.id)).all(),
                  ["id", "animal_id", "event_date", "milk_kg", "fat_pct", "protein_pct", "scc_thousand", "lactation_number", "days_in_milk",
                   "source_job_id"])
    animals = _frame(db.execute(aq).all(), ["id", "birth_date", "breed_id"])
    vet = _frame(db.execute(vq).all(), ["animal_id", "event_date", "diagnosis_category"])
    return milk, animals, vet


def data_origin(db: Session, milk: pd.DataFrame) -> str:
    if milk.empty:
        return "empty"
    jobs = dict(db.execute(select(ImportJob.id, ImportJob.is_demo)).all())
    src = milk["source_job_id"].dropna()  # manual entries have no source job — they are farm (real) data
    demo = int(sum(1 for j in src if jobs.get(int(j))))
    other = int(len(milk) - demo)
    if demo and other:
        return "mixed"
    return "synthetic_demo" if demo else "real"


def diagnostics(db: Session) -> dict[str, Any]:
    """What data exists for each model — shown on the ML page before anyone trains anything."""
    valid = MilkMeasurement.is_valid.is_(True)
    n, animals, dmin, dmax = db.execute(select(func.count(MilkMeasurement.id), func.count(func.distinct(MilkMeasurement.animal_id)),
                                               func.min(MilkMeasurement.event_date), func.max(MilkMeasurement.event_date))
                                        .where(valid, MilkMeasurement.animal_id.is_not(None))).one()
    invalid = db.scalar(select(func.count(MilkMeasurement.id)).where(MilkMeasurement.is_valid.is_(False))) or 0
    unlinked = db.scalar(select(func.count(MilkMeasurement.id)).where(MilkMeasurement.animal_id.is_(None))) or 0
    comp = db.execute(select(func.count(MilkMeasurement.fat_pct), func.count(MilkMeasurement.protein_pct), func.count(MilkMeasurement.scc_thousand),
                             func.count(MilkMeasurement.days_in_milk)).where(valid, MilkMeasurement.animal_id.is_not(None))).one()
    mast = db.scalar(select(func.count(VeterinaryRecord.id)).where(VeterinaryRecord.diagnosis_category == "mastitis",
                                                                   VeterinaryRecord.animal_id.is_not(None))) or 0
    vet_total = db.scalar(select(func.count(VeterinaryRecord.id)).where(VeterinaryRecord.animal_id.is_not(None))) or 0
    jobs = db.execute(select(ImportJob.is_demo, func.count(MilkMeasurement.id)).join(ImportJob, ImportJob.id == MilkMeasurement.source_job_id)
                      .where(valid).group_by(ImportJob.is_demo)).all()
    by_origin = {("synthetic_demo" if d else "real_import"): c for d, c in jobs}
    manual = db.scalar(select(func.count(MilkMeasurement.id)).where(valid, MilkMeasurement.source_job_id.is_(None))) or 0
    if manual:
        by_origin["manual_entry"] = manual

    def share(x):
        return round(x / n, 4) if n else None

    return {
        "milk": {"valid_rows": n, "invalid_rows": invalid, "unlinked_rows": unlinked, "animals": animals,
                 "period": {"from": dmin.isoformat() if dmin else None, "to": dmax.isoformat() if dmax else None},
                 "completeness": {"fat": share(comp[0]), "protein": share(comp[1]), "scc": share(comp[2]), "days_in_milk": share(comp[3])}},
        "labels": {"mastitis_records": mast, "vet_records": vet_total,
                   "note": "Метки для модели риска — записи «мастит» в ветжурнале, связанные с животным."},
        "origin": by_origin,
        "is_synthetic": bool(by_origin.get("synthetic_demo")) and not by_origin.get("real_import"),
        "requirements": {"yield_forecast": "≥ 300 пар последовательных контролей (15–50 дн.)",
                         "udder_risk": "≥ 1000 размеченных контролей и ≥ 45 случаев мастита в течение 30 дн. после контроля",
                         "milk_anomaly": "≥ 300 контрольных доек"},
    }
