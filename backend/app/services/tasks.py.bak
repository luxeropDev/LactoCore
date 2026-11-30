"""Operational tasks for today, computed from recorded facts.

Every task carries: animal, due date, reason (the concrete fact), rule (configurable, with its
source), responsible roles and the action that closes it. A task disappears when the closing
fact is recorded (e.g. an ultrasound result) or when a user marks it done/dismissed with a note.

Reproduction timings are *farm rules*, not universal veterinary truths: defaults are editable in
settings (``task_rules``) and are shown as "default — confirm with the farm's protocol" until a
manager saves them.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.core.permissions import P
from app.models import Animal, Anomaly, AppSetting, Calving, Insemination, MilkRestriction, TaskMark, TechGroup, UltrasoundResult, User
from app.services import serializers as S

DEFAULT_RULES = {
    "pregnancy_check_from_days": 28, "pregnancy_check_to_days": 35, "gestation_days": 280, "dry_off_before_calving_days": 60,
    "calving_soon_days": 14, "horizon_days": 7, "confirmed": False,
}
RULE_LABELS = {
    "pregnancy_check_from_days": "УЗИ после осеменения: с какого дня", "pregnancy_check_to_days": "УЗИ после осеменения: по какой день",
    "gestation_days": "Продолжительность стельности, дн.", "dry_off_before_calving_days": "Запуск (сухостой) за N дней до отёла",
    "calving_soon_days": "Предупреждать об отёле за N дней", "horizon_days": "Горизонт списка задач, дн.",
}
PRIORITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def rules(db: Session) -> dict[str, Any]:
    st = db.get(AppSetting, "task_rules")
    return {**DEFAULT_RULES, **(st.value if st and isinstance(st.value, dict) else {})}


def reference_date(db: Session) -> tuple[date, bool]:
    """Today; for a demo dataset that ends in the past the last data date is used (and flagged)."""
    from app.services.analytics import data_as_of
    from app.services.dataset import dataset_state

    today = farm_today()
    if dataset_state(db)["has_demo"]:
        return data_as_of(db), True
    return today, False


def pregnant_expected(db: Session, ref: date, gestation_days: int) -> list[tuple[Insemination, Animal, str | None, date]]:
    """Active cows with a confirmed pregnancy (latest pregnant insemination not followed by a calving) and the
    expected calving date = insemination + gestation. Shared by the task list and the AI assistant."""
    preg = db.execute(select(Insemination, Animal, TechGroup.category).join(Animal, Animal.id == Insemination.animal_id)
                      .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id)
                      .join(UltrasoundResult, and_(UltrasoundResult.insemination_id == Insemination.id, UltrasoundResult.result == "pregnant"))
                      .where(Animal.status == "active", Insemination.event_date > ref - timedelta(days=gestation_days + 30))).all()
    last_calv = dict(db.execute(select(Calving.animal_id, func.max(Calving.event_date)).group_by(Calving.animal_id)).all())
    seen: set[int] = set()
    out = []
    for ins, a, cat in sorted(preg, key=lambda x: x[0].event_date, reverse=True):
        if a.id in seen or (last_calv.get(a.id) and last_calv[a.id] >= ins.event_date):
            continue
        seen.add(a.id)
        out.append((ins, a, cat, ins.event_date + timedelta(days=gestation_days)))
    return out


def _task(key, kind, title, reason, rule, due, priority, roles, animal, action, source) -> dict:
    return {"key": key, "kind": kind, "title": title, "reason": reason, "rule": rule, "due_date": S.d(due), "priority": priority,
            "roles": roles, "animal": S.animal_brief(animal) if animal is not None else None, "action": action, "source": source}


def compute(db: Session, perms: set[str], user_id: int | None = None) -> dict[str, Any]:
    r = rules(db)
    ref, demo = reference_date(db)
    horizon = ref + timedelta(days=int(r["horizon_days"]))
    rule_src = "правило хозяйства" if r.get("confirmed") else "значение по умолчанию — подтвердите в настройках по регламенту хозяйства"
    tasks: list[dict] = []
    animals: dict[int, Animal] = {}

    def animal(aid: int) -> Animal | None:
        if aid not in animals:
            animals[aid] = db.get(Animal, aid)
        return animals[aid]

    # ------------------------------------------------------------------ milk safety (everyone who sees restrictions)
    # Milking happens today: restrictions are always evaluated against the real farm date, never the demo reference.
    today = farm_today()
    if P.RESTRICTIONS_READ.value in perms:
        for rs, a in db.execute(select(MilkRestriction, Animal).join(Animal, Animal.id == MilkRestriction.animal_id)
                                .where(MilkRestriction.status == "active", Animal.status == "active")):
            expired = rs.end_date is not None and rs.end_date < today
            if expired:
                tasks.append(_task(f"restriction_expired:{rs.id}", "milk_restriction_review", "Снять или продлить ограничение на молоко",
                                   f"Срок ограничения ({rs.medication}) истёк {rs.end_date:%d.%m.%Y}; до решения ветврача молоко не сдавать.",
                                   "Ограничение снимает только ветврач", rs.end_date, "high", ["vet"], a,
                                   {"label": "Открыть ограничения", "href": "/milk-safety"}, "milk_restrictions"))
            else:
                ends = f"до {rs.end_date:%d.%m.%Y}" if rs.end_date else "срок не подтверждён — до снятия ветврачом"
                tasks.append(_task(f"restriction:{rs.id}", "milk_restriction", "Не сдавать молоко в общий танк",
                                   f"{rs.medication}: {ends}.", "Действующее ограничение на молоко", today, "critical",
                                   ["vet", "operator", "zootech", "manager"], a, {"label": "Список на сегодня", "href": "/milk-safety/today"},
                                   "milk_restrictions"))

    # ------------------------------------------------------------------ reproduction
    if P.REPRO_READ.value in perms:
        f, t = int(r["pregnancy_check_from_days"]), int(r["pregnancy_check_to_days"])
        has_us = select(UltrasoundResult.insemination_id).where(UltrasoundResult.result.is_not(None))
        rows = db.execute(select(Insemination, Animal).join(Animal, Animal.id == Insemination.animal_id).where(
            Animal.status == "active", Insemination.event_date.is_not(None),
            Insemination.event_date <= horizon - timedelta(days=f), Insemination.event_date > ref - timedelta(days=90),
            ~Insemination.id.in_(has_us))).all()
        latest_ins = dict(db.execute(select(Insemination.animal_id, func.max(Insemination.event_date)).group_by(Insemination.animal_id)).all())
        for ins, a in rows:
            if latest_ins.get(a.id) and latest_ins[a.id] > ins.event_date:
                continue  # re-inseminated since — this service is superseded
            due_from, due_to = ins.event_date + timedelta(days=f), ins.event_date + timedelta(days=t)
            overdue = ref > due_to
            tasks.append(_task(f"us:{ins.id}", "pregnancy_check", "УЗИ на стельность" + (" (просрочено)" if overdue else ""),
                               f"Осеменение {ins.event_date:%d.%m.%Y}" + (f", бык {ins.bull.display_name}" if ins.bull else "") +
                               f"; окно диагностики {due_from:%d.%m}–{due_to:%d.%m}.", f"УЗИ через {f}–{t} дн. после осеменения ({rule_src})",
                               due_from, "high" if overdue else "medium", ["zootech", "vet"], a,
                               {"label": "Внести результат УЗИ", "href": f"/reproduction?q={a.inventory_number or ''}"}, "inseminations"))
        # pregnant cows: expected calving and dry-off
        gest, dry = int(r["gestation_days"]), int(r["dry_off_before_calving_days"])
        for ins, a, cat, exp in pregnant_expected(db, ref, gest):
            dry_on = exp - timedelta(days=dry)
            if ref - timedelta(days=10) <= exp <= ref + timedelta(days=int(r["calving_soon_days"])):
                tasks.append(_task(f"calving:{ins.id}", "expected_calving", "Ожидается отёл",
                                   f"Стельность подтверждена; осеменение {ins.event_date:%d.%m.%Y} → ожидаемый отёл {exp:%d.%m.%Y}.",
                                   f"Стельность {gest} дн. ({rule_src})", exp, "high" if exp <= ref + timedelta(days=3) else "medium",
                                   ["zootech", "operator"], a, {"label": "Зарегистрировать отёл", "href": "/calvings"}, "inseminations+ultrasound"))
            if cat == "lactating" and dry_on <= horizon:
                tasks.append(_task(f"dryoff:{ins.id}", "dry_off", "Перевести в сухостой (запуск)",
                                   f"Ожидаемый отёл {exp:%d.%m.%Y}; запуск по правилу — {dry_on:%d.%m.%Y}. Сейчас в дойной группе.",
                                   f"Запуск за {dry} дн. до отёла ({rule_src})", dry_on, "high" if dry_on < ref else "medium",
                                   ["zootech"], a, {"label": "Оформить перевод", "href": "/movements"}, "inseminations+ultrasound+groups"))

    # ------------------------------------------------------------------ ML findings and quality
    if P.QUALITY_READ.value in perms:
        q = select(Anomaly).where(Anomaly.status.in_(["open", "reviewed"]), Anomaly.animal_id.is_not(None))
        cats = []
        if P.VET_READ.value in perms:
            cats.append(Anomaly.code.in_(["ML_UDDER_RISK", "ML_MILK_ANOMALY"]))
        cats.append(Anomaly.severity == "critical")
        if user_id:
            cats.append(Anomaly.assigned_to_id == user_id)
        for an in db.scalars(q.where(or_(*cats)).order_by(Anomaly.detected_at.desc()).limit(200)):
            a = animal(an.animal_id)
            if a is None or (a.status != "active" and an.category == "ml"):
                continue
            is_ml = an.category == "ml"
            tasks.append(_task(f"anomaly:{an.id}", "ml_review" if is_ml else "quality_review",
                               ("Осмотр по сигналу модели" if an.code == "ML_UDDER_RISK" else an.title),
                               an.description[:300], "ML-находка — требует решения специалиста" if is_ml else f"Правило качества данных {an.code}",
                               an.detected_at.date() if an.detected_at else ref, "high" if is_ml and an.code == "ML_UDDER_RISK" else an.severity,
                               ["vet"] if is_ml else ["zootech", "manager"], a,
                               {"label": "Открыть в Центре качества", "href": f"/quality?code={an.code}&animal_id={an.animal_id}"}, "anomaly_records"))

    marks = {m.task_key: m for m in db.scalars(select(TaskMark).where(TaskMark.task_key.in_([t["key"] for t in tasks])))} if tasks else {}
    visible = [t for t in tasks if t["key"] not in marks]
    visible.sort(key=lambda t: (PRIORITY.get(t["priority"], 9), t["due_date"] or "", t["kind"]))
    by_kind: dict[str, int] = {}
    for t in visible:
        by_kind[t["kind"]] = by_kind.get(t["kind"], 0) + 1
    return {"reference_date": ref.isoformat(), "is_demo_reference": demo, "horizon": horizon.isoformat(), "items": visible,
            "total": len(visible), "by_kind": by_kind, "done_today": len(marks), "rules": r, "rule_labels": RULE_LABELS}


def mark(db: Session, key: str, status: str, note: str | None, user: User | None) -> TaskMark:
    m = TaskMark(task_key=key, status=status, note=note, user_id=getattr(user, "id", None), user_name=getattr(user, "full_name", None))
    db.add(m)
    db.flush()
    return m
