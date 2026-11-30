"""Startup architecture (PostgreSQL): background first import, readiness components, idempotent seed, job recovery."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_health_is_liveness_and_ready_reports_components(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    r = client.get("/api/health/ready")
    assert r.status_code == 200
    d = r.json()
    assert {"database", "migrations", "worker", "data", "ml", "status", "problems"} <= set(d)
    assert d["database"]["ok"] and d["data"]["has_animals"]
    assert d["status"] in ("ready", "initializing", "degraded")
    # public endpoint: states only, no herd data
    assert "animals" not in str(d["data"]).replace("has_animals", "")


def test_seed_plan_is_idempotent_when_data_exists(imported):
    from app import seed

    with SessionLocal() as db:
        assert seed.plan_initial_import(db, None, replace_demo=False, allow_demo=True) is None  # animals exist → nothing to import
        assert seed.run_initial_import(db, {"kind": "demo"}) == {"skipped": "в базе уже есть животные"}


def test_seed_job_is_deduplicated_and_registered(imported):
    from app.models import BackgroundJob
    from app.services import jobs

    with SessionLocal() as db:
        a = jobs.enqueue(db, "seed.import", {"kind": "demo"}, None, dedupe_key="seed.import")
        b = jobs.enqueue(db, "seed.import", {"kind": "demo"}, None, dedupe_key="seed.import")
        assert a.id == b.id
        db.commit()
    # executing it on a populated database changes nothing and finishes cleanly
    while (jid := jobs.run_one()) is not None and jid != a.id:
        pass
    with SessionLocal() as db:
        j = db.get(BackgroundJob, a.id)
        assert j.status == "done" and j.result == {"skipped": "в базе уже есть животные"}, (j.status, j.error)


def test_api_restart_does_not_fail_import_owned_by_worker(imported):
    from app.main import recover_interrupted_imports
    from app.models import BackgroundJob, ImportJob

    with SessionLocal() as db:
        bj = BackgroundJob(kind="seed.import", status="running", params={"kind": "demo"}, dedupe_key="seed.import-test",
                           started_at=datetime.now(UTC), heartbeat_at=datetime.now(UTC))
        sys_job = ImportJob(filename="seed.xlsx", file_hash="s" * 64, status="running", username="system")
        ui_job = ImportJob(filename="ui.xlsx", file_hash="u" * 64, status="running", username="zootech")
        db.add_all([bj, sys_job, ui_job])
        db.commit()
        ids = (bj.id, sys_job.id, ui_job.id)
    recover_interrupted_imports()
    with SessionLocal() as db:
        assert db.get(ImportJob, ids[1]).status == "running"   # still owned by the worker's seed job
        assert db.get(ImportJob, ids[2]).status == "failed"    # API-thread import cannot survive an API restart
        db.get(BackgroundJob, ids[0]).status = "failed"
        db.commit()
    # when no seed job is active, an orphaned system import is recovered too
    recover_interrupted_imports()
    with SessionLocal() as db:
        assert db.get(ImportJob, ids[1]).status == "failed"
        for j in db.scalars(select(ImportJob).where(ImportJob.id.in_(ids[1:]))):
            db.delete(j)
        db.delete(db.get(BackgroundJob, ids[0]))
        db.commit()


def test_worker_healthcheck_reflects_heartbeat(tmp_path, monkeypatch):
    import os
    import time

    from app import worker

    f = tmp_path / "alive"
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", f)
    assert worker.healthcheck() == 1
    f.touch()
    assert worker.healthcheck() == 0
    old = time.time() - 300
    os.utime(f, (old, old))
    assert worker.healthcheck() == 1


def test_refresh_cookie_renamed_with_legacy_compatibility(client):
    r = client.post("/api/auth/login", json={"username": "manager", "password": "LactoCore2026!"})
    assert r.status_code == 200
    tok = r.cookies.get("lactocore_refresh")
    assert tok and not r.cookies.get("boviid_refresh")
    client.cookies.clear()
    # a session created before the rename (old cookie name) keeps working and is migrated
    r2 = client.post("/api/auth/refresh", cookies={"boviid_refresh": tok})
    assert r2.status_code == 200, r2.text
    assert r2.cookies.get("lactocore_refresh")
    client.cookies.clear()
    assert client.post("/api/auth/refresh").status_code == 401


def test_exports_use_public_name(client):
    h = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "manager", "password": "LactoCore2026!"}).json()["access_token"]}
    r = client.get("/api/animals/export", headers=h, params={"fmt": "csv"})
    assert r.status_code == 200, r.text
    assert "lactocore-registry" in r.headers.get("content-disposition", "")


def test_merge_covers_every_table_referencing_animals():
    """A new table with a FK to animals must be handled by the merge (moved, rebuilt or merge metadata) — no silent data loss."""
    import app.models  # noqa: F401
    from app.db.session import Base
    from app.services.merge import MOVABLE

    moved = {(m.__tablename__, col.key) for m, col in MOVABLE.values()}
    derived_or_meta = {("lactations", "animal_id"),          # rebuilt from calvings after merge/undo (rebuild_lactations)
                       ("animals", "merged_into_id"),        # merge pointer itself
                       ("animal_merges", "source_id"), ("animal_merges", "target_id")}
    fks = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns for fk in c.foreign_keys if fk.column.table.name == "animals"}
    missing = fks - moved - derived_or_meta
    assert not missing, f"tables referencing animals not handled by merge: {missing}"
