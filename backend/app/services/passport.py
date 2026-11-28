"""Digital passport assembly: overview, unified timeline, reproductive state, pedigree."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.core.deps import CurrentUser
from app.core.permissions import P
from app.etl.normalize import (
    CALVING_COURSE_LABELS,
    DIAGNOSIS_CATEGORY_LABELS,
    STATUS_LABELS,
    US_LABELS,
)
from app.models import (
    Animal,
    Anomaly,
    Calving,
    Departure,
    GroupMovement,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)
from app.services import serializers as S


def _fmt(x: date | None) -> str:
    return x.strftime("%d.%m.%Y") if x else "—"


def load(db: Session, animal_id: int) -> dict[str, list]:
    return {
        "ins": db.scalars(select(Insemination).where(Insemination.animal_id == animal_id).order_by(Insemination.event_date)).all(),
        "calv": db.scalars(select(Calving).where(Calving.animal_id == animal_id).order_by(Calving.event_date)).all(),
        "milk": db.scalars(select(MilkMeasurement).where(MilkMeasurement.animal_id == animal_id).order_by(MilkMeasurement.event_date)).all(),
        "vet": db.scalars(select(VeterinaryRecord).where(VeterinaryRecord.animal_id == animal_id).order_by(VeterinaryRecord.event_date)).all(),
        "vev": db.scalars(select(VeterinaryEvent).where(VeterinaryEvent.animal_id == animal_id).order_by(VeterinaryEvent.event_date)).all(),
        "mov": db.scalars(select(GroupMovement).where(GroupMovement.animal_id == animal_id).order_by(GroupMovement.event_date, GroupMovement.id)).all(),
        "dep": db.scalars(select(Departure).where(Departure.animal_id == animal_id).order_by(Departure.event_date)).all(),
        "rst": db.scalars(select(MilkRestriction).where(MilkRestriction.animal_id == animal_id).order_by(MilkRestriction.start_date.desc())).all(),
    }


def group_vaccinations(db: Session, a: Animal, data: dict) -> list[VeterinaryEvent]:
    """Group-level events that applied to the animal: it was in that group on the event date."""
    intervals: list[tuple[date, date | None, int | None]] = []
    moves = [m for m in data["mov"] if m.event_date]
    if moves:
        start = a.birth_date or date.min
        prev_group = moves[0].from_group_id
        for m in moves:
            intervals.append((start, m.event_date, prev_group))
            start, prev_group = m.event_date, m.to_group_id
        intervals.append((start, a.departure_date, prev_group))
    elif a.current_group_id:
        intervals.append((a.birth_date or date.min, a.departure_date, a.current_group_id))
    gids = {g for *_, g in intervals if g}
    if not gids:
        return []
    events = db.scalars(select(VeterinaryEvent).where(VeterinaryEvent.scope == "group", VeterinaryEvent.group_id.in_(gids))
                        .order_by(VeterinaryEvent.event_date)).all()
    out = []
    for ev in events:
        if not ev.event_date:
            continue
        for s, e, g in intervals:
            if g == ev.group_id and s <= ev.event_date and (e is None or ev.event_date < e):
                out.append(ev)
                break
    return out


def reproductive_state(a: Animal, data: dict) -> dict[str, Any]:
    if a.sex == "M":
        return {"code": "na", "label": "Не применимо", "detail": None}
    if a.status != "active":
        return {"code": "inactive", "label": "Выбыла", "detail": None}
    last_calv = data["calv"][-1].event_date if data["calv"] else None
    ins_after = [i for i in data["ins"] if i.event_date and (not last_calv or i.event_date > last_calv)]
    today = farm_today()
    if ins_after:
        last = ins_after[-1]
        us = [u for u in last.ultrasounds if u.result]
        if us:
            r = sorted(us, key=lambda u: u.exam_date or date.min)[-1]
            if r.result == "pregnant":
                due = last.event_date + timedelta(days=280)
                return {"code": "pregnant", "label": "Стельная", "detail": f"осеменение {_fmt(last.event_date)}, ожидаемый отёл ≈ {_fmt(due)}",
                        "expected_calving": due.isoformat(), "days_pregnant": (today - last.event_date).days}
            if r.result == "open":
                return {"code": "open", "label": "Яловая", "detail": f"УЗИ {_fmt(r.exam_date)}: не стельная"}
            return {"code": "doubtful", "label": "Требуется повторное УЗИ", "detail": f"УЗИ {_fmt(r.exam_date)}: сомнительно"}
        return {"code": "inseminated", "label": "Осеменена", "detail": f"{_fmt(last.event_date)}, результат диагностики не внесён"}
    if last_calv:
        return {"code": "fresh", "label": "После отёла", "detail": f"{(today - last_calv).days} дн. с отёла {_fmt(last_calv)}"}
    return {"code": "maiden", "label": "Не осеменялась", "detail": None}


def overview(db: Session, a: Animal, user: CurrentUser) -> dict[str, Any]:
    data = load(db, a.id)
    out = S.animal_full(a)
    out["mother"] = S.animal_brief(db.get(Animal, a.mother_id)) if a.mother_id else None
    out["reproductive_state"] = reproductive_state(a, data)
    out["counts"] = {"inseminations": len(data["ins"]), "calvings": len(data["calv"]), "milk_tests": len(data["milk"]),
                     "vet_records": len(data["vet"]), "movements": len(data["mov"])}
    out["latest_calving"] = S.calving(data["calv"][-1]) if data["calv"] else None
    out["recent_inseminations"] = [S.insemination(i) for i in data["ins"][-3:]][::-1]
    valid_milk = [m for m in data["milk"] if m.is_valid]
    out["latest_milk"] = [S.milk(m) for m in valid_milk[-3:]][::-1]
    out["latest_vet"] = [S.vet_record(v, full=user.has(P.VET_READ)) for v in data["vet"][-3:]][::-1]
    active_r = [r for r in data["rst"] if r.status == "active" and (r.end_date is None or r.end_date >= farm_today())]
    out["active_restrictions"] = [S.restriction(r) for r in active_r]
    anomalies = db.scalars(select(Anomaly).where(Anomaly.animal_id == a.id, Anomaly.status.in_(["open", "reviewed"]))
                           .order_by(Anomaly.severity)).all()
    out["alerts"] = [{"id": x.id, "severity": x.severity, "title": x.title, "description": x.description, "category": x.category,
                      "status": x.status} for x in sorted(anomalies, key=lambda x: {"critical": 0, "high": 1, "medium": 2, "low": 3}[x.severity])]
    out["recent_events"] = timeline(db, a, user, data)[:8]
    out["offspring_count"] = db.scalar(select(func.count()).select_from(Animal).where(Animal.mother_id == a.id))
    return out


def timeline(db: Session, a: Animal, user: CurrentUser, data: dict | None = None) -> list[dict]:
    data = data or load(db, a.id)
    ev: list[dict] = []

    def add(dt, typ, cat, title, desc=None, meta=None, src=None):
        ev.append({"date": dt.isoformat() if dt else None, "type": typ, "category": cat, "title": title, "description": desc,
                   "meta": meta or {}, "source": src})

    if a.birth_date:
        add(a.birth_date, "birth", "lifecycle", "Рождение", f"Мать: {a.mother_ref_raw or '—'}, отец: {a.father.display_name if a.father else (a.father_ref_raw or '—')}")
    if a.arrival_date:
        add(a.arrival_date, "arrival", "lifecycle", "Поступление на ферму", f"{S.ORIGIN_LABELS.get(a.origin_type or '', a.origin_raw or '')}"
            + (f", {a.origin_country}" if a.origin_country else ""))
    if user.has(P.REPRO_READ):
        for i in data["ins"]:
            add(i.event_date, "insemination", "reproduction", "Осеменение",
                f"Бык: {i.bull.display_name if i.bull else (i.bull_raw or '—')}; {i.semen_type or ''}; техник {i.technician or '—'}",
                {"attempt": i.attempt_number}, {"sheet": i.source_sheet, "row": i.source_row})
            for u in i.ultrasounds:
                if u.exam_date or u.result:
                    add(u.exam_date, "ultrasound", "reproduction", "УЗИ-диагностика",
                        US_LABELS.get(u.result or "", u.result_raw or "результат не внесён"), {"result": u.result})
    if user.has(P.CALVING_READ):
        for c in data["calv"]:
            calves = ", ".join(("бычок" if x.sex == "M" else "тёлочка" if x.sex == "F" else "?") + ("" if x.is_alive is not False else " (мёртв.)") for x in c.calves)
            add(c.event_date, "calving", "reproduction", f"Отёл{' (двойня)' if c.calf_count > 1 else ''}",
                f"Лактация {c.lactation_number or '—'}; {CALVING_COURSE_LABELS.get(c.course or '', c.course_raw or '—')}; приплод: {calves or '—'}"
                + (f"; осложнения: {c.complications}" if c.complications else ""), {"complications": c.has_complications},
                {"sheet": c.source_sheet, "row": c.source_row})
    if user.has(P.MILK_READ):
        for m in data["milk"]:
            add(m.event_date, "milk", "productivity", "Контрольная дойка",
                f"{m.milk_kg if m.milk_kg is not None else '—'} кг · жир {m.fat_pct or '—'}% · белок {m.protein_pct or '—'}% · СОМК {int(m.scc_thousand) if m.scc_thousand is not None else '—'} тыс./мл",
                {"valid": m.is_valid, "dim": m.days_in_milk}, {"sheet": m.source_sheet, "row": m.source_row})
    for v in data["vet"]:
        if user.has(P.VET_READ):
            add(v.event_date, "disease", "veterinary", v.diagnosis or "Ветеринарная запись",
                f"{v.treatment or ''}{'; препарат: ' + v.medication if v.medication else ''}{'; курс ' + str(v.duration_days) + ' дн.' if v.duration_days else ''}; {v.veterinarian or ''}",
                {"category": DIAGNOSIS_CATEGORY_LABELS.get(v.diagnosis_category or "")}, {"sheet": v.source_sheet, "row": v.source_row})
        else:
            add(v.event_date, "disease", "veterinary", "Ветеринарное обращение", "Подробности доступны ветврачу, зоотехнику и руководителю")
    for e in data["vev"] + group_vaccinations(db, a, data):
        add(e.event_date, "vaccination" if e.event_type == "vaccination" else "vet_event", "veterinary", e.title,
            f"{e.product or ''}{' · группа ' + e.group.name if e.group else ''}", {"scope": e.scope})
    for r in data["rst"]:
        add(r.start_date, "restriction", "veterinary", "Ограничение на молоко", f"{r.medication}; до {_fmt(r.end_date)}; {r.created_by_name or ''}",
            {"status": r.status})
    for m in data["mov"]:
        add(m.event_date, "movement", "movement", "Перевод",
            f"{m.from_group.name if m.from_group else (m.from_group_raw or '—')} → {m.to_group.name if m.to_group else (m.to_group_raw or '—')}"
            + (f"; {m.reason}" if m.reason else ""), None, {"sheet": m.source_sheet, "row": m.source_row})
    for dp in data["dep"]:
        add(dp.event_date, "departure", "lifecycle", f"Выбытие: {S.DEPARTURE_LABELS.get(dp.departure_type or '', dp.departure_type_raw or '')}",
            f"{dp.reason or ''}{'; ' + dp.destination if dp.destination else ''}", None, {"sheet": dp.source_sheet, "row": dp.source_row})
    ev.sort(key=lambda x: (x["date"] or "0000"), reverse=True)
    return ev


def pedigree(db: Session, a: Animal) -> dict[str, Any]:
    def node(x: Animal | None, depth: int) -> dict | None:
        if x is None:
            return None
        mother = db.get(Animal, x.mother_id) if x.mother_id and depth < 3 else None
        return {
            "kind": "animal", "id": x.id, "name": x.name, "inzh": x.inzh, "inventory_number": x.inventory_number,
            "birth_date": S.d(x.birth_date), "breed": x.breed.name if x.breed else x.breed_raw,
            "status": x.status, "status_label": STATUS_LABELS.get(x.status),
            "mother": node(mother, depth + 1) if mother else ({"kind": "unknown", "ref": x.mother_ref_raw} if x.mother_ref_raw else None),
            "father": {"kind": "bull", "id": x.father.id, "name": x.father.display_name, "country": x.father.country}
            if x.father else ({"kind": "unknown", "ref": x.father_ref_raw} if x.father_ref_raw else None),
        }

    tree = node(a, 0)
    offspring = db.scalars(select(Animal).where(Animal.mother_id == a.id).order_by(Animal.birth_date)).all()
    # completeness over the 6 nearest ancestors (2 parents + 4 grandparents)
    known = 0
    for k in ("mother", "father"):
        p = tree.get(k) if tree else None
        if p and p.get("kind") in ("animal", "bull"):
            known += 1
            if p.get("kind") == "animal":
                known += sum(1 for kk in ("mother", "father") if (p.get(kk) or {}).get("kind") in ("animal", "bull"))
    # Inbreeding: only report what the data actually shows.
    note = "Родословная неполная — оценка инбридинга по имеющимся данным невозможна."
    risk = None
    m = tree.get("mother") if tree else None
    f = tree.get("father") if tree else None
    if m and m.get("kind") == "animal" and f and f.get("kind") == "bull":
        mf = m.get("father")
        if mf and mf.get("kind") == "bull" and mf.get("id") == f.get("id"):
            risk = "close"
            note = "Отец животного совпадает с отцом матери (тесный инбридинг) — требуется оценка зоотехника."
        elif mf and mf.get("kind") == "bull":
            note = "Общих предков в двух поколениях не обнаружено. Более глубокие поколения не учтены, поэтому это не гарантия отсутствия инбридинга."
    return {
        "tree": tree,
        "offspring": [S.animal_brief(x) for x in offspring],
        "completeness": {"known": known, "of": 6},
        "inbreeding": {"risk": risk, "note": note},
        "origin": {"type": a.origin_type, "label": S.ORIGIN_LABELS.get(a.origin_type or "", a.origin_raw), "country": a.origin_country,
                   "foreign_id": a.foreign_id, "arrival_date": S.d(a.arrival_date)},
    }


def productivity(db: Session, a: Animal) -> dict[str, Any]:
    data = load(db, a.id)
    rows = [S.milk(m) for m in data["milk"]]
    lacts: dict[Any, list] = {}
    for r in rows:
        lacts.setdefault(r["lactation_number"] or "—", []).append(r)
    summary = []
    for k, lst in lacts.items():
        valid = [x for x in lst if x["is_valid"] and x["milk_kg"] is not None]
        summary.append({
            "lactation": k, "tests": len(lst),
            "avg_milk": round(sum(x["milk_kg"] for x in valid) / len(valid), 1) if valid else None,
            "peak_milk": max((x["milk_kg"] for x in valid), default=None),
            "avg_fat": _avg([x["fat_pct"] for x in valid]), "avg_protein": _avg([x["protein_pct"] for x in valid]),
            "avg_scc": _avg([x["scc_thousand"] for x in valid], 0),
            "first": lst[0]["date"], "last": lst[-1]["date"],
        })
    return {"measurements": rows, "lactations": summary,
            "calvings": [{"date": S.d(c.event_date), "lactation_number": c.lactation_number} for c in data["calv"]],
            "note": "Показаны только фактические контрольные дойки. Пропуски не интерполируются; недопустимые значения отмечены и исключены из средних."}


def _avg(vals: list, nd: int = 2):
    v = [x for x in vals if x is not None]
    return round(sum(v) / len(v), nd) if v else None


def documents_summary(db: Session, a: Animal) -> dict:
    data = load(db, a.id)
    return {
        "origin": {"type": S.ORIGIN_LABELS.get(a.origin_type or "", a.origin_raw), "country": a.origin_country, "foreign_id": a.foreign_id,
                   "arrival_date": S.d(a.arrival_date)},
        "veterinary": {"records": len(data["vet"]), "last": S.d(data["vet"][-1].event_date) if data["vet"] else None,
                       "categories": sorted({DIAGNOSIS_CATEGORY_LABELS.get(v.diagnosis_category or "", "") for v in data["vet"] if v.diagnosis_category})},
        "history": {"inseminations": len(data["ins"]), "calvings": len(data["calv"]), "milk_tests": len(data["milk"]),
                    "movements": len(data["mov"]), "first_record": S.d(min([x.event_date for k in ("ins", "calv", "milk", "vet", "mov") for x in data[k] if x.event_date], default=None))},
        "ultrasounds": db.query(UltrasoundResult).filter(UltrasoundResult.animal_id == a.id).count(),
    }
