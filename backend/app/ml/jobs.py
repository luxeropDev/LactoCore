"""Background job handlers for ML (executed by the PostgreSQL-backed worker, never inside a request)."""
from __future__ import annotations

from app.ml import registry, service
from app.services.jobs import handler


@handler("ml.train")
def train_job(db, job, report):
    names = (job.params or {}).get("models") or list(registry.MODEL_NAMES)
    deploy = bool((job.params or {}).get("deploy_if_passed"))
    out = {}
    for i, name in enumerate(names):
        def rep(p, s, i=i):
            report(int(100 * (i + p / 100) / len(names)), s)

        m = service.train_and_register(db, name, job.created_by_name or "system", rep)
        res = {"model_id": m.id, "version": m.version, "status": m.status, "gate_passed": bool((m.gate or {}).get("passed")), "error": m.error}
        if deploy and m.status == "ready":
            registry.deploy(db, m.id, job.created_by_name or "system")
            db.commit()
            res["status"] = "deployed"
        out[name] = res
    if deploy and any(r["status"] == "deployed" for r in out.values()):
        report(95, "Инференс развёрнутых моделей")
        out["inference"] = service.run_inference(db)
        db.commit()
    return out


@handler("ml.infer")
def infer_job(db, job, report):
    ids = (job.params or {}).get("animal_ids")
    res = service.run_inference(db, ids, report)
    db.commit()
    return res
