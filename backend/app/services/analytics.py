"""Herd-level analytics computed directly from the database (no decorative numbers)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, case, extract, func, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.etl.normalize import (
    CALVING_COURSE_LABELS,
    DIAGNOSIS_CATEGORY_LABELS,
    STATUS_LABELS,
)
from app.models import (
    Animal,
    Anomaly,
    AuditLog,
    Breed,
    Bull,
    Calf,
    Calving,
    Departure,
    GroupMovement,
    ImportJob,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    TechGroup,
    UltrasoundResult,
    VeterinaryRecord,
)
from app.services.serializers import DEPARTURE_LABELS


def _has_demo(db: Session) -> bool:
    from app.services.dataset import dataset_state

    return dataset_state(db)["has_demo"]


def data_as_of(db: Session) -> date:
    """Reference date of every dashboard metric ("as of").

    = the latest event date found in milk_measurements, calvings, inseminations and group_movements, capped at the farm's
    "today" (FARM_TIMEZONE). Historical or demo datasets end in the past, so "last 30 days" means the 30 days before the
    last recorded event, not before the wall-clock date. See docs/metrics.md.
    """
    vals = [db.scalar(select(func.max(m.event_date))) for m in (MilkMeasurement, Calving, Insemination, GroupMovement)]
    vals = [v for v in vals if v]
    return min(max(vals), farm_today()) if vals else farm_today()


def group_distribution(db: Session) -> list[dict]:
    rows = db.execute(select(TechGroup.id, TechGroup.name, TechGroup.category, TechGroup.sort_order, func.count(Animal.id))
                      .select_from(TechGroup).outerjoin(Animal, and_(Animal.current_group_id == TechGroup.id, Animal.status == "active"))
                      .group_by(TechGroup.id).order_by(TechGroup.sort_order)).all()
    out = [{"id": gid, "name": n, "category": c, "count": cnt} for gid, n, c, _s, cnt in rows]
    none = db.scalar(select(func.count(Animal.id)).where(Animal.status == "active", Animal.current_group_id.is_(None)))
    if none:
        out.append({"id": None, "name": "Без группы", "category": "other", "count": none})
    return out


def status_distribution(db: Session) -> list[dict]:
    rows = dict(db.execute(select(Animal.status, func.count()).group_by(Animal.status)).all())
    return [{"status": k, "label": v, "count": rows.get(k, 0)} for k, v in STATUS_LABELS.items()]


def monthly_productivity(db: Session, months: int | None = 24) -> list[dict]:
    """Monthly averages of control milkings (raw facts aggregated; not a model output).

    Source: milk_measurements with is_valid = true (values outside physiological ranges are excluded at import).
    avg_* = arithmetic mean per calendar month over all valid tests; ``tests`` = number of tests, ``cows`` = distinct animals.
    share_scc_over_200 = tests with scc_thousand > 200 / all valid tests of the month (tests without an SCC value stay in the
    denominator, so the share is a lower bound when SCC is missing). Control milking = one cow's daily yield on the test day,
    not the farm's total milk output.
    """
    m = MilkMeasurement
    q = select(func.date_trunc("month", m.event_date).label("mon"), func.avg(m.milk_kg), func.avg(m.fat_pct), func.avg(m.protein_pct),
               func.avg(m.scc_thousand), func.count(), func.count(func.distinct(m.animal_id)),
               func.sum(case((m.scc_thousand > 200, 1), else_=0))) \
        .where(m.is_valid.is_(True), m.event_date.is_not(None))
    if months:
        q = q.where(m.event_date >= data_as_of(db) - timedelta(days=31 * months))
    rows = db.execute(q.group_by("mon").order_by("mon")).all()
    return [{"month": r[0].date().isoformat()[:7], "avg_milk": _r(r[1], 1), "avg_fat": _r(r[2], 2), "avg_protein": _r(r[3], 2),
             "avg_scc": _r(r[4], 0), "tests": r[5], "cows": r[6], "share_scc_over_200": _r(100 * r[7] / r[5], 1) if r[5] else None} for r in rows]


def _r(v, nd):
    return round(float(v), nd) if v is not None else None


def dashboard(db: Session, months: int = 12) -> dict[str, Any]:
    """Main-screen KPIs. Every figure is a count/aggregate over database records (no model outputs here).

    Metric dictionary with sources, filters and caveats: docs/metrics.md. In short (status "active" = «В стаде»):
    - active            animals.status = 'active' (excludes departed/sold/culled/dead and merged duplicates)
    - dairy_cows        active females with at least one calving record (any date), whatever their current group
    - lactating / dry   active animals whose current technological group has category 'lactating' / 'dry'
    - heifers           active females without any calving, born ≥ 91 days before as_of (no birth date → not counted)
    - calves            active animals (any sex) born within 91 days before as_of
    - hospital          active animals whose current group code is 'HOSP'
    - recent_calvings   calvings with event_date in (as_of − 30 days, as_of]
    - dq_animals        distinct animals with at least one open data-quality finding (anomaly_records.status = 'open')
    - active_restrictions  milk_restrictions with status 'active' and no end date or end_date ≥ farm today
    """
    as_of = data_as_of(db)
    active = select(Animal).where(Animal.status == "active").subquery()
    total_active = db.scalar(select(func.count()).select_from(active))
    cows_with_calving = select(Calving.animal_id).where(Calving.animal_id.is_not(None)).distinct().subquery()
    cat = dict(db.execute(select(TechGroup.category, func.count(Animal.id)).join(Animal, Animal.current_group_id == TechGroup.id)
                          .where(Animal.status == "active").group_by(TechGroup.category)).all())
    dairy = db.scalar(select(func.count(Animal.id)).where(Animal.status == "active", Animal.sex == "F", Animal.id.in_(select(cows_with_calving))))
    heifers = db.scalar(select(func.count(Animal.id)).where(Animal.status == "active", Animal.sex == "F", Animal.id.not_in(select(cows_with_calving)),
                                                          Animal.birth_date <= as_of - timedelta(days=91)))
    calves = db.scalar(select(func.count(Animal.id)).where(Animal.status == "active", Animal.birth_date > as_of - timedelta(days=91)))
    hosp = db.scalar(select(func.count(Animal.id)).join(TechGroup, TechGroup.id == Animal.current_group_id)
                     .where(Animal.status == "active", TechGroup.code == "HOSP"))
    recent_calvings = db.scalar(select(func.count(Calving.id)).where(Calving.event_date > as_of - timedelta(days=30), Calving.event_date <= as_of))
    dq_animals = db.scalar(select(func.count(func.distinct(Anomaly.animal_id))).where(Anomaly.status == "open", Anomaly.animal_id.is_not(None)))
    dq_open = dict(db.execute(select(Anomaly.severity, func.count()).where(Anomaly.status == "open").group_by(Anomaly.severity)).all())
    dq_cat = dict(db.execute(select(Anomaly.category, func.count()).where(Anomaly.status == "open").group_by(Anomaly.category)).all())
    today = farm_today()
    restrictions = db.scalar(select(func.count(MilkRestriction.id)).where(MilkRestriction.status == "active",
                                                                           (MilkRestriction.end_date.is_(None)) | (MilkRestriction.end_date >= today)))
    # actionable alerts: grouped open anomalies (critical/high first) + operational signals
    alerts = []
    for code, sev, title, cnt in db.execute(select(Anomaly.code, Anomaly.severity, func.min(Anomaly.title), func.count())
                                            .where(Anomaly.status == "open").group_by(Anomaly.code, Anomaly.severity)).all():
        alerts.append({"kind": "anomaly", "code": code, "severity": sev, "title": title, "count": cnt, "href": f"/quality?code={code}"})
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    alerts.sort(key=lambda x: (order[x["severity"]], -x["count"]))
    if restrictions:
        alerts.insert(0, {"kind": "restriction", "severity": "high", "title": "Животные с действующим ограничением на молоко",
                          "count": restrictions, "href": "/milk-safety"})
    recent = []
    for c in db.scalars(select(Calving).where(Calving.animal_id.is_not(None)).order_by(Calving.event_date.desc()).limit(4)):
        a = db.get(Animal, c.animal_id)
        recent.append({"date": c.event_date.isoformat() if c.event_date else None, "type": "calving", "title": "Отёл",
                       "text": f"{a.name or '—'} · инв. {a.inventory_number} · {CALVING_COURSE_LABELS.get(c.course or '', '')}", "animal_id": a.id})
    for dp in db.scalars(select(Departure).where(Departure.animal_id.is_not(None)).order_by(Departure.event_date.desc()).limit(3)):
        a = db.get(Animal, dp.animal_id)
        recent.append({"date": dp.event_date.isoformat() if dp.event_date else None, "type": "departure", "title": DEPARTURE_LABELS.get(dp.departure_type or "", "Выбытие"),
                       "text": f"{a.name or '—'} · инв. {a.inventory_number} · {dp.reason or ''}", "animal_id": a.id})
    for mv in db.scalars(select(GroupMovement).join(TechGroup, TechGroup.id == GroupMovement.to_group_id).where(TechGroup.code == "HOSP", GroupMovement.animal_id.is_not(None))
                         .order_by(GroupMovement.event_date.desc()).limit(3)):
        a = db.get(Animal, mv.animal_id)
        recent.append({"date": mv.event_date.isoformat() if mv.event_date else None, "type": "movement", "title": "Перевод в госпиталь",
                       "text": f"{a.name or '—'} · инв. {a.inventory_number} · {mv.reason or ''}", "animal_id": a.id})
    recent.sort(key=lambda x: x["date"] or "", reverse=True)
    actions = [{"at": x.created_at.isoformat(), "user": x.username, "action": x.action, "entity": x.entity_type, "entity_id": x.entity_id}
               for x in db.scalars(select(AuditLog).where(AuditLog.action.not_in(["auth.login", "auth.refresh", "auth.logout"]))
                                   .order_by(AuditLog.created_at.desc()).limit(6))]
    last_import = db.scalars(select(ImportJob).where(ImportJob.status == "completed").order_by(ImportJob.finished_at.desc()).limit(1)).first()
    return {
        "as_of": as_of.isoformat(),
        "kpis": {"active": total_active, "dairy_cows": dairy, "heifers": heifers, "calves": calves, "hospital": hosp,
                 "recent_calvings": recent_calvings, "dq_animals": dq_animals, "active_restrictions": restrictions,
                 "lactating": cat.get("lactating", 0), "dry": cat.get("dry", 0)},
        "groups": group_distribution(db),
        "statuses": status_distribution(db),
        "productivity": monthly_productivity(db, months),
        "alerts": alerts[:10],
        "recent_events": recent[:8],
        "recent_actions": actions,
        "data_quality": {"by_severity": dq_open, "by_category": dq_cat, "open_total": sum(dq_open.values())},
        "dataset": {"is_demo": _has_demo(db), "last_import": last_import.filename if last_import else None,
                    "last_import_at": last_import.finished_at.isoformat() if last_import and last_import.finished_at else None},
    }


def herd_analytics(db: Session, year: int | None = None) -> dict[str, Any]:
    as_of = data_as_of(db)
    yr = extract("year", Insemination.event_date)
    # --- reproduction
    us_sub = select(UltrasoundResult.insemination_id, func.max(case((UltrasoundResult.result == "pregnant", 1), else_=0)).label("preg"),
                    func.max(case((UltrasoundResult.result.is_not(None), 1), else_=0)).label("has")).group_by(UltrasoundResult.insemination_id).subquery()
    q = select(yr.label("y"), func.count(Insemination.id), func.sum(us_sub.c.preg), func.sum(us_sub.c.has)) \
        .select_from(Insemination).outerjoin(us_sub, us_sub.c.insemination_id == Insemination.id) \
        .where(Insemination.event_date.is_not(None)).group_by("y").order_by("y")
    repro_by_year = [{"year": int(y), "inseminations": n, "pregnant": int(p or 0), "diagnosed": int(h or 0),
                      "conception_rate": round(100 * (p or 0) / h, 1) if h else None} for y, n, p, h in db.execute(q)]
    bq = select(Bull.id, Bull.name, Bull.code, func.count(Insemination.id), func.sum(us_sub.c.preg), func.sum(us_sub.c.has)) \
        .join(Insemination, Insemination.bull_id == Bull.id).outerjoin(us_sub, us_sub.c.insemination_id == Insemination.id)
    if year:
        bq = bq.where(yr == year)
    by_bull = [{"bull_id": bid, "bull": f"{n or ''} ({c})" if c and n else (n or c), "inseminations": cnt, "pregnant": int(p or 0),
                "conception_rate": round(100 * (p or 0) / h, 1) if h else None}
               for bid, n, c, cnt, p, h in db.execute(bq.group_by(Bull.id).order_by(func.count(Insemination.id).desc()))]
    tq = select(Insemination.technician, func.count(Insemination.id), func.sum(us_sub.c.preg), func.sum(us_sub.c.has)) \
        .outerjoin(us_sub, us_sub.c.insemination_id == Insemination.id).where(Insemination.technician.is_not(None))
    if year:
        tq = tq.where(yr == year)
    by_tech = [{"technician": t, "inseminations": cnt, "conception_rate": round(100 * (p or 0) / h, 1) if h else None}
               for t, cnt, p, h in db.execute(tq.group_by(Insemination.technician).order_by(func.count(Insemination.id).desc()))]
    # --- calvings
    cy = extract("year", Calving.event_date)
    cq = select(func.date_trunc("month", Calving.event_date).label("m"), func.count(Calving.id),
                func.sum(case((Calving.has_complications.is_(True), 1), else_=0)), func.sum(case((Calving.calf_count > 1, 1), else_=0))) \
        .where(Calving.event_date.is_not(None))
    if year:
        cq = cq.where(cy == year)
    calvings_monthly = [{"month": m.date().isoformat()[:7], "calvings": n, "complicated": int(c or 0), "twins": int(t or 0)}
                        for m, n, c, t in db.execute(cq.group_by("m").order_by("m"))]
    course = [{"course": k, "label": CALVING_COURSE_LABELS.get(k or "", "Не указан"), "count": n}
              for k, n in db.execute(select(Calving.course, func.count()).group_by(Calving.course))]
    calf_sex = [{"sex": s, "label": {"M": "Бычки", "F": "Тёлочки"}.get(s or "", "Не указан"), "count": n, "alive": int(alive or 0)}
                for s, n, alive in db.execute(select(Calf.sex, func.count(), func.sum(case((Calf.is_alive.is_(True), 1), else_=0))).group_by(Calf.sex))]
    # --- productivity by lactation number and DIM
    m = MilkMeasurement
    by_lact = [{"lactation": int(lact), "avg_milk": _r(a, 1), "avg_scc": _r(s, 0), "tests": n}
               for lact, a, s, n in db.execute(select(m.lactation_number, func.avg(m.milk_kg), func.avg(m.scc_thousand), func.count())
                                              .where(m.is_valid.is_(True), m.lactation_number.is_not(None), m.lactation_number <= 6)
                                              .group_by(m.lactation_number).order_by(m.lactation_number))]
    dim_bucket = (func.floor(m.days_in_milk / 30) * 30).label("b")
    curve = [{"dim": int(b), "avg_milk": _r(a, 1), "tests": n}
             for b, a, n in db.execute(select(dim_bucket, func.avg(m.milk_kg), func.count()).where(m.is_valid.is_(True), m.days_in_milk.is_not(None),
                                                                                                   m.days_in_milk <= 360).group_by("b").order_by("b"))]
    # --- veterinary
    vy = extract("year", VeterinaryRecord.event_date)
    vq = select(VeterinaryRecord.diagnosis_category, func.count()).where(VeterinaryRecord.diagnosis_category.is_not(None))
    if year:
        vq = vq.where(vy == year)
    vet_cat = [{"category": k, "label": DIAGNOSIS_CATEGORY_LABELS.get(k, k), "count": n} for k, n in db.execute(vq.group_by(VeterinaryRecord.diagnosis_category)
                                                                                                                .order_by(func.count().desc()))]
    tdq = select(VeterinaryRecord.diagnosis, func.count()).where(VeterinaryRecord.diagnosis.is_not(None))
    if year:
        tdq = tdq.where(vy == year)
    top_dx = [{"diagnosis": k, "count": n} for k, n in db.execute(tdq.group_by(VeterinaryRecord.diagnosis).order_by(func.count().desc()).limit(10))]
    vet_monthly = [{"month": mm.date().isoformat()[:7], "count": n} for mm, n in db.execute(
        select(func.date_trunc("month", VeterinaryRecord.event_date).label("m"), func.count()).where(VeterinaryRecord.event_date.is_not(None))
        .group_by("m").order_by("m"))]
    # --- departures
    dy = extract("year", Departure.event_date)
    dep_year = defaultdict(lambda: {"sold": 0, "culled": 0, "dead": 0, "other": 0})
    for y, t, n in db.execute(select(dy, Departure.departure_type, func.count()).where(Departure.event_date.is_not(None)).group_by(dy, Departure.departure_type)):
        dep_year[int(y)][t or "other"] += n
    dq = select(Departure.reason, func.count()).where(Departure.reason.is_not(None), Departure.departure_type.in_(["culled", "dead"]))
    if year:
        dq = dq.where(dy == year)
    reasons = [{"reason": r, "count": n} for r, n in db.execute(dq.group_by(Departure.reason).order_by(func.count().desc()).limit(10))]
    # --- herd structure
    breeds = [{"breed": b or "Не указана", "count": n} for b, n in db.execute(select(Breed.name, func.count(Animal.id)).select_from(Animal)
                                                                             .outerjoin(Breed, Breed.id == Animal.breed_id).where(Animal.status == "active").group_by(Breed.name))]
    age_bins = defaultdict(int)
    for (bd,) in db.execute(select(Animal.birth_date).where(Animal.status == "active", Animal.birth_date.is_not(None))):
        years = (as_of - bd).days / 365.25
        label = "< 1" if years < 1 else "1–2" if years < 2 else "2–3" if years < 3 else "3–5" if years < 5 else "5–7" if years < 7 else "7+"
        age_bins[label] += 1
    age = [{"bucket": k, "count": age_bins.get(k, 0)} for k in ["< 1", "1–2", "2–3", "3–5", "5–7", "7+"]]
    years = sorted({r["year"] for r in repro_by_year} | set(dep_year))
    return {
        "as_of": as_of.isoformat(), "year": year, "years": years,
        "groups": group_distribution(db), "statuses": status_distribution(db), "breeds": breeds, "age": age,
        "reproduction": {"by_year": repro_by_year, "by_bull": by_bull, "by_technician": by_tech},
        "calvings": {"monthly": calvings_monthly, "course": course, "calf_sex": calf_sex},
        "productivity": {"monthly": monthly_productivity(db, None), "by_lactation": by_lact, "lactation_curve": curve},
        "veterinary": {"by_category": vet_cat, "top_diagnoses": top_dx, "monthly": vet_monthly},
        "departures": {"by_year": [{"year": y, **v} for y, v in sorted(dep_year.items())], "reasons": reasons},
        "data_quality": {
            "by_category": dict(db.execute(select(Anomaly.category, func.count()).where(Anomaly.status == "open").group_by(Anomaly.category)).all()),
            "by_status": dict(db.execute(select(Anomaly.status, func.count()).group_by(Anomaly.status)).all()),
        },
        "notes": ["Коэффициент оплодотворяемости рассчитан только по осеменениям с внесённым результатом УЗИ.",
                  "Средние показатели молока исключают значения, признанные недопустимыми при импорте."],
    }
