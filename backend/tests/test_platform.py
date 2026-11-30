"""Integration tests (PostgreSQL) for: incremental quality checks, treatment + milk restriction workflow,
relationship check, genealogy, manual merge/undo, operational tasks, DB-backed jobs and login throttle,
and the ML lifecycle on the database (train → register → deploy → infer → explain → feedback → rollback).
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db.session import SessionLocal

pytestmark = pytest.mark.db
PW = "LactoCore2026!"


@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _h(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _cow(db, inv, **kw):
    from app.models import Animal

    kw.setdefault("inzh_status", "missing")
    a = Animal(inventory_number=inv, sex="F", birth_date=kw.pop("birth_date", date(2020, 1, 1)), status="active", **kw)
    db.add(a)
    db.flush()
    return a


# ------------------------------------------------------------------ incremental anomaly detection
def test_incremental_check_matches_full_scan_and_touches_only_scope(client):
    from app.models import Animal, Anomaly
    from app.services.anomalies import detect_anomalies

    db = SessionLocal()
    detect_anomalies(db)
    db.commit()
    target = db.scalar(select(Animal).where(Animal.name == "Новая"))
    before_target = {a.fingerprint for a in db.scalars(select(Anomaly).where(Anomaly.animal_id == target.id, Anomaly.status == "open"))}
    others_seen = dict(db.execute(select(Anomaly.id, Anomaly.last_seen_at).where(Anomaly.animal_id != target.id)).all())
    stats = detect_anomalies(db, animal_ids=[target.id])
    db.commit()
    after_target = {a.fingerprint for a in db.scalars(select(Anomaly).where(Anomaly.animal_id == target.id, Anomaly.status == "open"))}
    assert before_target == after_target, "incremental result must equal the full-scan result for the animal"
    assert stats["scope"] >= 1 and stats["scope"] < db.scalar(select(func.count(Animal.id)))
    # animals outside the scope (and not sharing identifiers) are untouched
    scope_ids = set(db.scalars(select(Animal.id).where((Animal.inventory_number == target.inventory_number) | (Animal.id == target.id))))
    untouched = dict(db.execute(select(Anomaly.id, Anomaly.last_seen_at).where(Anomaly.animal_id.not_in(scope_ids))).all())
    assert all(untouched[k] == others_seen[k] for k in untouched if k in others_seen)
    db.close()


def test_form_triggers_incremental_not_full_scan(client, monkeypatch):
    from app.api.routes import events
    from app.models import Animal

    calls = []
    monkeypatch.setattr(events, "detect_anomalies", lambda db, import_job_id=None, animal_ids=None: calls.append(animal_ids) or {})
    db = SessionLocal()
    aid = db.scalar(select(Animal.id).where(Animal.name == "Новая"))
    db.close()
    r = client.post("/api/movements", json={"animal_id": aid, "date": "2025-06-02", "to_group_id": 6, "reason": "тест"}, headers=_h(client, "zootech"))
    assert r.status_code in (201, 422), r.text
    if r.status_code == 201:
        assert calls == [[aid]], "a journal form must re-check only the affected animal"


# ------------------------------------------------------------------ treatment + milk restriction (one workflow)
def test_treatment_requires_milk_decision_and_is_atomic(client):
    from app.models import MilkRestriction, VeterinaryRecord

    vet, op = _h(client, "vet"), _h(client, "operator")
    db = SessionLocal()
    cow = _cow(db, "VET-1")
    db.commit()
    base = {"animal_id": cow.id, "date": "2025-06-10", "diagnosis": "Клинический мастит", "medication": "Мастиет форте", "duration_days": 3}
    r = client.post("/api/veterinary", json=base, headers=vet)
    assert r.status_code == 422 and "ограничение" in r.json()["detail"]
    # invalid restriction (ends before treatment) → nothing is written
    n_before = db.scalar(select(func.count(VeterinaryRecord.id)))
    bad = {**base, "restriction": {"end_date": "2025-06-01", "basis": "Инструкция, срок выведения 5 сут."}}
    assert client.post("/api/veterinary", json=bad, headers=vet).status_code == 422
    assert db.scalar(select(func.count(VeterinaryRecord.id))) == n_before
    ok = {**base, "restriction": {"open_ended": True, "basis": "Срок выведения уточняется по инструкции"}}
    r = client.post("/api/veterinary", json=ok, headers=vet)
    assert r.status_code == 201, r.text
    body = r.json()
    rs = db.get(MilkRestriction, body["restriction"]["id"])
    assert rs.vet_record_id == body["id"] and rs.end_date is None and rs.status == "active" and rs.created_by_name
    assert body["restriction"]["end_unverified"] is True
    # explicit "not required" is accepted and audited
    r = client.post("/api/veterinary", json={**base, "date": "2025-06-11", "restriction_not_required": "Наружное применение, молоко не затрагивает"},
                    headers=vet)
    assert r.status_code == 201 and r.json()["restriction"] is None
    assert client.post("/api/veterinary", json=ok, headers=op).status_code == 403
    # mobile list: the cow is on it, operator may read it
    today = client.get("/api/milk-safety/today", headers=op).json()
    assert any(i["animal_id"] == cow.id for i in today["items"])
    # controlled closure only by vet, with a note
    assert client.post(f"/api/milk-safety/{rs.id}/action", json={"action": "lift", "note": "ok"}, headers=op).status_code == 403
    assert client.post(f"/api/milk-safety/{rs.id}/action", json={"action": "lift", "note": "Срок истёк, проверено"}, headers=vet).status_code == 200
    assert not any(i["id"] == rs.id for i in client.get("/api/milk-safety/today", headers=op).json()["items"])
    hist = client.get(f"/api/animals/{cow.id}/restrictions", headers=op).json()["items"]
    assert hist and hist[0]["status"] == "lifted"
    db.close()


def test_medication_reference_never_has_unsourced_periods(client):
    vet = _h(client, "vet")
    assert client.post("/api/medications", json={"name": "Тест-препарат", "milk_withdrawal_days": 5}, headers=vet).status_code == 422
    r = client.post("/api/medications", json={"name": "Тест-препарат", "milk_withdrawal_days": 5, "source": "Инструкция №123, п. 8"}, headers=vet)
    assert r.status_code == 201 and r.json()["verified"] is True
    assert client.post("/api/medications", json={"name": "Х"}, headers=_h(client, "zootech")).status_code == 403


# ------------------------------------------------------------------ genealogy and relationship check
def test_relationship_check_warns_on_daughter_and_requires_ack(client):
    from app.models import Bull

    zoo = _h(client, "zootech")
    db = SessionLocal()
    bull = Bull(code="TEST-B1", name="Тестовый")
    other = Bull(code="TEST-B2", name="Другой")
    db.add_all([bull, other])
    db.flush()
    grand = _cow(db, "G-1", father_bull_id=bull.id, birth_date=date(2016, 1, 1))
    mother = _cow(db, "G-2", mother_id=grand.id, father_bull_id=other.id, birth_date=date(2018, 1, 1))
    cow = _cow(db, "G-3", mother_id=mother.id, birth_date=date(2021, 1, 1))
    lonely = _cow(db, "G-4", birth_date=date(2021, 1, 1))
    db.commit()
    chk = client.get(f"/api/animals/{cow.id}/relationship-check", params={"bull_id": bull.id}, headers=zoo).json()
    assert chk["paths"] and chk["paths"][0]["generations_from_cow"] == 3 and chk["level"] == "warning"
    assert abs(chk["offspring_inbreeding"] - 0.0625) < 1e-9  # great-granddaughter: (1/2)^(0+3+1)
    unknown = client.get(f"/api/animals/{lonely.id}/relationship-check", params={"bull_id": bull.id}, headers=zoo).json()
    assert unknown["level"] == "insufficient" and not unknown["paths"], "missing pedigree must not be reported as 'no relationship'"
    body = {"animal_id": cow.id, "date": "2025-05-01", "bull_id": bull.id}
    r = client.post("/api/reproduction", json=body, headers=zoo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "RELATIONSHIP_WARNING"
    r = client.post("/api/reproduction", json={**body, "acknowledge_relationship": True}, headers=zoo)
    assert r.status_code == 201 and r.json()["relationship_check"]["level"] == "warning"
    g = client.get(f"/api/animals/{cow.id}/genealogy", headers=zoo).json()
    assert g["tree"]["mother"]["id"] == mother.id and g["tree"]["mother"]["mother"]["father"]["id"] == bull.id
    assert any(d["id"] == cow.id for d in client.get(f"/api/animals/{grand.id}/genealogy", headers=zoo).json()["descendants"])
    db.close()


# ------------------------------------------------------------------ manual merge
def test_manual_merge_moves_everything_and_can_be_undone(client):
    from app.models import Animal, AuditLog, Insemination, MilkMeasurement

    mgr, op = _h(client, "manager"), _h(client, "operator")
    db = SessionLocal()
    a = _cow(db, "M-1", name="Дубль-1", birth_date=date(2020, 3, 1))
    b = _cow(db, "M-1", name=None, birth_date=date(2020, 5, 1), inzh="KZT777777777", inzh_status="valid")
    db.add_all([MilkMeasurement(animal_id=a.id, event_date=date(2024, 1, 10), milk_kg=30, is_valid=True),
                MilkMeasurement(animal_id=b.id, event_date=date(2024, 2, 10), milk_kg=31, is_valid=True),
                Insemination(animal_id=b.id, event_date=date(2024, 3, 1))])
    db.commit()
    assert client.get("/api/merges/preview", params={"source_id": b.id, "target_id": a.id}, headers=op).status_code == 403
    pv = client.get("/api/merges/preview", params={"source_id": b.id, "target_id": a.id}, headers=mgr).json()
    assert any(c["code"] == "BIRTH" for c in pv["conflicts"]) and pv["requires_acknowledgement"]
    body = {"source_id": b.id, "target_id": a.id, "field_choices": {"inzh": "source"}, "note": "Сверено по бирке и паспорту"}
    assert client.post("/api/merges", json=body, headers=mgr).status_code == 422  # conflicts not acknowledged
    r = client.post("/api/merges", json={**body, "acknowledge_conflicts": True}, headers=mgr)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    db.expire_all()
    assert db.scalar(select(func.count(MilkMeasurement.id)).where(MilkMeasurement.animal_id == a.id)) == 2
    assert db.scalar(select(func.count(Insemination.id)).where(Insemination.animal_id == a.id)) == 1
    assert db.get(Animal, b.id).status == "merged" and db.get(Animal, b.id).merged_into_id == a.id
    assert db.get(Animal, a.id).inzh == "KZT777777777"
    reg = client.get("/api/animals", params={"q": "M-1"}, headers=mgr).json()
    assert [x["id"] for x in reg["items"]] == [a.id], "merged duplicates are hidden from the registry"
    assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "animal.merge")) >= 1
    assert client.post(f"/api/merges/{mid}/undo", json={"note": "Ошибочное объединение"}, headers=mgr).status_code == 200
    db.expire_all()
    assert db.get(Animal, b.id).status == "active" and db.get(Animal, a.id).inzh is None
    assert db.scalar(select(func.count(MilkMeasurement.id)).where(MilkMeasurement.animal_id == b.id)) == 1
    assert db.scalar(select(func.count(Insemination.id)).where(Insemination.animal_id == b.id)) == 1
    db.close()


# ------------------------------------------------------------------ operational tasks
def test_tasks_are_role_aware_and_markable(client):
    from app.models import Insemination
    from app.services.tasks import reference_date

    db = SessionLocal()
    ref, _demo = reference_date(db)
    cow = _cow(db, "T-1")
    ins = Insemination(animal_id=cow.id, event_date=ref - timedelta(days=30))
    db.add(ins)
    db.commit()
    zoo, op = _h(client, "zootech"), _h(client, "operator")
    items = client.get("/api/tasks/today", headers=zoo).json()["items"]
    task = next(t for t in items if t["key"] == f"us:{ins.id}")
    assert task["kind"] == "pregnancy_check" and task["animal"]["id"] == cow.id and "по умолчанию" in task["rule"]
    assert not any(t["kind"] == "pregnancy_check" for t in client.get("/api/tasks/today", headers=op).json()["items"])
    assert client.post("/api/tasks/mark", json={"key": task["key"], "status": "dismissed"}, headers=zoo).status_code == 422
    assert client.post("/api/tasks/mark", json={"key": task["key"], "status": "done", "note": "УЗИ сделано"}, headers=zoo).status_code == 201
    assert not any(t["key"] == task["key"] for t in client.get("/api/tasks/today", headers=zoo).json()["items"])
    assert client.put("/api/tasks/rules", json={"pregnancy_check_from_days": 30, "pregnancy_check_to_days": 35, "gestation_days": 280,
                                                "dry_off_before_calving_days": 60, "calving_soon_days": 14, "horizon_days": 7},
                      headers=zoo).status_code == 403
    db.close()


# ------------------------------------------------------------------ infrastructure
def test_login_throttle_is_shared_through_database(client):
    for _ in range(8):
        assert client.post("/api/auth/login", json={"username": "ratelimit-probe", "password": "x"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ratelimit-probe", "password": "x"}).status_code == 429


def test_db_job_queue_claims_each_job_once(client):
    from app.models import BackgroundJob
    from app.services import jobs

    db = SessionLocal()
    j1 = jobs.enqueue(db, "quality.rescan", {}, None, dedupe_key="test-rescan")
    j2 = jobs.enqueue(db, "quality.rescan", {}, None, dedupe_key="test-rescan")
    db.commit()
    assert j1.id == j2.id, "identical queued job is de-duplicated"
    assert jobs.run_one() == j1.id
    db.expire_all()
    done = db.get(BackgroundJob, j1.id)
    assert done.status == "done" and done.result["detected"] >= 0 and done.attempts == 1
    db.close()


# ------------------------------------------------------------------ ML on the database
def _load_synthetic_herd(db, n=220):
    """SYNTHETIC herd inserted under a demo import job (so it is labelled and purgeable like demo data)."""
    from app.ml import synthetic
    from app.models import Animal, ImportJob, MilkMeasurement, VeterinaryRecord

    job = ImportJob(filename="synthetic-ml-test.xlsx", file_hash="s" * 64, is_demo=True, status="completed")
    db.add(job)
    db.flush()
    milk, animals, vet = synthetic.generate(n, seed=21)
    idmap = {}
    for r in animals.itertuples():
        a = Animal(inventory_number=f"SYN-{r.id}", sex="F", birth_date=r.birth_date, status="active", inzh_status="missing", source_job_id=job.id)
        db.add(a)
        db.flush()
        idmap[r.id] = a.id
    db.add_all([MilkMeasurement(animal_id=idmap[r.animal_id], event_date=r.event_date, milk_kg=r.milk_kg, fat_pct=r.fat_pct, protein_pct=r.protein_pct,
                                scc_thousand=r.scc_thousand, lactation_number=r.lactation_number, days_in_milk=r.days_in_milk, is_valid=True,
                                source_job_id=job.id) for r in milk.itertuples()])
    db.add_all([VeterinaryRecord(animal_id=idmap[r.animal_id], event_date=r.event_date, diagnosis="Клинический мастит", diagnosis_category="mastitis",
                                 source_job_id=job.id) for r in vet.itertuples()])
    db.commit()
    return job


def test_ml_lifecycle_on_database(client):
    from app.models import Anomaly, MLFeedback, MLModel, MLPrediction
    from app.services import jobs
    from app.services.dataset import purge_demo

    mgr, zoo, op, vet = (_h(client, u) for u in ("manager", "zootech", "operator", "vet"))
    assert client.get("/api/ml/overview", headers=op).status_code == 403
    assert client.post("/api/ml/train", json={}, headers=zoo).status_code == 403
    db = SessionLocal()
    from app.ml import service

    tiny = service.train_and_register(db, "udder_risk", "test")
    assert tiny.status == "failed" and "Недостаточно" in tiny.error  # the small case workbook cannot train it — and says so
    _load_synthetic_herd(db)
    r = client.post("/api/ml/train", json={"deploy_if_passed": True}, headers=mgr)
    assert r.status_code == 202
    assert jobs.run_one() == r.json()["id"]
    db.expire_all()
    from app.models import BackgroundJob

    job = db.get(BackgroundJob, r.json()["id"])
    assert job.status == "done", job.error
    fc = db.scalar(select(MLModel).where(MLModel.name == "yield_forecast", MLModel.status == "deployed"))
    assert fc and fc.data_origin in ("synthetic_demo", "mixed") and "ДЕМО" in fc.limitations[0]
    assert fc.artifact_sha256 and fc.metrics["test"]["mae"] < fc.metrics["baseline_naive_last"]["mae"]
    p = db.scalar(select(MLPrediction).where(MLPrediction.model_id == fc.id).limit(1))
    assert p and p.explanation["contributions"] and p.target_date > p.as_of
    animal_ml = client.get(f"/api/ml/animals/{p.animal_id}", headers=vet).json()
    assert animal_ml["models"]["yield_forecast"]["latest"]["value"] == p.value
    ov = client.get("/api/ml/overview", headers=zoo).json()
    assert ov["diagnostics"]["origin"].get("synthetic_demo") and ov["external_services"] is False
    # ML findings go to the Quality Center; a decision there becomes model feedback
    finding = db.scalar(select(Anomaly).where(Anomaly.category == "ml", Anomaly.status == "open").limit(1))
    if finding:
        r = client.patch(f"/api/anomalies/{finding.id}", json={"status": "dismissed", "resolution_note": "Проверено: ошибка ввода"}, headers=vet)
        assert r.status_code == 200
        assert db.scalar(select(func.count(MLFeedback.id)).where(MLFeedback.prediction_id == finding.details["prediction_id"])) == 1
    # an unvalidated model can never be deployed; rollback to a previous validated version works
    bad = MLModel(name="yield_forecast", version=999, task="regression", algorithm="x", status="evaluated", gate={"passed": False})
    db.add(bad)
    db.commit()
    assert client.post(f"/api/ml/models/{bad.id}/deploy", json={"note": "проверка"}, headers=mgr).status_code == 422
    v2 = service.train_and_register(db, "yield_forecast", "test")
    assert v2.status == "ready"
    assert client.post(f"/api/ml/models/{v2.id}/deploy", json={"note": "новая версия"}, headers=mgr).status_code == 200
    assert client.post(f"/api/ml/models/{fc.id}/deploy", json={"note": "откат"}, headers=mgr).status_code == 200
    db.expire_all()
    assert db.get(MLModel, fc.id).status == "deployed" and db.get(MLModel, v2.id).status == "archived"
    # purging the synthetic data retires every model trained on it
    stats = purge_demo(db)
    db.commit()
    assert stats["ml_models_retired"] >= 1
    assert not db.scalar(select(func.count(MLModel.id)).where(MLModel.status == "deployed"))
    db.close()
