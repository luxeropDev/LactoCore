"""PostgreSQL-backed background jobs.

Why not Celery/RQ: the deployment is a single VPS with PostgreSQL already present; a queue table
with ``SELECT … FOR UPDATE SKIP LOCKED`` gives correct cross-process claiming, durable state,
progress, errors and retries without another service. Any number of API workers (and the CLI
``python -m app.worker``) can run jobs; a job is executed by exactly one of them.

Handlers are registered by kind and receive ``(db, job, report)`` where ``report(progress, stage)``
persists progress in a separate short transaction.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import BackgroundJob

log = logging.getLogger("lactocore.jobs")
Handler = Callable[[Session, BackgroundJob, Callable[[int, str], None]], dict[str, Any] | None]
HANDLERS: dict[str, Handler] = {}
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
_wake = threading.Event()
_started = False
_start_lock = threading.Lock()  # guards thread start inside this process only; cross-process safety comes from SKIP LOCKED


def handler(kind: str):
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return deco


def job_dict(j: BackgroundJob) -> dict:
    return {"id": j.id, "kind": j.kind, "status": j.status, "params": j.params, "result": j.result, "error": j.error,
            "progress": j.progress, "stage": j.stage, "attempts": j.attempts, "worker": j.worker, "created_by": j.created_by_name,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}


def enqueue(db: Session, kind: str, params: dict | None = None, actor: Any | None = None, dedupe_key: str | None = None) -> BackgroundJob:
    """Add a job (commit is the caller's). With ``dedupe_key`` an already queued/running identical job is returned instead."""
    if kind not in HANDLERS:
        _load_handlers()
    if kind not in HANDLERS:
        raise ValueError(f"unknown job kind {kind}")
    if dedupe_key:
        existing = db.scalar(select(BackgroundJob).where(BackgroundJob.dedupe_key == dedupe_key,
                                                         BackgroundJob.status.in_(["queued", "running"])).limit(1))
        if existing:
            return existing
    user = getattr(actor, "user", actor)
    j = BackgroundJob(kind=kind, params=params or {}, status="queued", dedupe_key=dedupe_key,
                      created_by_id=getattr(user, "id", None), created_by_name=getattr(user, "full_name", None) or "system")
    db.add(j)
    db.flush()
    return j


def _claim(db: Session) -> int | None:
    row = db.execute(text(
        "UPDATE background_jobs SET status='running', started_at=now(), heartbeat_at=now(), attempts=attempts+1, worker=:w "
        "WHERE id = (SELECT id FROM background_jobs WHERE status='queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1) "
        "RETURNING id"), {"w": WORKER_ID}).first()
    db.commit()
    return row[0] if row else None


def _progress(job_id: int) -> Callable[[int, str], None]:
    def report(progress: int, stage: str) -> None:
        with SessionLocal() as s:
            s.execute(update(BackgroundJob).where(BackgroundJob.id == job_id)
                      .values(progress=max(0, min(100, int(progress))), stage=stage[:255], heartbeat_at=datetime.now(UTC)))
            s.commit()

    return report


def run_one() -> int | None:
    """Claim and execute one queued job. Returns its id, or None when the queue is empty."""
    _load_handlers()
    with SessionLocal() as db:
        job_id = _claim(db)
    if job_id is None:
        return None
    db = SessionLocal()
    try:
        job = db.get(BackgroundJob, job_id)
        fn = HANDLERS.get(job.kind)
        if fn is None:
            raise RuntimeError(f"no handler for {job.kind}")
        result = fn(db, job, _progress(job_id))
        db.commit()
        _finish(job_id, "done", result=result)
    except Exception as e:
        db.rollback()
        log.error("job %s failed: %s", job_id, traceback.format_exc())
        _finish(job_id, "failed", error=f"{type(e).__name__}: {e}")
    finally:
        db.close()
    return job_id


def _finish(job_id: int, status: str, result: dict | None = None, error: str | None = None) -> None:
    with SessionLocal() as s:
        s.execute(update(BackgroundJob).where(BackgroundJob.id == job_id).values(
            status=status, result=result, error=error, finished_at=datetime.now(UTC), progress=100 if status == "done" else BackgroundJob.progress))
        s.commit()


def drain(max_jobs: int = 100) -> int:
    n = 0
    while n < max_jobs and run_one() is not None:
        n += 1
    return n


def recover_stale() -> int:
    """Running jobs whose heartbeat stopped (process killed) are failed so they never block the queue."""
    limit = datetime.now(UTC) - timedelta(minutes=get_settings().job_stale_minutes)
    with SessionLocal() as s:
        n = s.execute(update(BackgroundJob).where(BackgroundJob.status == "running", BackgroundJob.heartbeat_at < limit).values(
            status="failed", error="Задача прервана (процесс остановлен). Запустите её повторно.", finished_at=datetime.now(UTC))).rowcount
        s.commit()
    return n or 0


def _loop() -> None:
    while True:
        try:
            if run_one() is None:
                _wake.wait(timeout=15)
                _wake.clear()
        except Exception:
            log.exception("job worker loop error")
            _wake.wait(timeout=15)
            _wake.clear()


def start_workers() -> None:
    global _started
    n = get_settings().job_worker_threads
    with _start_lock:
        if _started or n <= 0:
            return
        _started = True
        for i in range(n):
            threading.Thread(target=_loop, name=f"job-worker-{i}", daemon=True).start()


def notify() -> None:
    """Wake the in-process workers right after a job was committed."""
    _wake.set()


def _load_handlers() -> None:
    # importing registers the handlers
    import app.ml.jobs  # noqa: F401
    import app.services.quality_jobs  # noqa: F401
    import app.services.seed_jobs  # noqa: F401
