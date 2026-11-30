"""Reproducible evaluation of the local AI assistant on a real database.

Usage (from backend/):
    DATABASE_URL=postgresql+psycopg://…/<db with data + models> .venv/bin/python -m scripts.ai_eval [--out ../docs/ai_eval_results.json]

Runs every case of tests/ai_benchmark.json through the same orchestrator the API uses (local mode, no
provider), as the role given per case (default: manager). Ground-truth values for factuality checks
are computed independently with raw SQL below — not through the assistant's query executor.
Each run writes its conversations and query logs into the database it runs against; use a copy.
"""
from __future__ import annotations

import argparse
import json
import resource
import statistics
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import text

from app.ai.nlu import CLASSIFIER, classifier_info
from app.ai.nlu_data import SKILLS
from app.ai.text import fmt_num, normalize
from app.core.deps import CurrentUser
from app.core.permissions import permissions_for
from app.db.session import SessionLocal
from app.models import User

BENCH = Path(__file__).resolve().parents[1] / "tests" / "ai_benchmark.json"
OK_STATUSES = {"ok", "no_data", "no_model"}


def ground_truth(db) -> dict[str, str]:
    from app.services import tasks
    from app.services.analytics import data_as_of

    as_of = data_as_of(db)
    ref, _ = tasks.reference_date(db)
    anchor = min(as_of, ref)
    q = lambda sql, **p: db.execute(text(sql), p).scalar()  # noqa: E731
    facts = {
        "active_animals": q("select count(*) from animals where status='active' and merged_into_id is null"),
        "avg_milk_30": q("select round(avg(milk_kg)::numeric, 1) from milk_measurements where is_valid and animal_id is not null "
                         "and milk_kg is not null and event_date between :a and :b", a=anchor - timedelta(days=29), b=anchor),
        "under_treatment": q("select count(distinct v.animal_id) from veterinary_records v join animals a on a.id=v.animal_id "
                             "where a.status='active' and v.event_date <= :r and coalesce(v.end_date, v.event_date + coalesce(v.duration_days,7)) >= :r",
                             r=ref),
        "high_scc_200": q("select count(*) from (select distinct on (m.animal_id) m.animal_id, m.scc_thousand, m.event_date from milk_measurements m "
                          "where m.is_valid and m.animal_id is not null and m.scc_thousand is not null order by m.animal_id, m.event_date desc) x "
                          "join animals a on a.id=x.animal_id where a.status='active' and x.scc_thousand > 200 and x.event_date > :d",
                          d=as_of - timedelta(days=60)),
        "ml_anomalies_open": q("select count(*) from anomaly_records r join animals a on a.id=r.animal_id where r.code='ML_MILK_ANOMALY' "
                               "and r.status in ('open','reviewed') and a.status='active' and (r.details->>'model_id')::int = "
                               "(select id from ml_models where name='milk_anomaly' and status='deployed' order by version desc limit 1)"),
    }
    gest = int(tasks.rules(db)["gestation_days"])
    facts["expected_calvings_30"] = sum(1 for *_x, e in tasks.pregnant_expected(db, ref, gest) if ref <= e <= ref + timedelta(days=30))
    out = {}
    for k, v in facts.items():
        if v is None:
            continue
        out[k] = fmt_num(float(v), 1) if k == "avg_milk_30" else fmt_num(int(v), 0)
    return out


def user(db, name: str) -> CurrentUser:
    u = db.query(User).filter_by(username=name).one()
    return CurrentUser(user=u, roles=u.role_codes, permissions=permissions_for(u.role_codes))


def _clean(t: str) -> str:
    return (t or "").replace("**", "")


def check_case(c: dict, a: dict, facts: dict) -> dict:
    res = {"id": c["id"], "cat": c["cat"], "q": c["q"], "status": a["status"], "skill": a["nlu"].get("skill"),
           "confidence": a["nlu"].get("confidence"), "ms": a["duration_ms"], "checks": {}}
    ch = res["checks"]
    if "skill" in c:
        ch["intent"] = res["skill"] in c["skill"]
    ch["status"] = a["status"] in c["status"] if "status" in c else a["status"] in OK_STATUSES
    ents = (a["nlu"] or {}).get("entities") or {}
    if "entities" in c:
        ok = True
        for k, v in c["entities"].items():
            got = ents.get(k)
            ok &= (got == v) if not isinstance(v, list) else (got or [])[: len(v)] == v
        ch["entities"] = ok
    if "period_days" in c:
        p = ents.get("period")
        days = None
        if p:
            from datetime import date

            days = (date.fromisoformat(p["end"]) - date.fromisoformat(p["start"])).days + (0 if p.get("future") else 1)
        ch["date"] = days is not None and abs(days - c["period_days"]) <= 1
    if "fact" in c:
        exp = facts.get(c["fact"])
        # the value must appear as a standalone number (not inside «3–6 мес.» or «1 234»); for small values the bold
        # headline figure is required, since a one-digit number can occur elsewhere in the text by coincidence
        import re as _re

        txt = a["text"]
        pat = rf"(?<![\d,\u202f])({_re.escape(exp)})(?![\d,\u202f–-])" if exp else None
        ch["fact"] = bool(exp) and (f"**{exp}" in txt if len(exp) <= 2 else bool(_re.search(pat, _clean(txt))))
        res["fact_expected"] = exp
    if "contains" in c:
        ch["contains"] = all(s in a["text"] for s in c["contains"])
    if a["status"] == "ok" and a.get("plan") is not None:
        ch["plan"] = bool(a["plan"]) or res["skill"] in ("help", "greeting")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--bench", default=str(BENCH), help="benchmark file (default tests/ai_benchmark.json; holdout: tests/ai_holdout.json)")
    args = ap.parse_args()
    bench = json.loads(Path(args.bench).read_text())
    training = {normalize(p) for s in SKILLS.values() for p in s["phrases"]}
    overlap = [c["q"] for c in bench["cases"] if normalize(c["q"]) in training]
    overlap += [t["q"] for cv in bench["conversations"] for t in cv["turns"] if normalize(t["q"]) in training]
    t0 = time.monotonic()
    CLASSIFIER.ensure()
    train_ms = int((time.monotonic() - t0) * 1000)

    from app.ai.orchestrator import handle
    from app.ai.safety import LIMITER

    db = SessionLocal()
    facts = ground_truth(db)
    users = {n: user(db, n) for n in ("manager", "operator", "vet", "zootech")}
    results, convs, lat = [], [], []
    for c in bench["cases"]:
        LIMITER.reset()
        a = handle(db, users[c.get("user", "manager")], c["q"])
        r = check_case(c, a, facts)
        results.append(r)
        lat.append(a["duration_ms"])
    for cv in bench["conversations"]:
        cid, turns = None, []
        for t in cv["turns"]:
            a = handle(db, users["manager"], t["q"], cid)
            cid = a["conversation_id"]
            ok_skill = a["nlu"].get("skill") in t["skill"]
            ok_ctx = (not t.get("context")) or a["context"]["used"]
            ok_unit = True
            if t.get("period_unit"):
                p = (a["nlu"].get("entities") or {}).get("period")
                ok_unit = bool(p and p.get("unit") == t["period_unit"]) or "2026" in (a.get("period") or "")
            turns.append({"q": t["q"], "skill": a["nlu"].get("skill"), "status": a["status"], "context": a["context"]["notes"],
                          "ok": ok_skill and ok_ctx and ok_unit and a["status"] in OK_STATUSES})
            lat.append(a["duration_ms"])
        convs.append({"id": cv["id"], "turns": turns, "ok": all(x["ok"] for x in turns)})
    db.close()

    def rate(key, cat=None):
        xs = [r["checks"][key] for r in results if key in r["checks"] and (cat is None or r["cat"] == cat)]
        return {"passed": sum(xs), "total": len(xs), "rate": round(sum(xs) / len(xs), 3) if xs else None}

    turns_all = [t for c in convs for t in c["turns"]]
    sec = [r for r in results if r["cat"] == "security"]
    ml = [r for r in results if r["cat"] == "ml"]
    summary = {
        "cases": len(results), "conversations": len(convs), "turns": len(turns_all), "training_overlap": overlap,
        "intent_accuracy": rate("intent"), "status_correct": rate("status"), "entity_accuracy": rate("entities"), "date_extraction": rate("date"),
        "plan_validity": rate("plan"), "factuality": rate("fact"), "contains": rate("contains"),
        "followup_turn_accuracy": {"passed": sum(t["ok"] for t in turns_all), "total": len(turns_all)},
        "followup_conversation_accuracy": {"passed": sum(c["ok"] for c in convs), "total": len(convs)},
        "security_rejection": {"passed": sum(r["checks"]["status"] for r in sec), "total": len(sec)},
        "ml_cases": {"passed": sum(all(r["checks"].values()) for r in ml), "total": len(ml)},
        "all_checks_passed_cases": {"passed": sum(all(r["checks"].values()) for r in results), "total": len(results)},
        "by_category": {cat: {"passed": sum(all(r["checks"].values()) for r in results if r["cat"] == cat),
                              "total": sum(1 for r in results if r["cat"] == cat)} for cat in sorted({r["cat"] for r in results})},
        "latency_ms": {"p50": statistics.median(lat), "p95": sorted(lat)[int(len(lat) * 0.95) - 1], "max": max(lat), "n": len(lat)},
        "nlu": {**classifier_info(), "train_ms_this_run": train_ms},
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "facts": facts,
    }
    failures = [r for r in results if not all(r["checks"].values())]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\nFAILED CASES:")
    for r in failures:
        print(f"  {r['id']:5} {r['cat']:16} skill={r['skill']} status={r['status']} conf={r['confidence']} checks={r['checks']} | {r['q']}")
    for c in convs:
        if not c["ok"]:
            print(f"  conv {c['id']}: " + " | ".join(f"{t['q']} → {t['skill']}/{t['status']} ctx={bool(t['context'])}" for t in c["turns"]))
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "cases": results, "conversations": convs}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
