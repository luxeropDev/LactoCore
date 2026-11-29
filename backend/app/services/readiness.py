"""Component readiness for ``GET /api/health/ready`` (public, no business data: only states and progress).

``/api/health`` is liveness (API process + database) and is what the container healthcheck uses, so a
long first-start import or ML training never marks the backend unhealthy. This endpoint tells *what*
is still initialising:

* ``database``   — reachable, round-trip time;
* ``migrations`` — applied revision vs. the head revision shipped with the code;
* ``worker``     — background job executors (in-process threads and/or external ``worker`` processes);
* ``data``       — whether the herd data exists and the state of the first-start import job;
* ``ml``         — deployed models and the state of the latest training job.

``status`` is ``ready`` | ``initializing`` (first import or training still running) | ``degraded``
(something needs an operator: failed import, missing worker with queued jobs, pending migrations).
"""
from __future__ import annotations

import time
from datetime import UTC, datetime
from functools import lru_cache

from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.core.config import BASE_DIR, get_settings
from app.db.session import SessionLocal


@lru_cache
def _head_revision() -> str | None:
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(BASE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
        return ScriptDirectory.from_config(cfg).get_current_head()
    except Exception:
        return None


def _job(db, kind: str) -> dict | None:
    from app.models import BackgroundJob

    j = db.scalar(select(BackgroundJob).where(BackgroundJob.kind == kind).order_by(BackgroundJob.id.desc()).limit(1))
    if not j:
        return None
    return {"id": j.id, "status": j.status, "progress": j.progress, "stage": j.stage, "error": j.error,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}


def readiness():
    from app.ml.registry import MODEL_NAMES
    from app.models import Animal, BackgroundJob, MLModel
    from app.services import jobs

    s = get_settings()
    out: dict = {"checked_at": datetime.now(UTC).isoformat()}
    try:
        with SessionLocal() as db:
            t = time.perf_counter()
            db.execute(text("select 1"))
            out["database"] = {"ok": True, "ms": round((time.perf_counter() - t) * 1000, 1)}

            current = (db.execute(text("select version_num from alembic_version")).scalar()
                       if db.execute(text("select to_regclass('alembic_version')")).scalar() else None)
            head = _head_revision()
            out["migrations"] = {"ok": head is None or current == head, "current": current, "head": head}

            external = db.execute(text("select count(*) from pg_stat_activity where application_name like 'lactocore-worker%'")).scalar() or 0
            in_process = s.job_worker_threads if jobs._started else 0
            queued = db.scalar(select(func.count(BackgroundJob.id)).where(BackgroundJob.status == "queued")) or 0
            running = db.scalar(select(func.count(BackgroundJob.id)).where(BackgroundJob.status == "running")) or 0
            out["worker"] = {"ok": bool(external or in_process), "external_connections": int(external), "in_process_threads": in_process,
                             "queued_jobs": queued, "running_jobs": running}

            has_animals = bool(db.scalar(select(Animal.id).limit(1)))
            seed_job = _job(db, "seed.import")
            out["data"] = {"has_animals": has_animals, "initial_import": seed_job}

            deployed = {n: v for n, v in db.execute(select(MLModel.name, MLModel.version).where(MLModel.status == "deployed")).all()}
            train_job = _job(db, "ml.train")
            ml_state = ("training" if train_job and train_job["status"] in ("queued", "running")
                        else "ready" if deployed else "not_trained" if not db.scalar(select(MLModel.id).limit(1)) else "no_deployed_model")
            out["ml"] = {"state": ml_state, "deployed": {n: deployed.get(n) for n in MODEL_NAMES}, "last_training": train_job,
                         "train_on_start": s.ml_train_on_start}
    except Exception as e:  # database down / not migrated
        out["database"] = out.get("database") or {"ok": False}
        out["status"] = "unavailable"
        out["error"] = type(e).__name__
        return JSONResponse(out, status_code=503)

    seed_active = bool(seed_job and seed_job["status"] in ("queued", "running"))
    problems = []
    if not out["migrations"]["ok"]:
        problems.append("migrations_pending")
    if seed_job and seed_job["status"] == "failed" and not has_animals:
        problems.append("initial_import_failed")
    if not out["worker"]["ok"] and (queued or seed_active):
        problems.append("no_worker_for_queued_jobs")
    out["problems"] = problems
    out["status"] = "degraded" if problems else ("initializing" if seed_active or ml_state == "training" else "ready")
    return out
