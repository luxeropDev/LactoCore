"""Scalability benchmark on a SYNTHETIC herd (default 15 000 animals, ~3 years of monthly control milkings).

Never point this at a farm database: it creates the schema in the target database, loads synthetic
data and measures. The script refuses to run unless the database name contains "bench" or "test".

    DATABASE_URL=postgresql+psycopg://lactocore@localhost:5433/lactocore_bench python -m scripts.benchmark --animals 15000

Results are printed as JSON and written to ``scripts/benchmark-results.json``.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path


def _timed(label: str, fn, results: dict, repeat: int = 1):
    best = None
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        dt = time.perf_counter() - t
        best = dt if best is None else min(best, dt)
    results[label] = round(best * 1000, 1)
    print(f"  {label:58s} {best * 1000:10.1f} ms", flush=True)
    return out


def load_synthetic(db, n_animals: int, seed: int = 1) -> dict:
    from sqlalchemy import insert

    from app.models import Animal, ImportJob, Insemination, MilkMeasurement, UltrasoundResult, VeterinaryRecord

    rng = random.Random(seed)
    job = ImportJob(filename="SYNTHETIC-benchmark.xlsx", file_hash="b" * 64, is_demo=True, status="completed")
    db.add(job)
    db.flush()
    start, end = date(2023, 1, 1), date(2025, 12, 31)
    animals = [{"inventory_number": str(10000 + i), "inzh": f"KZT{100000000 + i}", "inzh_status": "valid", "sex": "F",
                "birth_date": start - timedelta(days=rng.randint(600, 2500)), "status": "active", "source_job_id": job.id,
                "breed_id": 1, "current_group_id": rng.choice([3, 4]), "public_token": str(uuid.UUID(int=i + 1))}
               for i in range(n_animals)]
    ids = []
    for i in range(0, len(animals), 5000):
        ids += list(db.scalars(insert(Animal).returning(Animal.id), animals[i:i + 5000]))
    milk, vet, ins = [], [], []
    for aid in ids:
        calving = start + timedelta(days=rng.randint(-200, 100))
        parity = rng.randint(1, 4)
        while calving < end:
            d = calving + timedelta(days=rng.randint(8, 20))
            if rng.random() < 0.2:
                vet.append({"animal_id": aid, "event_date": calving + timedelta(days=rng.randint(20, 200)), "diagnosis": "Клинический мастит",
                            "diagnosis_category": "mastitis", "medication": "X", "source_job_id": job.id})
            ins.append({"animal_id": aid, "event_date": calving + timedelta(days=rng.randint(60, 120)), "source_job_id": job.id})
            while d < min(calving + timedelta(days=305), end):
                dim = (d - calving).days
                if d >= start:
                    milk.append({"animal_id": aid, "event_date": d, "milk_kg": round(20 * max(dim, 4) ** 0.22 * math.exp(-0.0032 * dim) * rng.uniform(0.85, 1.15), 1),
                                 "fat_pct": round(rng.gauss(3.8, 0.2), 2), "protein_pct": round(rng.gauss(3.2, 0.1), 2),
                                 "scc_thousand": round(rng.lognormvariate(5, 0.6)), "lactation_number": parity, "days_in_milk": dim, "is_valid": True,
                                 "source_job_id": job.id, "resolution_status": "resolved"})
                d += timedelta(days=rng.randint(26, 35))
            calving += timedelta(days=rng.randint(370, 430))
            parity += 1
    for rows, model in ((milk, MilkMeasurement), (vet, VeterinaryRecord), (ins, Insemination)):
        for i in range(0, len(rows), 20000):
            db.execute(insert(model), rows[i:i + 20000])
    ins_ids = list(db.scalars(__import__("sqlalchemy").select(Insemination.id).limit(len(ins) // 2)))
    db.execute(insert(UltrasoundResult), [{"insemination_id": i, "result": "pregnant", "exam_date": end} for i in ins_ids[:5000]])
    db.commit()
    return {"animals": len(ids), "milk_measurements": len(milk), "vet_records": len(vet), "inseminations": len(ins), "first_animal": ids[0]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--animals", type=int, default=15000)
    ap.add_argument("--skip-load", action="store_true")
    a = ap.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    name = url.rsplit("/", 1)[-1]
    if "bench" not in name and "test" not in name:
        sys.exit(f"refusing to run: database '{name}' is not a benchmark/test database")
    os.environ.setdefault("JWT_SECRET", "benchmark-secret-benchmark-secret-0123")
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.db.session import Base, SessionLocal, engine
    from app.etl.pipeline import ensure_dictionaries
    from app.main import app
    from app.models import Animal
    from app.seed import seed_roles, seed_users

    res: dict = {"note": "SYNTHETIC data; single machine; numbers are wall-clock best-of-N", "config": {"animals": a.animals}}
    db = SessionLocal()
    if not a.skip_load:
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        ensure_dictionaries(db)
        seed_roles(db)
        seed_users(db)
        db.commit()
        print("loading synthetic herd …", flush=True)
        t = time.perf_counter()
        res["dataset"] = load_synthetic(db, a.animals)
        res["load_seconds"] = round(time.perf_counter() - t, 1)
        print(json.dumps(res["dataset"]), flush=True)
    aid = db.scalar(select(func.min(Animal.id)))
    c = TestClient(app)
    tok = c.post("/api/auth/login", json={"username": "manager", "password": "LactoCore2026!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    api = {}
    print("API latency:", flush=True)
    _timed("GET /api/animals (registry page 1)", lambda: c.get("/api/animals", headers=h).raise_for_status(), api, 3)
    _timed("GET /api/animals?q=10500 (search)", lambda: c.get("/api/animals", params={"q": "10500"}, headers=h).raise_for_status(), api, 3)
    _timed("GET /api/animals/{id} (passport overview)", lambda: c.get(f"/api/animals/{aid}", headers=h).raise_for_status(), api, 3)
    _timed("GET /api/animals/{id}/timeline", lambda: c.get(f"/api/animals/{aid}/timeline", headers=h).raise_for_status(), api, 3)
    _timed("GET /api/herd/dashboard", lambda: c.get("/api/herd/dashboard", headers=h).raise_for_status(), api, 2)
    _timed("GET /api/herd/analytics", lambda: c.get("/api/herd/analytics", headers=h).raise_for_status(), api, 2)
    _timed("GET /api/milk-safety/today", lambda: c.get("/api/milk-safety/today", headers=h).raise_for_status(), api, 3)
    res["api_ms"] = api
    from app.services.anomalies import detect_anomalies

    q = {}
    print("Data quality:", flush=True)
    full = _timed("detect_anomalies — full herd", lambda: detect_anomalies(db), q)
    db.commit()
    _timed("detect_anomalies — incremental (1 animal, after a form)", lambda: detect_anomalies(db, animal_ids=[aid]), q, 5)
    db.commit()
    res["quality_ms"] = q
    res["anomalies_detected"] = full["detected"]
    _timed("GET /api/tasks/today (zootech view as manager)", lambda: c.get("/api/tasks/today", headers=h).raise_for_status(), api, 2)

    from app.ml import dataset, registry, service
    from app.ml import features as F

    ml = {}
    print("ML:", flush=True)
    milk, animals, vet = _timed("ml.dataset.load (all rows)", lambda: dataset.load(db), ml)
    _timed("ml.features.build_base (all rows)", lambda: F.build_base(milk, animals, vet), ml)
    for name in ("yield_forecast", "milk_anomaly", "udder_risk"):
        m = _timed(f"train_and_register {name}", lambda name=name: service.train_and_register(db, name, "benchmark"), ml)
        ml[f"{name}_status"] = m.status
        if m.status == "ready":
            registry.deploy(db, m.id, "benchmark")
            db.commit()
    out = _timed("run_inference — whole herd (all deployed models)", lambda: service.run_inference(db), ml)
    db.commit()
    ml["inference_counts"] = {k: v for k, v in out.items() if isinstance(v, dict)}
    _timed("run_inference — single animal (after a control milking)", lambda: service.run_inference(db, [aid]), ml, 3)
    db.commit()
    res["ml_ms"] = ml
    import resource  # POSIX only — the benchmark is meant for the Linux VPS / CI runner

    res["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    Path(__file__).with_name("benchmark-results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
