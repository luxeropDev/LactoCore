"""Standalone job worker: ``python -m app.worker``.

In Docker Compose this is the ``worker`` service: it executes ML training/inference, quality rescans and
the first-start import, so long CPU-bound work never competes with API request threads (the API container
runs with ``JOB_WORKER_THREADS=0``). Several workers may run; each job is claimed by exactly one of them.

Liveness: a heartbeat thread checks the database every 15 s and touches ``WORKER_HEARTBEAT_FILE``
(used by the container healthcheck). The API sees connected workers through ``pg_stat_activity``
(``application_name`` = ``PGAPPNAME``, ``lactocore-worker`` in Compose).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from sqlalchemy import text

from app.db.session import engine
from app.services import jobs

HEARTBEAT_FILE = Path(os.environ.get("WORKER_HEARTBEAT_FILE", "/tmp/lactocore-worker.alive"))
log = logging.getLogger("lactocore.worker")


def _heartbeat() -> None:
    while True:
        try:
            with engine.connect() as c:
                c.execute(text("select 1"))
            HEARTBEAT_FILE.touch()
        except Exception:
            log.exception("worker heartbeat: database unreachable")
        time.sleep(15)


def healthcheck(max_age: float = 60.0) -> int:
    """Exit code for the container healthcheck: 0 when the heartbeat is fresh."""
    try:
        return 0 if time.time() - HEARTBEAT_FILE.stat().st_mtime < max_age else 1
    except OSError:
        return 1


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    threading.Thread(target=_heartbeat, name="worker-heartbeat", daemon=True).start()
    n = jobs.recover_stale()
    if n:
        log.warning("marked %s stale job(s) as failed", n)
    log.info("worker %s started", jobs.WORKER_ID)
    while True:
        if jobs.run_one() is None:
            time.sleep(3)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--healthcheck"]:
        raise SystemExit(healthcheck())
    main()
