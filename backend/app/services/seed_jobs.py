"""Background handler for the first-start workbook import (``SEED_IN_BACKGROUND=true``).

The API serves requests while the demo/real workbook is imported by the worker; progress is visible
in ``GET /api/health/ready``. When the import is done the initial ML training job is queued (if
``ML_TRAIN_ON_START``), so training never delays the start of the API or the frontend.
"""
from __future__ import annotations

from app.services.jobs import handler


@handler("seed.import")
def seed_import_job(db, job, report):
    from app import seed
    from app.services import jobs

    res = seed.run_initial_import(db, job.params or {}, report)
    seed.queue_initial_training(db)
    jobs.notify()
    return res
