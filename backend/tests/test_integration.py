"""End-to-end tests against PostgreSQL: ETL, identity resolution, anomalies, API and RBAC."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.db.session import SessionLocal

pytestmark = pytest.mark.db


def _animal(db, name):
    from app.models import Animal

    return db.scalar(select(Animal).where(Animal.name == name))


def test_preview_reports_structure_and_conflicts(workbook):
    from app.etl.pipeline import build_preview
    from app.etl.reader import read_workbook

    p = build_preview(read_workbook(workbook))
    titles = {s["title"] for s in p["sheets"]}
    assert {"Реестр", "Осеменения", "Отёлы", "Контрольные дойки", "Ветжурнал", "Перемещения", "Выбытие", "Быки", "Ветмероприятия"} <= titles
    assert "Легенда" in p["legend_sheets"]
    assert p["can_import"]
    assert p["conflicts"]["duplicate_inzh_count"] == 1
    assert any(r["inventory"] == "1027" for r in p["conflicts"]["reused_inventory"])
    reg = next(s for s in p["sheets"] if s["key"] == "registry")
    assert reg["duplicate_rows"] == 1


def test_registry_import_normalises_and_never_merges(imported):
    from app.models import Animal

    db = SessionLocal()
    assert db.scalar(select(func.count(Animal.id))) == 8  # 9 rows, 1 exact duplicate skipped
    old, new = _animal(db, "Старая"), _animal(db, "Новая")
    assert old.inzh == "KZT198581599" and old.inzh_raw == "KZ T1 98581599"
    assert new.inzh == "KZT222222222" and new.group.name == "Дойное 1" and new.breed.name == "Чёрно-пёстрая"
    assert _animal(db, "Префикс").inzh_status == "repaired"
    trunc = _animal(db, "Усечённая")
    assert trunc.inzh is None and trunc.inzh_status == "malformed" and trunc.needs_review
    a, b = _animal(db, "Дубль-А"), _animal(db, "Дубль-Б")
    assert a.id != b.id and a.inzh_status == b.inzh_status == "duplicate"  # not merged
    assert old.departure_date.isoformat() == "2022-06-01"
    db.close()


def test_reused_inventory_events_resolved_by_lifecycle(imported):
    from app.models import Insemination, VeterinaryRecord

    db = SessionLocal()
    old, new = _animal(db, "Старая"), _animal(db, "Новая")
    ins = {i.event_date.isoformat(): i for i in db.scalars(select(Insemination))}
    assert ins["2022-03-01"].animal_id == old.id
    assert ins["2024-05-20"].animal_id == new.id
    assert ins["2022-09-01"].animal_id is None and ins["2022-09-01"].resolution_status == "ambiguous"
    assert ins["2024-10-10"].resolution_status == "unresolved"
    assert ins["2022-03-01"].bull.code == "KZ-HO-0418"
    assert ins["2024-05-20"].bull.name == "Қыран"  # 'ҚЫРАН' matched the dictionary
    vet = db.scalar(select(VeterinaryRecord).where(VeterinaryRecord.diagnosis == "Хромота"))
    assert vet.animal_id == new.id
    # pedigree: mother "1027" for a calf born 2021 is the *old* holder
    assert _animal(db, "Префикс").mother_id == old.id
    db.close()


def test_twins_grouped_and_lactation_derived(imported):
    from app.models import Calving, MilkMeasurement

    db = SessionLocal()
    c = db.scalar(select(Calving))
    assert c.calf_count == 2 and len(c.calves) == 2
    assert {x.sex for x in c.calves} == {"M", "F"}
    assert any(x.is_alive is False for x in c.calves)
    assert c.has_complications
    milk = db.scalars(select(MilkMeasurement).order_by(MilkMeasurement.event_date)).all()
    assert milk[0].fat_pct == 3.9 and milk[0].lactation_number == 1 and milk[0].days_in_milk == 45
    assert milk[1].is_valid is False  # 315 kg
    db.close()


def test_anomalies_detected(imported):
    from app.models import Anomaly

    db = SessionLocal()
    codes = {a.code for a in db.scalars(select(Anomaly))}
    for expected in ["INZH_DUPLICATE", "INZH_MALFORMED", "INZH_REPAIRED", "STATUS_DEPARTURE_CONFLICT", "STATUS_WITHOUT_DEPARTURE",
                     "UNRESOLVED_REFERENCE", "INVENTORY_REUSED", "MILK_INVALID", "VET_NO_MEDICATION", "REGISTRY_CHECK_NOTE", "DUPLICATE_SOURCE_ROW"]:
        assert expected in codes, expected
    db.close()


def test_reimport_is_idempotent(imported, workbook):
    from app.etl.pipeline import ImportPipeline
    from app.etl.reader import read_workbook
    from app.models import Animal, Anomaly, ImportJob, Insemination

    db = SessionLocal()
    before = (db.scalar(select(func.count(Animal.id))), db.scalar(select(func.count(Insemination.id))), db.scalar(select(func.count(Anomaly.id))))
    wb = read_workbook(workbook)
    job = ImportJob(filename="again.xlsx", file_hash=wb.file_hash, status="running")
    db.add(job)
    db.flush()
    summary = ImportPipeline(db, job, wb).run()
    job.status = "completed"
    db.commit()
    after = (db.scalar(select(func.count(Animal.id))), db.scalar(select(func.count(Insemination.id))), db.scalar(select(func.count(Anomaly.id))))
    assert summary["totals"]["imported"] == 0
    assert before[:2] == after[:2]
    db.close()


def test_anomaly_rescan_keeps_decisions(imported):
    from app.models import Anomaly
    from app.services.anomalies import detect_anomalies

    db = SessionLocal()
    a = db.scalar(select(Anomaly).where(Anomaly.code == "INZH_REPAIRED"))
    a.status, a.resolution_note = "resolved", "сверено с биркой"
    db.commit()
    detect_anomalies(db)
    db.commit()
    db.refresh(a)
    assert a.status == "resolved" and a.resolution_note == "сверено с биркой"
    db.close()


# ------------------------------------------------------------------ API
@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _token(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": "LactoCore2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_auth_required_and_bad_password(client):
    assert client.get("/api/animals").status_code == 401
    assert client.post("/api/auth/login", json={"username": "vet", "password": "wrong"}).status_code == 401


def test_rbac_enforced_on_backend(client):
    op, vet, mgr, zoo = (_token(client, u) for u in ("operator", "vet", "manager", "zootech"))
    db = SessionLocal()
    aid = _animal(db, "Новая").id
    db.close()
    body = {"animal_id": aid, "date": "2025-06-01", "diagnosis": "Мастит"}
    assert client.post("/api/veterinary", json=body, headers=op).status_code == 403
    assert client.get("/api/veterinary", headers=op).status_code == 403
    assert client.post("/api/veterinary", json=body, headers=vet).status_code == 201
    assert client.get("/api/audit", headers=zoo).status_code == 403
    assert client.get("/api/audit", headers=mgr).status_code == 200
    assert client.post("/api/departures", json={"animal_id": aid, "date": "2025-06-01", "type": "sold", "reason": "x"}, headers=op).status_code == 403
    health = client.get(f"/api/animals/{aid}/health", headers=op).json()
    assert health["access"] == "limited" and health["records"] == []


def test_restriction_requires_basis_and_vet(client):
    vet, zoo = _token(client, "vet"), _token(client, "zootech")
    db = SessionLocal()
    aid = _animal(db, "Новая").id
    db.close()
    r = {"animal_id": aid, "medication": "Мастиет форте", "start_date": "2025-06-01"}
    assert client.post("/api/milk-safety", json=r, headers=vet).status_code == 422
    r["basis"] = "Инструкция по применению: срок выведения 5 суток"
    assert client.post("/api/milk-safety", json=r, headers=zoo).status_code == 403
    assert client.post("/api/milk-safety", json=r, headers=vet).status_code == 201


def test_departure_synchronises_status(client):
    zoo = _token(client, "zootech")
    db = SessionLocal()
    aid = _animal(db, "Дубль-А").id
    db.close()
    r = client.post("/api/departures", json={"animal_id": aid, "date": "2025-07-01", "type": "culled", "reason": "Хромота"}, headers=zoo)
    assert r.status_code == 201, r.text
    a = client.get(f"/api/animals/{aid}", headers=zoo).json()
    assert a["status"] == "culled" and a["departure_date"] == "2025-07-01"
    # no more events for departed animals
    assert client.post("/api/movements", json={"animal_id": aid, "date": "2025-07-02", "to_group_id": 1}, headers=zoo).status_code == 422


def test_timeline_is_chronological_and_complete(client):
    zoo = _token(client, "zootech")
    db = SessionLocal()
    aid = _animal(db, "Новая").id
    db.close()
    items = client.get(f"/api/animals/{aid}/timeline", headers=zoo).json()["items"]
    dates = [i["date"] for i in items if i["date"]]
    assert dates == sorted(dates, reverse=True)
    types = {i["type"] for i in items}
    assert {"birth", "insemination", "ultrasound", "calving", "milk", "disease", "movement", "vaccination"} <= types


def test_ai_respects_rbac_and_is_read_only(client):
    op, zoo = _token(client, "operator"), _token(client, "zootech")
    r = client.post("/api/ai/query", json={"question": "Сколько случаев мастита в 2025 году?"}, headers=op).json()
    assert r["status"] == "forbidden"
    r = client.post("/api/ai/query", json={"question": "Сколько животных находится в группе Дойное 1?"}, headers=zoo).json()
    assert r["status"] == "ok" and r["sql"] and all(q.lower().startswith("select") for q in r["sql"])


def test_pdf_and_qr(client):
    zoo = _token(client, "zootech")
    db = SessionLocal()
    a = _animal(db, "Новая")
    db.close()
    pdf = client.get(f"/api/animals/{a.id}/passport.pdf", headers=zoo)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert client.get(f"/api/animals/{a.id}/qr.png", headers=zoo).content[:4] == b"\x89PNG"
    pub = client.get(f"/api/public/verify/{a.public_token}").json()
    assert pub["valid"] and "•" in pub["inzh_masked"] and "veterinarian" not in str(pub)
