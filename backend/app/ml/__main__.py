"""CLI: local training / inference without the web server.

    python -m app.ml diagnostics
    python -m app.ml train [--model yield_forecast] [--deploy]
    python -m app.ml deploy <model_id>
    python -m app.ml infer
    python -m app.ml list
"""
from __future__ import annotations

import argparse
import json

from app.db.session import SessionLocal
from app.ml import dataset, registry, service
from app.models import MLModel


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.ml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("diagnostics")
    t = sub.add_parser("train")
    t.add_argument("--model", action="append", choices=list(registry.MODEL_NAMES))
    t.add_argument("--deploy", action="store_true", help="развернуть модели, прошедшие проверку качества")
    t.add_argument("--seed", type=int)
    d = sub.add_parser("deploy")
    d.add_argument("model_id", type=int)
    sub.add_parser("infer")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    with SessionLocal() as db:
        if a.cmd == "diagnostics":
            print(json.dumps(dataset.diagnostics(db), ensure_ascii=False, indent=2, default=str))
        elif a.cmd == "train":
            for name in a.model or list(registry.MODEL_NAMES):
                m = service.train_and_register(db, name, "cli", lambda p, s: print(f"  [{p:3d}%] {s}"), seed=a.seed)
                print(f"{name} v{m.version}: {m.status}" + (f" — {m.error}" if m.error else ""))
                for c in (m.gate or {}).get("checks", []):
                    print(f"    {'✓' if c['passed'] else '✗'} {c['check']}: {c['value']}")
                if a.deploy and m.status == "ready":
                    registry.deploy(db, m.id, "cli")
                    db.commit()
                    print(f"    → развернута (id {m.id})")
            if a.deploy:
                print(json.dumps(service.run_inference(db), ensure_ascii=False, default=str))
                db.commit()
        elif a.cmd == "deploy":
            m = registry.deploy(db, a.model_id, "cli")
            db.commit()
            print(f"deployed {m.name} v{m.version}")
        elif a.cmd == "infer":
            print(json.dumps(service.run_inference(db), ensure_ascii=False, default=str))
            db.commit()
        else:
            for m in db.query(MLModel).order_by(MLModel.name, MLModel.version):
                print(f"{m.id:4d} {m.name:16s} v{m.version:<3d} {m.status:10s} {m.data_origin or '-':15s} gate={(m.gate or {}).get('passed')}")


if __name__ == "__main__":
    main()
