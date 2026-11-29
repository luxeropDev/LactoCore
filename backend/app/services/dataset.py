"""Dataset provenance: keeps synthetic demo data isolated from real farm data.

Demo data is everything created by an import job marked ``is_demo`` (and records attached to
demo animals). Real and demo data are never mixed: a real workbook can only be imported into
a database that has no demo data left, either by purging it first or by asking the import to
replace it. Import job rows are kept as history (status ``purged``); only the data is removed.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import (
    Animal,
    Anomaly,
    Bull,
    Calving,
    Departure,
    GroupMovement,
    ImportIssue,
    ImportJob,
    ImportSourceRecord,
    Insemination,
    MilkMeasurement,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)

EVENT_MODELS = (UltrasoundResult, Insemination, Calving, MilkMeasurement, VeterinaryRecord, VeterinaryEvent, GroupMovement, Departure)


def demo_job_ids(db: Session) -> list[int]:
    return list(db.scalars(select(ImportJob.id).where(ImportJob.is_demo.is_(True), ImportJob.status != "purged")))


def dataset_state(db: Session) -> dict[str, Any]:
    demo_ids = demo_job_ids(db)
    demo_animals = db.scalar(select(func.count(Animal.id)).where(Animal.source_job_id.in_(demo_ids))) if demo_ids else 0
    total = db.scalar(select(func.count(Animal.id))) or 0
    real_jobs = db.scalar(select(func.count(ImportJob.id)).where(ImportJob.is_demo.is_(False), ImportJob.status == "completed")) or 0
    return {"demo_animals": demo_animals, "other_animals": total - demo_animals, "has_demo": demo_animals > 0,
            "has_real": (total - demo_animals) > 0 or real_jobs > 0, "real_imports": real_jobs}


def purge_demo(db: Session) -> dict[str, int]:
    """Delete all data that came from demo imports. Runs inside the caller's transaction."""
    ids = demo_job_ids(db)
    if not ids:
        return {"animals": 0, "events": 0, "jobs": 0}
    demo_animals = select(Animal.id).where(Animal.source_job_id.in_(ids))
    # Calves registered by hand from a demo mother belong to the demo herd too.
    child_ids = list(db.scalars(select(Animal.id).where(Animal.source_job_id.is_(None), Animal.mother_id.in_(demo_animals))))
    animal_ids = list(db.scalars(demo_animals)) + child_ids
    events = 0
    for model in EVENT_MODELS:
        # unlinked demo events and anything (incl. manual entries) attached to demo animals
        cond = model.source_job_id.in_(ids)
        if hasattr(model, "animal_id") and animal_ids:
            cond = cond | model.animal_id.in_(animal_ids)
        events += db.execute(delete(model).where(cond)).rowcount or 0
    if animal_ids:
        db.execute(delete(Anomaly).where(Anomaly.animal_id.in_(animal_ids)))
        # break pedigree links from any remaining animal to the demo herd before deleting it
        db.execute(update(Animal).where(Animal.mother_id.in_(animal_ids), Animal.id.not_in(animal_ids)).values(mother_id=None))
        n_animals = db.execute(delete(Animal).where(Animal.id.in_(animal_ids))).rowcount or 0
    else:
        n_animals = 0
    db.execute(update(Animal).where(Animal.father_bull_id.in_(select(Bull.id).where(Bull.source_job_id.in_(ids)))).values(father_bull_id=None))
    db.execute(delete(Bull).where(Bull.source_job_id.in_(ids)))
    # ledger rows are removed so the demo workbook could be imported again later; the job row stays as history
    db.execute(delete(ImportSourceRecord).where(ImportSourceRecord.job_id.in_(ids)))
    db.execute(delete(ImportIssue).where(ImportIssue.job_id.in_(ids)))
    now = datetime.now(UTC)
    for job in db.scalars(select(ImportJob).where(ImportJob.id.in_(ids))):
        job.status, job.stage, job.finished_at = "purged", f"Демо-данные удалены {now:%d.%m.%Y %H:%M} UTC", job.finished_at or now
    # demo milk restrictions and lactations go away with their animals (FK ON DELETE CASCADE)
    # Models trained on synthetic demo data must never keep serving real farm data.
    from app.models import MLModel

    retired = db.execute(update(MLModel).where(MLModel.data_origin.in_(["synthetic_demo", "mixed"]), MLModel.status.in_(["deployed", "ready"]))
                         .values(status="archived")).rowcount or 0
    db.flush()
    return {"animals": n_animals, "events": events, "jobs": len(ids), "ml_models_retired": retired}
