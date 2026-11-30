"""Read-only ML audit: re-run the three trainers on the data of a database and print the evaluation.

Nothing is registered, deployed or written to the database; artifacts are not saved. Use it to
check a model against the current data before training it from the UI, or to reproduce the
numbers quoted in docs/ML_AUDIT.md.

    DATABASE_URL=postgresql+psycopg://lactocore@localhost:5433/lactocore_demo python -m scripts.ml_audit [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import time

from app.db.session import SessionLocal
from app.ml import dataset
from app.ml import features as F
from app.ml import training as T


def _short(r: T.TrainResult) -> dict:
    m = dict(r.metrics)
    m.pop("calibration_bins", None)
    seg = m.pop("segments", None)
    out = {"algorithm": r.algorithm, "gate": r.gate, "metrics": m, "dataset": r.dataset, "limitations": r.limitations}
    if seg:
        out["segments"] = {"horizon": seg.get("horizon"), "dim_stage": seg.get("dim_stage"), "parity": seg.get("parity")}
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write the full report to this file")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    report: dict = {}
    with SessionLocal() as db:
        t = time.perf_counter()
        milk, animals, vet = dataset.load(db)
        report["data_origin"] = dataset.data_origin(db, milk)
        report["diagnostics"] = dataset.diagnostics(db)
        base = F.build_base(milk, animals, vet)
        report["feature_build_seconds"] = round(time.perf_counter() - t, 2)
    for name, fn in T.TRAINERS.items():
        t = time.perf_counter()
        try:
            r = fn(base, seed=a.seed)
            report[name] = _short(r)
        except T.InsufficientData as e:
            report[name] = {"insufficient_data": str(e), "diagnostics": e.diagnostics}
        report[name]["wall_seconds"] = round(time.perf_counter() - t, 2)
        g = report[name].get("gate", {})
        print(f"\n== {name}: gate={'PASS' if g.get('passed') else 'FAIL'} ({report[name]['wall_seconds']} s)")
        for c in g.get("checks", []):
            print(f"   {'✓' if c['passed'] else '✗'} {c['check']}: {c['value']}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2, default=str)
        print(f"\nreport written to {a.json}")


if __name__ == "__main__":
    main()
