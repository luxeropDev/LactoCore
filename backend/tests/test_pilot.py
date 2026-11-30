"""Pilot-readiness tests: re-import of a changed workbook, dry run, manual identity resolution,
demo/real data isolation, RBAC gaps, farm-local dates, milk-restriction coverage and migrations."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db.session import SessionLocal

BACKEND = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ unit
def test_status_and_sex_normalisation_edge_cases():
    from app.etl.normalize import normalize_group, normalize_sex, normalize_status

    assert normalize_status("Палата 3") is None  # not «пала» (dead)
    assert normalize_status("Пала") == "dead"
    assert normalize_status("Сдана на мясо") == "culled"
    assert normalize_status("выбыла (продана)") == "sold"
    assert normalize_status("проверить") is None
    assert normalize_sex("телёнок") is None  # says nothing about sex
    assert normalize_sex("тёлка") == "F"
    assert normalize_group("Тёлки старшего возраста")[0] == "HBR"
    assert normalize_group("Нетиели")[0] == "NET"
    assert normalize_group("Неизвестная группа")[0] is None  # unknown stays unknown


def test_restriction_coverage_rules():
    from app.models import MilkRestriction
    from app.services.serializers import restriction, restriction_covers

    r = MilkRestriction(status="active", start_date=date(2025, 5, 1), end_date=date(2025, 5, 5), medication="X", basis="инструкция")
    assert restriction_covers(r, date(2025, 5, 5)) and not restriction_covers(r, date(2025, 5, 6)) and not restriction_covers(r, date(2025, 4, 30))
    open_ended = MilkRestriction(status="active", start_date=date(2025, 5, 1), end_date=None, medication="X", basis="b", history=[])
    assert restriction_covers(open_ended, date(2030, 1, 1))  # no verified end → still restricted, never assumed safe
    assert restriction(open_ended)["end_unverified"] is True
    lifted = MilkRestriction(status="lifted", start_date=date(2025, 5, 1), end_date=None, closed_at=datetime(2025, 5, 3, 9, tzinfo=UTC),
                             medication="X", basis="b")
    assert restriction_covers(lifted, date(2025, 5, 3)) and not restriction_covers(lifted, date(2025, 5, 4))
    assert not restriction_covers(MilkRestriction(status="cancelled", start_date=date(2025, 5, 1), medication="X", basis="b"), date(2025, 5, 2))


def test_farm_today_uses_farm_timezone():
    from app.core.clock import farm_today, farm_tz

    assert farm_today() == datetime.now(farm_tz()).date()
    assert datetime.now(farm_tz()).utcoffset() == timedelta(hours=5)


def test_production_config_rejects_unsafe_defaults():
    from app.core.config import Settings

    bad = Settings(environment="production", jwt_secret="short", cookie_secure=False)
    problems = bad.validate_runtime()
    assert len(problems) == 2  # weak JWT secret + insecure cookie (demo users are off by default in production)
    assert len(Settings(environment="production", jwt_secret="x" * 40, cookie_secure=True, seed_demo_users=True).validate_runtime()) == 1
    assert not Settings(environment="production", jwt_secret="x" * 40, cookie_secure=True).validate_runtime()
    assert Settings(environment="production").demo_users_enabled is False
    assert Settings(environment="development").demo_users_enabled is True


def test_ai_parser_covers_case_questions():
    from app.ai.parser import parse

    as_of = date(2026, 10, 15)
    cases = {
        "Сколько животных сейчас находится в госпитале?": "count_by_group",
        "Какие коровы были осеменены за последний месяц?": "recent_inseminations",
        "Какие животные имеют незакрытые ветеринарные ограничения?": "active_restrictions",
        "Сколько животных в группе сухостоя?": "count_by_group",
        "Какие животные имеют неполную историю?": "incomplete_history",
        "Покажи животных с повторными инвентарными номерами.": "reused_inventory",
        "Сколько отёлов зарегистрировано за 2025 год?": "calving_count",
        "Какие животные недавно перемещались?": "recent_movements",
    }
    for q, intent in cases.items():
        got = parse(q, as_of)
        assert got and got[0] == intent, (q, got)
    assert parse("Сколько отёлов зарегистрировано за 2025 год?", as_of)[1]["year"] == 2025


# ------------------------------------------------------------------ integration (PostgreSQL)


def _changed_workbook(src: Path, dst: Path) -> Path:
    """Same book re-exported with corrections: one registry row and one milk cell edited, one new milk row."""
    from openpyxl import load_workbook

    wb = load_workbook(src)
    reg = wb["Реестр"]
    for row in reg.iter_rows(min_row=2):
        if row[2].value == "Усечённая":  # no usable INZh → matched by inventory number + birth date
            row[11].value = "проверить ИНЖ; бирка заменена"
        if row[2].value == "Префикс":
            row[3].value = "ж"  # cosmetic change of an existing value
    milk = wb["Контрольные дойки"]
    milk["D2"] = "4,0"  # corrected fat for an existing test → must not duplicate the measurement
    milk.append(["15.06.2025", "1027", 30.1, 3.7, 3.2, 150])
    wb.save(dst)
    return dst


@pytest.mark.db
def test_changed_workbook_reimport_matches_instead_of_duplicating(imported, workbook, tmp_path):
    from app.etl.pipeline import ImportPipeline
    from app.etl.reader import read_workbook
    from app.models import Animal, ImportJob, ImportSourceRecord, MilkMeasurement

    db = SessionLocal()
    animals_before = db.scalar(select(func.count(Animal.id)))
    milk_before = db.scalar(select(func.count(MilkMeasurement.id)))
    wb = read_workbook(_changed_workbook(workbook, tmp_path / "v2.xlsx"))
    job = ImportJob(filename="v2.xlsx", file_hash=wb.file_hash, status="running")
    db.add(job)
    db.flush()
    summary = ImportPipeline(db, job, wb).run()
    job.status = "completed"
    db.commit()
    assert db.scalar(select(func.count(Animal.id))) == animals_before  # changed registry rows matched, not duplicated
    assert db.scalar(select(func.count(MilkMeasurement.id))) == milk_before + 1  # corrected row matched, new row added
    statuses = dict(db.execute(select(ImportSourceRecord.status, func.count()).where(ImportSourceRecord.job_id == job.id)
                               .group_by(ImportSourceRecord.status)).all())
    assert statuses.get("matched", 0) + statuses.get("updated", 0) >= 2
    assert summary["totals"]["imported"] == 1
    db.close()


@pytest.mark.db
def test_dry_run_counts_without_writing(imported, workbook, tmp_path):
    from app.etl.pipeline import ImportPipeline
    from app.etl.reader import read_workbook
    from app.models import Animal, ImportJob, MilkMeasurement

    path = _changed_workbook(workbook, tmp_path / "v3.xlsx")
    from openpyxl import load_workbook

    wbx = load_workbook(path)
    wbx["Контрольные дойки"].append(["15.07.2025", "1027", 29.0, 3.6, 3.1, 160])
    wbx.save(path)
    db = SessionLocal()
    before = (db.scalar(select(func.count(Animal.id))), db.scalar(select(func.count(MilkMeasurement.id))))
    job = ImportJob(filename="dry.xlsx", file_hash="x" * 64, status="previewed")
    db.add(job)
    db.commit()
    wb = read_workbook(path)
    summary = ImportPipeline(db, job, wb, dry_run=True).run()
    db.rollback()
    after = (db.scalar(select(func.count(Animal.id))), db.scalar(select(func.count(MilkMeasurement.id))))
    assert before == after
    assert summary["dry_run"] and summary["totals"]["imported"] == 1  # only the July row is new
    assert {"matched", "updated", "skipped", "review", "errors", "warnings"} <= set(summary["totals"])
    assert summary["anomalies"]["detected"] is None
    db.close()


@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _token(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": "LactoCore2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.db
def test_manual_identity_resolution_workflow(client):
    from app.models import AuditLog, Insemination

    zoo, vet, op = _token(client, "zootech"), _token(client, "vet"), _token(client, "operator")
    lst = client.get("/api/identity/unresolved", headers=zoo).json()
    amb = next(i for i in lst["items"] if i["entity_type"] == "insemination" and i["date"] == "2022-09-01")
    assert amb["status"] == "ambiguous" and amb["source"]["sheet"] == "Осеменения" and amb["raw"]
    cands = client.get(f"/api/identity/insemination/{amb['id']}/candidates", headers=zoo).json()["candidates"]
    names = {c["name"] for c in cands}
    assert {"Старая", "Новая"} <= names
    assert all(c["on_farm_at_event"] is False for c in cands if c["name"] in ("Старая", "Новая"))
    old = next(c for c in cands if c["name"] == "Старая")
    body = {"action": "link", "animal_id": old["id"], "note": "сверено с бумажным журналом осеменатора"}
    assert client.post(f"/api/identity/insemination/{amb['id']}/resolve", json=body, headers=op).status_code == 403
    assert client.post(f"/api/identity/insemination/{amb['id']}/resolve", json=body, headers=vet).status_code == 403  # out of vet scope
    r = client.post(f"/api/identity/insemination/{amb['id']}/resolve", json=body, headers=zoo)
    assert r.status_code == 200, r.text
    db = SessionLocal()
    ins = db.get(Insemination, amb["id"])
    assert ins.animal_id == old["id"] and ins.resolution_status == "manual" and "бумажным журналом" in ins.resolution_note
    assert ins.inventory_raw == "1027" and ins.raw  # source preserved
    assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "identity.resolve", AuditLog.entity_id == str(ins.id))) == 1
    db.close()
    assert client.get("/api/identity/unresolved", headers=op).status_code == 403


@pytest.mark.db
def test_rbac_gaps_closed_and_patch_validated(client):
    from app.models import Animal

    op, zoo = _token(client, "operator"), _token(client, "zootech")
    db = SessionLocal()
    a = db.scalar(select(Animal).where(Animal.name == "Новая"))
    db.close()
    assert client.get(f"/api/animals/{a.id}/pedigree", headers=op).status_code == 403
    assert client.get(f"/api/animals/{a.id}/pedigree", headers=zoo).status_code == 200
    assert client.patch(f"/api/animals/{a.id}", json={"mother_id": a.id}, headers=zoo).status_code == 422
    assert client.patch(f"/api/animals/{a.id}", json={"mother_id": 999999}, headers=zoo).status_code == 422
    assert client.patch(f"/api/animals/{a.id}", json={"breed_id": 999999}, headers=zoo).status_code == 422
    future = (date.today() + timedelta(days=10)).isoformat()
    assert client.patch(f"/api/animals/{a.id}", json={"birth_date": future}, headers=zoo).status_code == 422


@pytest.mark.db
def test_milk_journal_flags_restricted_tests(client):
    zoo = _token(client, "zootech")
    items = client.get("/api/productivity", params={"page_size": 200}, headers=zoo).json()["items"]
    assert items and all("under_restriction" in i for i in items)


@pytest.mark.db
def test_demo_data_is_isolated_and_purgeable(client):
    from app.models import Animal, ImportJob, Insemination
    from app.services.dataset import dataset_state, purge_demo

    db = SessionLocal()
    real_before = db.scalar(select(func.count(Animal.id)))
    demo = ImportJob(filename="demo.xlsx", file_hash="d" * 64, is_demo=True, status="completed")
    db.add(demo)
    db.flush()
    cow = Animal(inventory_number="D-1", sex="F", birth_date=date(2020, 1, 1), status="active", source_job_id=demo.id)
    db.add(cow)
    db.flush()
    db.add(Insemination(animal_id=cow.id, event_date=date(2024, 1, 1), source_job_id=demo.id))
    db.add(Insemination(animal_id=cow.id, event_date=date(2024, 2, 1)))  # entered by hand on a demo cow
    real_job = ImportJob(filename="real.xlsx", file_hash="r" * 64, is_demo=False, status="previewed", preview={"can_import": True})
    db.add(real_job)
    db.commit()
    assert dataset_state(db)["has_demo"]
    mgr, zoo = _token(client, "manager"), _token(client, "zootech")
    assert client.post(f"/api/imports/{real_job.id}/run", headers=zoo).status_code == 409  # never mixed silently
    assert client.post(f"/api/imports/{real_job.id}/run", params={"replace_demo": True}, headers=zoo).status_code == 403  # manager only
    stats = purge_demo(db)
    db.commit()
    assert stats["animals"] == 1 and stats["events"] == 2
    assert db.scalar(select(func.count(Animal.id))) == real_before
    assert db.get(ImportJob, demo.id).status == "purged"
    assert not dataset_state(db)["has_demo"]
    real_job.status = "failed"  # keep it out of the way of other tests
    db.commit()
    assert client.post("/api/imports/demo/purge", headers=zoo).status_code == 403
    assert client.post("/api/imports/demo/purge", headers=mgr).status_code == 200
    db.close()


@pytest.mark.db
def test_alembic_migrations_match_models():
    """A fresh database built only from migrations must equal the ORM models (no drift)."""
    import psycopg

    from tests.conftest import TEST_DB

    url = TEST_DB.rsplit("/", 1)[0] + "/lactocore_migrations_check"
    base = TEST_DB.replace("postgresql+psycopg://", "postgresql://").rsplit("/", 1)[0]
    with psycopg.connect(base + "/postgres", autocommit=True) as c:
        c.execute("drop database if exists lactocore_migrations_check")
        c.execute("create database lactocore_migrations_check")
    env = {**os.environ, "DATABASE_URL": url}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    check = (
        "from alembic.migration import MigrationContext\n"
        "from alembic.autogenerate import compare_metadata\n"
        "from app.db.session import engine, Base\nimport app.models\n"
        "c = engine.connect()\nprint(len(compare_metadata(MigrationContext.configure(c), Base.metadata)))\n"
    )
    r = subprocess.run([sys.executable, "-c", check], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "0"


@pytest.mark.db
def test_interrupted_import_is_recovered_on_startup(imported):
    from app.main import recover_interrupted_imports
    from app.models import ImportJob

    db = SessionLocal()
    job = ImportJob(filename="crash.xlsx", file_hash="c" * 64, status="running")
    db.add(job)
    db.commit()
    recover_interrupted_imports()
    db.refresh(job)
    assert job.status == "failed" and "перезапуском" in job.error
    db.close()


@pytest.mark.db
def test_dashboard_hides_audit_activity_from_non_managers(client):
    op, mgr = _token(client, "operator"), _token(client, "manager")
    assert client.get("/api/herd/dashboard", headers=op).json()["recent_actions"] == []
    assert client.get("/api/herd/dashboard", headers=mgr).json()["recent_actions"]  # logins/imports are audited
    cfg = client.get("/api/auth/config").json()  # public: only says whether demo accounts / the demo role selector exist
    assert set(cfg) == {"demo_users", "demo_mode", "demo_roles", "app"}
    assert cfg["demo_mode"] is False and cfg["demo_roles"] == []  # DEMO_MODE is off by default: nothing else is disclosed
