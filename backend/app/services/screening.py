"""Explainable udder-health / productivity screening (rules-based, NOT a trained model).

Why rules and not ML: the dataset contains no verified outcome labels (e.g. confirmed
subclinical mastitis cases), so training a classifier would mean fabricating labels.
Instead, each animal receives a transparent score built from well-known dairy-herd
indicators. Every point of the score is attributed to a named indicator with the exact
recorded values that triggered it. The result is a *screening flag* for specialist review,
never a diagnosis.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Animal, MilkMeasurement, VeterinaryRecord

RULES_VERSION = "screening-rules v1.0"

RULES = [
    {"code": "SCC_ELEVATED", "points": 25, "label": "СОМК > 200 тыс./мл в последней дойке",
     "why": "Порог 200 тыс./мл широко используется как индикатор возможного субклинического воспаления вымени."},
    {"code": "SCC_HIGH", "points": 40, "label": "СОМК > 400 тыс./мл в последней дойке (вместо предыдущего правила)",
     "why": "400 тыс./мл — верхний предел для товарного молока во многих стандартах."},
    {"code": "SCC_PERSISTENT", "points": 20, "label": "СОМК > 200 в двух последних дойках подряд", "why": "Устойчивое повышение важнее разового."},
    {"code": "SCC_JUMP", "points": 15, "label": "Рост СОМК более чем в 2 раза к предыдущей дойке (и > 150)", "why": "Резкий рост может указывать на новый процесс."},
    {"code": "MILK_DROP", "points": 15, "label": "Удой < 75% от среднего трёх предыдущих доек в той же лактации (DIM < 250)",
     "why": "Неожиданное снижение удоя вне естественного спада лактации."},
    {"code": "FPR_HIGH", "points": 10, "label": "Отношение жир/белок > 1,5 в первые 100 дней лактации",
     "why": "Индикатор возможного энергетического дефицита в начале лактации."},
    {"code": "MASTITIS_HISTORY", "points": 10, "label": "Мастит, зарегистрированный в текущей лактации", "why": "Повышенный риск рецидива."},
]
_RULE = {r["code"]: r for r in RULES}


def screen(db: Session, min_level: str = "low", limit: int | None = None) -> dict[str, Any]:
    latest_global = db.scalar(select(MilkMeasurement.event_date).where(MilkMeasurement.is_valid.is_(True))
                              .order_by(MilkMeasurement.event_date.desc()).limit(1))
    if not latest_global:
        return {"items": [], "rules": RULES, "version": RULES_VERSION, "analysed": 0, "performed_at": datetime.now(UTC).isoformat(), "as_of": None}
    window_start = latest_global - timedelta(days=60)
    active_ids = {aid for (aid,) in db.execute(select(Animal.id).where(Animal.status == "active"))}
    rows = db.execute(select(MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.milk_kg, MilkMeasurement.fat_pct,
                             MilkMeasurement.protein_pct, MilkMeasurement.scc_thousand, MilkMeasurement.days_in_milk, MilkMeasurement.lactation_number)
                      .where(MilkMeasurement.is_valid.is_(True), MilkMeasurement.animal_id.is_not(None),
                             MilkMeasurement.event_date >= latest_global - timedelta(days=400))
                      .order_by(MilkMeasurement.animal_id, MilkMeasurement.event_date)).all()
    by_animal: dict[int, list] = defaultdict(list)
    for r in rows:
        if r.animal_id in active_ids:
            by_animal[r.animal_id].append(r)
    mastitis = defaultdict(list)
    for aid, d in db.execute(select(VeterinaryRecord.animal_id, VeterinaryRecord.event_date).where(VeterinaryRecord.diagnosis_category == "mastitis")):
        mastitis[aid].append(d)
    items = []
    analysed = 0
    for aid, tests in by_animal.items():
        last = tests[-1]
        if last.event_date < window_start:
            continue
        analysed += 1
        contrib: list[dict] = []

        def hit(code: str, evidence: str):
            r = _RULE[code]
            contrib.append({"code": code, "label": r["label"], "points": r["points"], "evidence": evidence})

        same_lact = [t for t in tests if t.lactation_number == last.lactation_number]
        prev = same_lact[-2] if len(same_lact) >= 2 else None
        if last.scc_thousand is not None:
            if last.scc_thousand > 400:
                hit("SCC_HIGH", f"СОМК {int(last.scc_thousand)} тыс./мл ({last.event_date:%d.%m.%Y})")
            elif last.scc_thousand > 200:
                hit("SCC_ELEVATED", f"СОМК {int(last.scc_thousand)} тыс./мл ({last.event_date:%d.%m.%Y})")
            if prev and prev.scc_thousand is not None and prev.scc_thousand > 200 and last.scc_thousand > 200:
                hit("SCC_PERSISTENT", f"{int(prev.scc_thousand)} → {int(last.scc_thousand)} тыс./мл")
            if prev and prev.scc_thousand and last.scc_thousand > 150 and last.scc_thousand > 2 * prev.scc_thousand:
                hit("SCC_JUMP", f"{int(prev.scc_thousand)} → {int(last.scc_thousand)} тыс./мл")
        if last.milk_kg is not None and last.days_in_milk is not None and last.days_in_milk < 250:
            base = [t.milk_kg for t in same_lact[-4:-1] if t.milk_kg is not None]
            if len(base) == 3:
                avg = sum(base) / 3
                if last.milk_kg < 0.75 * avg:
                    hit("MILK_DROP", f"{last.milk_kg} кг при среднем {avg:.1f} кг ({-100 * (1 - last.milk_kg / avg):.0f}%)")
        if last.fat_pct and last.protein_pct and last.days_in_milk is not None and last.days_in_milk <= 100:
            fpr = last.fat_pct / last.protein_pct
            if fpr > 1.5:
                hit("FPR_HIGH", f"жир {last.fat_pct}% / белок {last.protein_pct}% = {fpr:.2f}, DIM {last.days_in_milk}")
        if last.days_in_milk is not None:
            lact_start = last.event_date - timedelta(days=last.days_in_milk)
            m = [d for d in mastitis.get(aid, []) if d and lact_start <= d <= last.event_date]
            if m:
                hit("MASTITIS_HISTORY", f"мастит {max(m):%d.%m.%Y}")
        score = min(100, sum(c["points"] for c in contrib))
        level = "high" if score >= 50 else "medium" if score >= 25 else "low"
        if score == 0:
            continue
        items.append({"animal_id": aid, "score": score, "level": level, "contributions": contrib,
                      "last_test": {"date": last.event_date.isoformat(), "milk_kg": last.milk_kg, "fat_pct": last.fat_pct,
                                    "protein_pct": last.protein_pct, "scc_thousand": last.scc_thousand, "dim": last.days_in_milk,
                                    "lactation": last.lactation_number},
                      "history_used": len(same_lact)})
    order = {"low": 0, "medium": 1, "high": 2}
    items = [i for i in items if order[i["level"]] >= order[min_level]]
    items.sort(key=lambda x: -x["score"])
    animals = {a.id: a for a in db.scalars(select(Animal).where(Animal.id.in_([i["animal_id"] for i in items])))} if items else {}
    for i in items:
        a = animals.get(i["animal_id"])
        i["animal"] = {"id": a.id, "name": a.name, "inventory_number": a.inventory_number, "inzh": a.inzh,
                       "group": a.group.name if a.group else None} if a else None
    return {
        "version": RULES_VERSION, "performed_at": datetime.now(UTC).isoformat(), "as_of": latest_global.isoformat(),
        "window": f"последняя контрольная дойка не ранее {window_start:%d.%m.%Y}", "analysed": analysed,
        "counts": {lvl: sum(1 for i in items if i["level"] == lvl) for lvl in ("high", "medium", "low")},
        "items": items[:limit] if limit else items, "rules": RULES,
        "disclaimer": "Скрининг на основе прозрачных правил, а не обученной модели. Флаг означает «требует внимания специалиста» и не является диагнозом.",
    }
