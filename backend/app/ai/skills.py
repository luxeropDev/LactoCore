"""Skill handlers: the analytical query planner.

Each handler receives a *frame* (skill + resolved entities + context) and plans one or more
validated queries — typed ``QueryPlan`` objects over the allowlisted datasets, calls into the
legacy read-only catalogue for specialised queries, existing services (passport, genealogy,
tasks) or the ML adapter — then fills a ``Reply`` with facts for the composer.
Handlers never write SQL and never modify data.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.ai import ml_adapter
from app.ai.datasets import DATASETS, VET_CATEGORIES, QCtx
from app.ai.entity_resolver import Candidate
from app.ai.query_executor import QueryResult, execute
from app.ai.query_plan import Filter, MetricFilter, PlanPeriod, QueryPlan, Sort, Subject
from app.ai.response_composer import (
    Evidence,
    Phrases,
    Reply,
    change_pct,
    change_phrase,
    corr_strength,
    count_phrase,
    delta_phrase,
    metric_card,
    table,
)
from app.ai.temporal import Period, rolling
from app.ai.text import fmt_num, fmt_pct, plural
from app.core.deps import CurrentUser
from app.core.permissions import P


@dataclass
class Frame:
    skill: str
    period: Period | None = None
    group: str | None = None
    subject: dict | None = None           # from context: {"ids": [...]} | {"filters": [...]}, "label"
    animal: dict | None = None            # {"id", "label"}
    animal_refs: list[str] = field(default_factory=list)
    limit: int | None = None
    dimension: str | None = None
    metrics: list[str] = field(default_factory=list)
    compare_previous: bool = False
    direction: str | None = None
    relative: str | None = None
    threshold: int | None = None
    percent: int | None = None
    status: str | None = None
    lactation: int | None = None
    diagnosis_category: str | None = None
    concepts: set[str] = field(default_factory=set)
    legacy: tuple[str, dict] | None = None
    detail: bool = False
    from_context: list[str] = field(default_factory=list)


@dataclass
class Env:
    db: Session
    user: CurrentUser
    question: str
    qctx: QCtx
    ph: Phrases
    demo: bool
    origin: str
    length: str = "normal"
    _states: dict | None = None

    def states(self) -> dict[str, ml_adapter.ModelState]:
        if self._states is None:
            self._states = ml_adapter.model_states(self.db, self.qctx.as_of)
        return self._states

    @property
    def ref_label(self) -> str:
        return f"{self.qctx.ref:%d.%m.%Y}" + (" (последняя дата демо-данных)" if self.demo else "")


class Forbidden(Exception):
    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


# ------------------------------------------------------------------------------------------------ helpers

def pp(p: Period) -> PlanPeriod:
    return PlanPeriod(start=p.start, end=p.end, label=p.label[:120])


def period_or(env: Env, f: Frame, days: int) -> Period:
    if f.period and not f.period.future:
        return f.period
    a = min(env.qctx.as_of, env.qctx.ref)
    return rolling(a, days, lagging=a < env.qctx.ref)


def need(env: Env, perm: P, what: str) -> None:
    if not env.user.has(perm):
        raise Forbidden(what)


def subject_of(f: Frame) -> Subject | None:
    if not f.subject:
        return None
    if f.subject.get("ids") is not None:
        return Subject(animal_ids=f.subject["ids"], label=f.subject.get("label", ""))
    return Subject(animal_filters=[Filter(**x) for x in f.subject.get("filters", [])], label=f.subject.get("label", ""))


def run(env: Env, reply: Reply, plan: QueryPlan) -> QueryResult:
    res = execute(env.db, env.user, plan, env.qctx)
    reply.plans.append(plan.short())
    reply.sql.append(res.sql)
    reply.tables_used.update(res.tables)
    reply.dataset = reply.dataset or plan.dataset
    return res


def group_filter(f: Frame) -> list[Filter]:
    return [Filter(field="group", op="eq", value=f.group)] if f.group else []


def scope_label(f: Frame) -> str:
    bits = []
    if f.subject:
        bits.append(f.subject.get("label") or "выбранные животные")
    if f.group:
        bits.append(f"группа «{f.group}»")
    return ", ".join(bits)


def catalog(env: Env, reply: Reply, name: str, params: dict | None = None, as_main: bool = True) -> dict:
    """Run a legacy catalogue intent (read-only, RBAC-checked) and fold it into the reply."""
    from app.ai.service import run_intent

    res = run_intent(env.db, env.user, name, params or {})
    if res["status"] == "forbidden":
        raise Forbidden(res.get("intent_description") or name)
    if as_main:
        reply.legacy = res
        reply.basis = {"data": "fact", "rule": "rule", "ml": "ml"}.get(res.get("basis"), "fact")
        reply.methodology = res.get("methodology")
        reply.links += res.get("links") or []
        if res.get("sql"):
            reply.sql.append(res["sql"])
        reply.tables_used.update(res.get("tables") or [])
        reply.plans.append({"catalog_intent": name, "params": res.get("params")})
        if res["status"] != "ok":
            reply.status = res["status"]
            reply.headline = res["answer"]
            return res
        rows = res.get("rows") or []
        reply.headline = res["answer"]
        if rows:
            reply.tables.append(table(res.get("title") or name, res.get("columns") or [], rows, len(rows), res.get("truncated"),
                                      reply.basis))
            if res.get("chart") and 1 < len(rows) <= 20:
                c = res["chart"]
                reply.charts.append({"kind": "bar", "title": res.get("title"), "x": c["x"],
                                     "series": [{"key": c["y"], "label": next((x["label"] for x in res["columns"] if x["key"] == c["y"]), c["y"])}],
                                     "data": rows})
        reply.caveats += [n for n in (res.get("notes") or []) if not n.startswith("Данные актуальны")]
        reply.period_label = res.get("period")
    return res


def legacy_params(f: Frame, intent: str) -> dict:
    """Parameters for a catalogue intent: the rule parser's own parse if it matched this intent, else from the frame."""
    if f.legacy and f.legacy[0] == intent:
        return dict(f.legacy[1])
    p: dict[str, Any] = {}
    if f.period and not f.period.future:
        if f.period.unit == "year":
            p["year"] = f.period.start.year
        else:
            p["days"] = max(1, min(f.period.days, 3650))
    return p


def _num(v):
    return v if isinstance(v, (int, float)) else None


# ------------------------------------------------------------------------------------------------ herd

COW_WORD = ("коров",)


def h_herd_count(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ANIMALS_READ, "реестр животных")
    if "quarantine" in f.concepts:
        return _quarantine(env, f, r)
    if ("статус" in env.question.lower() or f.status in ("departed", "all")) and not f.group and "treatment" not in f.concepts:
        res = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], dimensions=["status"], subject=subject_of(f)))
        total = sum(x["animals"] for x in res.rows)
        active = next((x["animals"] for x in res.rows if x["status"] == "active"), 0)
        from app.ai.datasets import STATUS
        rows = [{"status": STATUS.get(x["status"], x["status"]), "animals": x["animals"]} for x in res.rows]
        r.headline = (f"В реестре {count_phrase(total, 'животное', 'животных', 'животных')}, из них в стаде — {fmt_num(active, 0)}, "
                      f"выбыло — {fmt_num(total - active, 0)}.")
        r.tables.append(table("Животные по статусам", [{"key": "status", "label": "Статус"}, {"key": "animals", "label": "Животных"}], rows))
        r.evidence.append(Evidence("Животных в стаде", fmt_num(active, 0), "fact", source="animals"))
        r.basis = "fact"
        r.subject = {"filters": [{"field": "status", "op": "eq", "value": "active"}], "label": "животные в стаде"}
        return
    status = None if f.status == "all" else ("departed" if f.status == "departed" else "active")
    filters = group_filter(f)
    if status == "active":
        filters.append(Filter(field="status", op="eq", value="active"))
    elif status == "departed":
        filters.append(Filter(field="status", op="in", value=["sold", "culled", "dead"]))
    res = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], filters=filters, subject=subject_of(f)))
    total = res.rows[0]["animals"] if res.rows else 0
    scope = scope_label(f)
    where = f" ({scope})" if scope else ""
    status_txt = {"active": "в стаде", "departed": "выбывших", None: "в реестре (включая выбывших)"}[status]
    r.basis = "fact"
    r.evidence.append(Evidence(f"Животных {status_txt}{where}", fmt_num(total, 0), "fact", source="animals", n=total))
    cows_asked = any(w in env.question.lower() for w in COW_WORD) and not f.group and status == "active" and not f.subject
    if not f.group and not f.subject and status == "active":
        dist = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], dimensions=["group"], filters=filters, limit=30))
        rows = [x for x in dist.rows if x["animals"]]
        r.tables.append(table("По технологическим группам", [{"key": "group", "label": "Группа"}, {"key": "animals", "label": "Голов"}], rows))
        r.charts.append({"kind": "bar", "title": "Поголовье по группам", "x": "group", "series": [{"key": "animals", "label": "Голов"}], "data": rows})
        cows = run(env, r, QueryPlan(dataset="animals", metrics=["animals"],
                                     filters=filters + [Filter(field="group_category", op="in", value=["lactating", "dry", "hospital"])]))
        n_cows = cows.rows[0]["animals"] if cows.rows else 0
        lead = env.ph.pick("herd", ["Сейчас в стаде", "На ферме зарегистрировано", "По реестру в стаде"])
        r.headline = f"{lead} **{count_phrase(total, 'животное', 'животных', 'животных')}** (на {env.ref_label})."
        r.findings.append(f"Из них коров дойных и сухостойных групп (включая госпиталь) — **{fmt_num(n_cows, 0)}**, остальное — "
                          f"молодняк, тёлки и нетели ({fmt_num(total - n_cows, 0)}).")
        if cows_asked:
            r.headline = f"Коров в дойных и сухостойных группах — **{fmt_num(n_cows, 0)}**; всего в стаде {count_phrase(total, 'животное', 'животных', 'животных')}."
            r.findings = ["Коровами считаются животные дойных групп, сухостоя и госпиталя; молодняк, тёлки и нетели учтены отдельно."]
        big = sorted(rows, key=lambda x: -x["animals"])[:3]
        if big:
            r.findings.append("Крупнейшие группы: " + ", ".join(f"{x['group']} — {x['animals']}" for x in big) + ".")
        r.evidence.append(Evidence("Коров (дойные, сухостой, госпиталь)", fmt_num(n_cows, 0), "fact", source="animals, technological_groups"))
        r.metrics += [metric_card("В стаде", total, "", 0, basis="fact"), metric_card("Коров", n_cows, "", 0, basis="fact")]
    else:
        r.headline = f"{'Животных' if not cows_asked else 'Коров'} {status_txt}{where}: **{fmt_num(total, 0)}**."
    r.subject = {"filters": [x.model_dump(mode="json") for x in filters], "label": ("животные " + status_txt + where).strip()} \
        if not f.subject else f.subject
    r.group = f.group
    r.followups += ["А сколько из них на лечении?", "Какая продуктивность у них за последние 30 дней?"]


def _quarantine(env: Env, f: Frame, r: Reply) -> None:
    res = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], dimensions=["group"],
                                filters=[Filter(field="status", op="eq", value="active"), Filter(field="group", op="in", value=["Госпиталь", "Профилакторий"])]))
    r.status = "ok"
    r.basis = "fact"
    r.headline = ("В данных учёта LactoCore **нет признака «карантин»** — ни отдельной группы, ни статуса, поэтому точное число животных "
                  "на карантине я назвать не могу.")
    parts = [f"{x['group']} — {x['animals']}" for x in res.rows]
    r.findings.append("Ближайшие доступные сведения: животные в изолированных технологических группах: " + (", ".join(parts) or "нет") +
                      ". Это группы, а не подтверждённый карантин.")
    r.caveats.append("Если карантин на ферме ведётся, его можно отражать переводом в отдельную группу — тогда ассистент сможет его считать.")
    r.followups += ["Какие животные на лечении?", "Сколько животных в каждой группе?"]


def h_herd_list(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ANIMALS_READ, "реестр животных")
    filters = group_filter(f) + [Filter(field="status", op="eq", value="active")]
    limit = min(f.limit or 50, 200)
    res = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], dimensions=["animal"], filters=filters, subject=subject_of(f),
                                sort=[Sort(key="inventory_number", direction="asc")], limit=limit))
    cnt = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], filters=filters, subject=subject_of(f)))
    total = cnt.rows[0]["animals"] if cnt.rows else 0
    scope = scope_label(f) or "в стаде"
    r.basis = "fact"
    r.headline = f"Животных ({scope}): **{fmt_num(total, 0)}**." + (f" Показаны первые {len(res.rows)}." if total > len(res.rows) else "")
    rows = [{k: v for k, v in x.items() if k != "animals"} for x in res.rows]
    r.tables.append(table(f"Животные: {scope}", [c for c in res.columns if c["key"] != "animals"], rows, total, res.truncated, "fact"))
    r.subject = {"filters": [x.model_dump(mode="json") for x in filters], "label": f"животные: {scope}"} if not f.subject else f.subject
    r.group = f.group
    r.followups += ["Какой средний удой у них?", "Сколько из них на лечении?"]


def h_group_distribution(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ANIMALS_READ, "реестр животных")
    res = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], dimensions=["group"], filters=[Filter(field="status", op="eq", value="active")],
                                limit=30))
    rows = res.rows
    total = sum(x["animals"] for x in rows)
    r.basis = "fact"
    top = max(rows, key=lambda x: x["animals"]) if rows else None
    r.headline = f"В стаде {count_phrase(total, 'животное', 'животных', 'животных')} в {len([x for x in rows if x['animals']])} группах."
    if top:
        r.findings.append(f"Самая крупная группа — {top['group']} ({top['animals']} гол., {fmt_pct(100 * top['animals'] / total if total else 0)}).")
    empty = [x["group"] for x in rows if not x["animals"]]
    if empty:
        r.findings.append("Пустые группы: " + ", ".join(empty) + ".")
    r.tables.append(table("Поголовье по группам", [{"key": "group", "label": "Группа"}, {"key": "animals", "label": "Голов"}], rows, basis="fact"))
    r.charts.append({"kind": "bar", "title": "Поголовье по группам", "x": "group", "series": [{"key": "animals", "label": "Голов"}],
                     "data": [x for x in rows if x["animals"]]})
    r.followups += ["Какая группа наиболее продуктивна?", "Сравни продуктивность групп за 30 дней"]


# ------------------------------------------------------------------------------------------------ milk

MILK_NOTE = ("Удой в LactoCore — данные контрольных доек (суточный удой коровы в день контроля, обычно раз в месяц), "
             "а не весь надой фермы за период.")


def _milk_filters(f: Frame) -> list[Filter]:
    fl = group_filter(f)
    if f.lactation:
        fl.append(Filter(field="lactation", op="eq", value=f.lactation))
    return fl


def _last_control_date(env: Env, f: Frame, r: Reply) -> date | None:
    res = run(env, r, QueryPlan(dataset="milk", metrics=["tests"], dimensions=["day"], filters=_milk_filters(f), subject=subject_of(f),
                                period=PlanPeriod(start=env.qctx.ref - timedelta(days=400), end=env.qctx.ref, label="последние данные"),
                                sort=[Sort(key="day", direction="desc")], limit=1))
    return date.fromisoformat(res.rows[0]["day"]) if res.rows else None


def h_milk_summary(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 30)
    metrics = ["avg_milk", "total_milk", "animals", "tests", "avg_fat", "avg_protein", "avg_scc"]
    plan = QueryPlan(dataset="milk", metrics=metrics, filters=_milk_filters(f), subject=subject_of(f), period=pp(per),
                     comparison="previous_period" if f.compare_previous or per.days >= 7 else "none")
    res = run(env, r, plan)
    row = res.rows[0] if res.rows else {}
    scope = scope_label(f)
    scope_txt = f" ({scope})" if scope else ""
    r.basis = "calc"
    r.period_label = per.label
    if not row.get("tests"):
        last = _last_control_date(env, f, r)
        if per.days <= 3 and last:
            r.findings.append(f"За период «{per.label}» контрольных доек{scope_txt} нет. Ближайшая контрольная дойка — {last:%d.%m.%Y}; "
                              "показываю её.")
            per = Period(last, last, f"контрольная дойка {last:%d.%m.%Y}", "day")
            res = run(env, r, QueryPlan(dataset="milk", metrics=metrics, filters=_milk_filters(f), subject=subject_of(f), period=pp(per)))
            row = res.rows[0] if res.rows else {}
            r.period_label = per.label
        else:
            r.status = "no_data"
            r.headline = (f"За период «{per.label}»{scope_txt} контрольных доек нет — рассчитать удой нельзя."
                          + (f" Последняя контрольная дойка: {last:%d.%m.%Y}." if last else " Данных о контрольных дойках нет."))
            r.followups += ["Покажи динамику удоя за полгода"]
            return
    prev = (res.previous or [{}])[0] if res.previous else {}
    avg, total, n, tests = row.get("avg_milk"), row.get("total_milk"), row.get("animals"), row.get("tests")
    lead = env.ph.pick("milk", ["Средний суточный удой", "Средний удой на корову в день контроля", "Средняя продуктивность"])
    r.headline = (f"{lead}{scope_txt} за {per.label}: **{fmt_num(avg)} кг** "
                  f"({count_phrase(n, 'корова', 'коровы', 'коров')}, {count_phrase(tests, 'контрольная дойка', 'контрольные дойки', 'контрольных доек')}).")
    r.findings.append(f"Сумма удоев в дни контроля — {fmt_num(total)} кг. {MILK_NOTE}")
    if prev.get("tests"):
        r.findings.append(f"По сравнению с предыдущим периодом ({res.previous_period.label}, {fmt_num(prev['avg_milk'])} кг) средний удой "
                          + change_phrase(avg, prev.get("avg_milk"), "кг") + ".")
        r.evidence.append(Evidence("Средний удой, предыдущий период", f"{fmt_num(prev['avg_milk'])} кг", "calc", res.previous_period.label,
                                   prev.get("tests"), "milk_measurements"))
    r.evidence.append(Evidence("Средний удой", f"{fmt_num(avg)} кг", "calc", per.label, tests, "milk_measurements"))
    r.metrics += [metric_card("Средний удой", avg, "кг", 1, _num(prev.get("avg_milk")), higher_is_better=True),
                  metric_card("Коров с контролем", n, "", 0, _num(prev.get("animals"))),
                  metric_card("Жир", row.get("avg_fat"), "%", 2, _num(prev.get("avg_fat")), higher_is_better=True),
                  metric_card("Белок", row.get("avg_protein"), "%", 2, _num(prev.get("avg_protein")), higher_is_better=True),
                  metric_card("СОМК", row.get("avg_scc"), "тыс./мл", 0, _num(prev.get("avg_scc")), higher_is_better=False)]
    if tests and tests < 20:
        r.caveats.append(f"Выборка мала ({count_phrase(tests, 'контрольная дойка', 'контрольные дойки', 'контрольных доек')}) — значение неустойчиво.")
    r.methodology = DATASETS["milk"].methodology
    r.followups += ["Сравни с предыдущим месяцем", "Покажи по группам", "Покажи динамику по неделям"]


def h_milk_trend(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 180)
    dim = f.dimension if f.dimension in ("day", "week", "month") else ("day" if per.days <= 21 else "week" if per.days <= 120 else "month")
    res = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "animals", "tests"], dimensions=[dim], filters=_milk_filters(f),
                                subject=subject_of(f), period=pp(per), limit=200))
    summ = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests", "animals"], filters=_milk_filters(f), subject=subject_of(f),
                                 period=pp(per), comparison="previous_period"))
    rows = res.rows
    r.basis = "calc"
    r.period_label = per.label
    scope = scope_label(f)
    if not rows:
        r.status = "no_data"
        r.headline = f"За {per.label} контрольных доек{(' (' + scope + ')') if scope else ''} нет."
        return
    cur = summ.rows[0] if summ.rows else {}
    prev = (summ.previous or [{}])[0]
    unit_word = {"day": "дням", "week": "неделям", "month": "месяцам"}[dim]
    r.headline = (f"Средний удой{(' (' + scope + ')') if scope else ''} за {per.label}: **{fmt_num(cur.get('avg_milk'))} кг** "
                  f"по {count_phrase(cur.get('tests') or 0, 'контрольной дойке', 'контрольным дойкам', 'контрольным дойкам')}.")
    if prev.get("tests"):
        r.headline += f" К предыдущему периоду такой же длины ({fmt_num(prev.get('avg_milk'))} кг) — " + change_phrase(cur.get("avg_milk"), prev.get("avg_milk"), "кг") + "."
        r.evidence.append(Evidence("Средний удой, предыдущий период", f"{fmt_num(prev.get('avg_milk'))} кг", "calc", summ.previous_period.label,
                                   prev.get("tests"), "milk_measurements"))
    solid = [x for x in rows if (x.get("tests") or 0) >= 10]
    if len(solid) >= 2:
        first, last = solid[0], solid[-1]
        hi, lo = max(solid, key=lambda x: x["avg_milk"]), min(solid, key=lambda x: x["avg_milk"])
        r.findings.append(f"По {unit_word}: от {fmt_num(first['avg_milk'])} кг ({_fmt_bucket(first[dim], dim)}) до {fmt_num(last['avg_milk'])} кг "
                          f"({_fmt_bucket(last[dim], dim)}); максимум {fmt_num(hi['avg_milk'])} кг ({_fmt_bucket(hi[dim], dim)}), "
                          f"минимум {fmt_num(lo['avg_milk'])} кг ({_fmt_bucket(lo[dim], dim)}).")
    thin = len(rows) - len(solid)
    if thin:
        r.caveats.append(f"{thin} из {len(rows)} интервалов содержат меньше 10 контрольных доек — их средние неустойчивы "
                         "(контроль проводится не каждый день).")
    r.caveats.append(MILK_NOTE)
    r.evidence.append(Evidence("Средний удой", f"{fmt_num(cur.get('avg_milk'))} кг", "calc", per.label, cur.get("tests"), "milk_measurements"))
    r.charts.append({"kind": "line", "title": f"Средний удой по {unit_word}", "x": dim, "x_type": "date",
                     "series": [{"key": "avg_milk", "label": "Средний удой, кг"}], "data": rows})
    r.tables.append(table(f"Средний удой по {unit_word}", res.columns, rows, len(rows), res.truncated))
    r.metrics.append(metric_card("Средний удой", cur.get("avg_milk"), "кг", 1, _num(prev.get("avg_milk")), higher_is_better=True))
    r.methodology = DATASETS["milk"].methodology
    r.followups += ["Почему изменилась продуктивность?", "Сравни группы по удою"]


def _fmt_bucket(v: str, dim: str) -> str:
    try:
        d = date.fromisoformat(v)
    except (TypeError, ValueError):
        return str(v)
    from app.ai.temporal import MONTH_NAMES
    if dim == "month":
        return f"{MONTH_NAMES[d.month]} {d.year}"
    if dim == "week":
        return f"неделя с {d:%d.%m}"
    return f"{d:%d.%m}"


def h_milk_compare(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 30)
    metrics = ["avg_milk", "avg_fat", "avg_protein", "avg_scc", "high_scc_share", "animals", "tests", "avg_dim"]
    res = run(env, r, QueryPlan(dataset="milk", metrics=metrics, filters=_milk_filters(f), subject=subject_of(f), period=pp(per),
                                comparison="previous_period"))
    cur = res.rows[0] if res.rows else {}
    prev = (res.previous or [{}])[0]
    r.basis = "calc"
    r.period_label = f"{per.label} vs {res.previous_period.label if res.previous_period else '—'}"
    if not cur.get("tests") or not prev.get("tests"):
        r.status = "no_data"
        r.headline = (f"Сравнить нельзя: нет контрольных доек за {'текущий' if not cur.get('tests') else 'предыдущий'} период "
                      f"({per.label if not cur.get('tests') else res.previous_period.label}).")
        return
    spec = DATASETS["milk"].metrics
    rows = []
    for m in metrics:
        c, p = cur.get(m), prev.get(m)
        rows.append({"metric": spec[m].label + (f", {spec[m].unit}" if spec[m].unit else ""), "current": c, "previous": p,
                     "change": round(c - p, 2) if _num(c) is not None and _num(p) is not None else None, "change_pct": change_pct(c, p)})
    r.headline = (f"Средний удой за {per.label}: **{fmt_num(cur['avg_milk'])} кг** против {fmt_num(prev['avg_milk'])} кг "
                  f"за {res.previous_period.label} — {change_phrase(cur['avg_milk'], prev['avg_milk'], 'кг')}.")
    if per.partial:
        r.caveats.append("Текущий период неполный — сравниваются средние значения, суммы несопоставимы.")
    worse, better = [], []
    for m in ("avg_fat", "avg_protein", "avg_scc", "high_scc_share"):
        c, p = cur.get(m), prev.get(m)
        pct = change_pct(c, p)
        if pct is None or abs(pct) < 2:
            continue
        good = (c > p) == bool(spec[m].higher_is_better)
        (better if good else worse).append(f"{spec[m].label}: {delta_phrase(c, p, spec[m].unit, spec[m].digits)}")
    if worse:
        r.findings.append("Ухудшились: " + "; ".join(worse) + ".")
    if better:
        r.findings.append("Улучшились: " + "; ".join(better) + ".")
    if cur.get("avg_dim") and prev.get("avg_dim") and abs(cur["avg_dim"] - prev["avg_dim"]) >= 10:
        r.findings.append(f"Средние дни лактации сместились с {fmt_num(prev['avg_dim'], 0)} до {fmt_num(cur['avg_dim'], 0)} — удой естественно "
                          "меняется по кривой лактации, это нужно учитывать при оценке.")
    by_group = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests"], dimensions=["group"], filters=_milk_filters(f),
                                     subject=subject_of(f), period=pp(per), comparison="previous_period", limit=30))
    pmap = {x["group"]: x for x in by_group.previous or []}
    changes = [(x["group"], x["avg_milk"], pmap[x["group"]]["avg_milk"]) for x in by_group.rows
               if x["group"] in pmap and (x.get("tests") or 0) >= 5 and (pmap[x["group"]].get("tests") or 0) >= 5]
    down = [g for g, c, p in changes if c < p]
    if changes:
        r.findings.append(f"Снижение среднего удоя — в {len(down)} из {len(changes)} групп с достаточной выборкой (≥ 5 контролей)"
                          + (f": {', '.join(down)}." if down else "."))
    r.tables.append(table("Показатели: текущий и предыдущий период",
                          [{"key": "metric", "label": "Показатель"}, {"key": "current", "label": per.label[:40]},
                           {"key": "previous", "label": res.previous_period.label[:40]}, {"key": "change", "label": "Изменение"},
                           {"key": "change_pct", "label": "Изменение, %"}], rows))
    r.metrics += [metric_card("Средний удой", cur["avg_milk"], "кг", 1, prev["avg_milk"], higher_is_better=True),
                  metric_card("СОМК", cur.get("avg_scc"), "тыс./мл", 0, _num(prev.get("avg_scc")), higher_is_better=False),
                  metric_card("Коров с контролем", cur.get("animals"), "", 0, _num(prev.get("animals")))]
    r.evidence += [Evidence("Средний удой", f"{fmt_num(cur['avg_milk'])} кг", "calc", per.label, cur.get("tests"), "milk_measurements",
                            f"{fmt_num(prev['avg_milk'])} кг за {res.previous_period.label}")]
    r.caveats.append(MILK_NOTE)
    r.methodology = DATASETS["milk"].methodology + " Предыдущий период — той же длины непосредственно перед текущим (для календарного месяца — предыдущий месяц)."
    r.followups += ["Почему снизился удой?", "Какие группы просели сильнее?"]


def h_milk_by_dimension(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    if f.legacy and f.legacy[0] == "milk_by_lactation" and f.legacy[1].get("lactation"):
        catalog(env, r, "milk_by_lactation", legacy_params(f, "milk_by_lactation"))
        return
    dim = f.dimension if f.dimension in ("group", "breed", "lactation") else "group"
    per = period_or(env, f, 30)
    filters = _milk_filters(f) + ([Filter(field="animal_status", op="eq", value="active")] if dim == "group" else [])
    res = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "avg_fat", "avg_protein", "avg_scc", "animals", "tests"], dimensions=[dim],
                                filters=filters, subject=subject_of(f), period=pp(per), comparison="previous_period" if f.compare_previous else "none",
                                sort=[Sort(key="avg_milk", direction="desc")], limit=30))
    rows = res.rows
    r.basis = "calc"
    r.period_label = per.label
    word = {"group": "групп", "breed": "пород", "lactation": "лактаций"}[dim]
    if not rows:
        r.status = "no_data"
        r.headline = f"За {per.label} нет контрольных доек для сравнения {word}."
        return
    solid = [x for x in rows if (x.get("animals") or 0) >= 5] or rows
    hi, lo = solid[0], solid[-1]
    key = dim
    r.headline = (f"За {per.label} выше всего средний удой — **{hi[key]}** ({fmt_num(hi['avg_milk'])} кг, {hi['animals']} коров), "
                  f"ниже всего — {lo[key]} ({fmt_num(lo['avg_milk'])} кг, {lo['animals']} коров).")
    if hi is not lo:
        r.findings.append(f"Разница между наибольшим и наименьшим значением: {fmt_num(hi['avg_milk'] - lo['avg_milk'])} кг "
                          f"({fmt_pct(change_pct(hi['avg_milk'], lo['avg_milk']))}).")
    small = [str(x[key]) for x in rows if (x.get("animals") or 0) < 5]
    if small:
        r.caveats.append("Малые выборки (< 5 коров), их средние неустойчивы: " + ", ".join(small) + ".")
    if dim == "group":
        r.caveats.append("Группа — текущая группа животного, а не группа на дату контроля. Различия между группами во многом отражают "
                         "стадию лактации (раздой, сухостой) — это не оценка работы группы.")
    if res.previous:
        pmap = {x[key]: x for x in res.previous}
        for x in rows:
            p = pmap.get(x[key])
            x["prev_avg_milk"] = p["avg_milk"] if p else None
            x["change_pct"] = change_pct(x["avg_milk"], p["avg_milk"]) if p else None
    cols = res.columns + ([{"key": "prev_avg_milk", "label": "Пред. период, кг"}, {"key": "change_pct", "label": "Изм., %"}] if res.previous else [])
    r.tables.append(table(f"Продуктивность по {'группам' if dim == 'group' else 'породам' if dim == 'breed' else 'лактациям'}", cols, rows,
                          len(rows), res.truncated))
    r.charts.append({"kind": "bar", "title": "Средний удой, кг", "x": key, "series": [{"key": "avg_milk", "label": "Средний удой, кг"}], "data": rows})
    r.evidence.append(Evidence(f"Наибольший средний удой: {hi[key]}", f"{fmt_num(hi['avg_milk'])} кг", "calc", per.label, hi.get("tests"), "milk_measurements"))
    r.methodology = DATASETS["milk"].methodology
    if dim == "group":
        r.group = hi[key] if hi[key] in DATASETS["animals"].fields["group"].values else None
    r.followups += ["Сравни с предыдущим периодом", "Покажи коров ниже среднего"]


def h_milk_rank(env: Env, f: Frame, r: Reply, low: bool) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 60)
    show = min(f.limit or (10 if not low else 20), 200)
    having = [MetricFilter(metric="avg_milk", op="lt" if low else "gt", value="dataset_avg")] if (low or f.relative == "above_avg") else []
    filters = _milk_filters(f) + [Filter(field="animal_status", op="eq", value="active")]
    res = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests", "avg_dim", "avg_scc"], dimensions=["animal"], filters=filters,
                                subject=subject_of(f), period=pp(per), having=having, sort=[Sort(key="avg_milk", direction="asc" if low else "desc")],
                                limit=200))
    herd = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "animals"], filters=filters, subject=subject_of(f), period=pp(per)))
    avg = (herd.rows[0] if herd.rows else {}).get("avg_milk")
    n_all = (herd.rows[0] if herd.rows else {}).get("animals") or 0
    rows = res.rows
    r.basis = "calc"
    r.period_label = per.label
    if not rows:
        r.status = "no_data"
        r.headline = f"За {per.label} подходящих коров с контрольными дойками нет."
        return
    n = len(rows)
    more = "+" if res.truncated else ""
    if low:
        r.headline = (f"Ниже среднего по {'выборке' if f.subject or f.group else 'ферме'} ({fmt_num(avg)} кг за {per.label}) — "
                      f"**{n}{more} из {n_all}** коров с контролем. Наименьший средний удой — {fmt_num(rows[0]['avg_milk'])} кг "
                      f"(инв. № {rows[0]['inventory_number']}).")
        late = [x for x in rows if (x.get("avg_dim") or 0) >= 250]
        if late:
            r.findings.append(f"{len(late)} из них в поздней лактации (≥ 250 дней) — низкий удой там ожидаем и сам по себе не проблема.")
        r.caveats.append("Сравнение со средним не учитывает стадию лактации, возраст и номер лактации. Для оценки отклонений с учётом кривой "
                         "лактации используйте ML-аномалии.")
    else:
        r.headline = (f"Наибольший средний удой за {per.label} — **{fmt_num(rows[0]['avg_milk'])} кг** у коровы инв. № {rows[0]['inventory_number']}"
                      + (f" «{rows[0]['name']}»" if rows[0].get("name") else "") + f". Среднее по {'выборке' if f.subject or f.group else 'стаду'}: {fmt_num(avg)} кг.")
    shown = rows[:show]
    r.tables.append(table(("Коровы с удоем ниже среднего" if low else f"Топ-{len(shown)} по среднему удою") + f" ({per.label})", res.columns, shown,
                          n, res.truncated or n > show))
    r.evidence.append(Evidence("Средний удой по выборке", f"{fmt_num(avg)} кг", "calc", per.label, n_all, "milk_measurements"))
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "коровы с удоем ниже среднего" if low else "коровы с наибольшим удоем"}
    r.methodology = "Средний удой каждой коровы по её контрольным дойкам за период; среднее по выборке — по всем контрольным дойкам."
    r.followups += ["Сколько из них на лечении?", "Какой СОМК у них?"] if low else ["Покажи коров ниже среднего"]


# ------------------------------------------------------------------------------------------------ quality

def h_quality(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность и качество молока")
    per = period_or(env, f, 30)
    res = run(env, r, QueryPlan(dataset="milk", metrics=["avg_fat", "avg_protein", "avg_scc", "high_scc_share", "tests", "animals"],
                                filters=_milk_filters(f), subject=subject_of(f), period=pp(per), comparison="previous_period"))
    cur, prev = (res.rows or [{}])[0], (res.previous or [{}])[0]
    r.basis = "calc"
    r.period_label = per.label
    if not cur.get("tests"):
        r.status = "no_data"
        r.headline = f"За {per.label} контрольных проб нет."
        return
    thr = env.qctx.scc_threshold
    r.headline = (f"Качество молока за {per.label} (по {count_phrase(cur['tests'], 'контрольной пробе', 'контрольным пробам', 'контрольным пробам')}): "
                  f"жир **{fmt_num(cur.get('avg_fat'), 2)}%**, белок **{fmt_num(cur.get('avg_protein'), 2)}%**, средний СОМК "
                  f"**{fmt_num(cur.get('avg_scc'), 0)} тыс./мл**; доля проб с СОМК выше {thr} — {fmt_pct(cur.get('high_scc_share'))}.")
    if prev.get("tests"):
        r.findings.append(f"К предыдущему периоду ({res.previous_period.label}): жир {delta_phrase(cur.get('avg_fat'), prev.get('avg_fat'), 'п.п.', 2)}, "
                          f"белок {delta_phrase(cur.get('avg_protein'), prev.get('avg_protein'), 'п.п.', 2)}, "
                          f"СОМК {delta_phrase(cur.get('avg_scc'), prev.get('avg_scc'), 'тыс./мл', 0)}.")
    r.metrics += [metric_card("Жир", cur.get("avg_fat"), "%", 2, _num(prev.get("avg_fat")), higher_is_better=True),
                  metric_card("Белок", cur.get("avg_protein"), "%", 2, _num(prev.get("avg_protein")), higher_is_better=True),
                  metric_card("СОМК", cur.get("avg_scc"), "тыс./мл", 0, _num(prev.get("avg_scc")), higher_is_better=False),
                  metric_card(f"Проб с СОМК > {thr}", cur.get("high_scc_share"), "%", 1, _num(prev.get("high_scc_share")), higher_is_better=False)]
    r.evidence.append(Evidence("Средний СОМК", f"{fmt_num(cur.get('avg_scc'), 0)} тыс./мл", "calc", per.label, cur.get("tests"), "milk_measurements"))
    r.caveats.append(f"Порог СОМК {thr} тыс./мл — из настроек фермы. Повышенный СОМК — повод для проверки, а не диагноз.")
    r.methodology = "Средние по контрольным пробам (жир, белок, СОМК) за период; доля — пробы с СОМК выше порога / пробы с измеренным СОМК."
    r.followups += ["Покажи коров с высоким СОМК", "Есть ли связь между соматикой и удоем?"]


def h_high_scc(env: Env, f: Frame, r: Reply) -> None:
    params = legacy_params(f, "high_scc")
    params.pop("days", None)
    params.pop("year", None)
    params["threshold"] = f.threshold or params.get("threshold") or env.qctx.scc_threshold
    if f.subject or f.group:
        need(env, P.MILK_READ, "продуктивность")
        per = period_or(env, f, 60)
        res = run(env, r, QueryPlan(dataset="milk", metrics=["avg_scc", "tests", "avg_milk"], dimensions=["animal"], filters=_milk_filters(f),
                                    subject=subject_of(f), period=pp(per), having=[MetricFilter(metric="avg_scc", op="gt", value=params["threshold"])],
                                    sort=[Sort(key="avg_scc", direction="desc")], limit=100))
        r.basis = "calc"
        r.headline = (f"В выборке «{scope_label(f)}» средний СОМК выше {params['threshold']} тыс./мл за {per.label} — у "
                      f"**{count_phrase(len(res.rows), 'коровы', 'коров', 'коров')}**.")
        r.tables.append(table("Коровы с повышенным СОМК", res.columns, res.rows, len(res.rows), res.truncated))
        r.subject = {"ids": [x["animal_id"] for x in res.rows], "label": "коровы с повышенным СОМК"}
        return
    res = catalog(env, r, "high_scc", params)
    rows = res.get("rows") or []
    if res.get("status") == "ok":
        r.headline = (f"Повышенный СОМК (> {params['threshold']} тыс./мл) в последней контрольной дойке — у **"
                      f"{count_phrase(len(rows), 'коровы', 'коров', 'коров')}**" + (f"; максимум {fmt_num(rows[0]['scc'], 0)} тыс./мл (инв. № {rows[0]['inventory_number']})." if rows else "."))
        r.subject = {"ids": [x["animal_id"] for x in rows if "animal_id" in x], "label": "коровы с высоким СОМК"}
        r.evidence.append(Evidence("Коров с СОМК выше порога", str(len(rows)), "fact", "последний контроль за 60 дн.", source="milk_measurements"))
    r.followups += ["Сколько из них на лечении?", "Какой риск по ML-модели у них?"]


def h_correlation(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 365)
    mets = [m for m in f.metrics if m in ("scc", "fat", "protein", "lactation", "dim", "milk")]
    if "milk" not in mets:
        mets = mets + ["milk"]
    other = next((m for m in mets if m != "milk"), "scc")
    pair = {"scc": ("corr_scc_milk", "СОМК"), "fat": ("corr_fat_milk", "жирностью"), "protein": ("corr_protein_milk", "белком"),
            "lactation": ("corr_lactation_milk", "номером лактации"), "dim": ("corr_dim_milk", "днями лактации")}[other]
    if len([m for m in mets if m != "milk"]) >= 2 and "milk" not in f.metrics:
        a, b = [m for m in mets if m != "milk"][:2]
        key = {"scc+fat": "corr_scc_fat", "fat+scc": "corr_scc_fat", "scc+protein": "corr_scc_protein", "protein+scc": "corr_scc_protein",
               "fat+protein": "corr_fat_protein", "protein+fat": "corr_fat_protein"}.get(f"{a}+{b}")
        if key:
            pair = (key, f"{a}/{b}")
    res = run(env, r, QueryPlan(dataset="milk", metrics=[pair[0], "tests"], filters=_milk_filters(f), subject=subject_of(f), period=pp(per)))
    row = (res.rows or [{}])[0]
    rv, n = row.get(pair[0]), row.get("tests")
    r.basis = "calc"
    r.period_label = per.label
    if rv is None:
        r.status = "no_data"
        r.headline = f"Недостаточно пар значений за {per.label}, чтобы оценить связь."
        return
    direction = "обратная (при большем значении удой в среднем ниже)" if rv < 0 else "прямая"
    r.headline = (f"Связь удоя с {pair[1]} за {per.label}: коэффициент корреляции Пирсона **r = {fmt_num(rv, 3)}** "
                  f"по {count_phrase(n or 0, 'контрольной дойке', 'контрольным дойкам', 'контрольным дойкам')} — связь {corr_strength(rv)}"
                  + (f", {direction}." if abs(rv) >= 0.1 else "."))
    if other == "scc":
        bands = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests", "animals"], dimensions=["scc_band"], filters=_milk_filters(f),
                                      subject=subject_of(f), period=pp(per), sort=[Sort(key="scc_band", direction="asc")], limit=10))
        rows = [{**x, "scc_band": x["scc_band"].split(": ", 1)[-1]} for x in bands.rows]
        if rows:
            r.findings.append("Средний удой по диапазонам СОМК: " + "; ".join(f"{x['scc_band']} — {fmt_num(x['avg_milk'])} кг ({x['tests']} проб)" for x in rows) + ".")
            r.tables.append(table("Удой по диапазонам СОМК", bands.columns, rows))
            r.charts.append({"kind": "bar", "title": "Средний удой по диапазонам СОМК", "x": "scc_band",
                             "series": [{"key": "avg_milk", "label": "Средний удой, кг"}], "data": rows})
    r.caveats.append("Корреляция показывает совместное изменение показателей, а не причину. На оба показателя одновременно влияют "
                     "стадия лактации, возраст, сезон и здоровье животного.")
    r.evidence.append(Evidence(f"Корреляция удоя с {pair[1]}", f"r = {fmt_num(rv, 3)}", "calc", per.label, n, "milk_measurements"))
    r.methodology = "Коэффициент корреляции Пирсона (PostgreSQL corr) по парам значений одной контрольной дойки."


# ------------------------------------------------------------------------------------------------ veterinary

def h_under_treatment(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.VET_READ, "ветеринарные записи")
    ref = env.qctx.ref
    flt = [Filter(field="active_on", op="active_on", value=ref.isoformat()), Filter(field="animal_status", op="eq", value="active")] + group_filter(f)
    res = run(env, r, QueryPlan(dataset="vet", metrics=["cases", "last_date"], dimensions=["animal", "diagnosis"], filters=flt, subject=subject_of(f),
                                sort=[Sort(key="last_date", direction="desc")], limit=200))
    cats = run(env, r, QueryPlan(dataset="vet", metrics=["animals"], dimensions=["category"], filters=flt, subject=subject_of(f), limit=10))
    ids = list(dict.fromkeys(x["animal_id"] for x in res.rows))
    n = len(ids)
    scope = scope_label(f)
    r.basis = "fact"
    r.period_label = f"на {env.ref_label}"
    if f.subject:
        base_n = len(f.subject["ids"]) if f.subject.get("ids") is not None else None
        r.headline = (f"Среди выборки «{f.subject.get('label', 'выбранные животные')}» на лечении — **{count_phrase(n, 'животное', 'животных', 'животных')}**"
                      + (f" из {base_n}." if base_n else "."))
    else:
        r.headline = f"На {env.ref_label} на лечении {('(' + scope + ') ') if scope else ''}— **{count_phrase(n, 'животное', 'животных', 'животных')}**."
    if cats.rows:
        r.findings.append("По категориям: " + ", ".join(f"{VET_CATEGORIES.get(x['category'], x['category'])} — {x['animals']}" for x in cats.rows) + ".")
    rows = [{k: v for k, v in x.items() if k != "cases"} for x in res.rows]
    if rows:
        r.tables.append(table("Животные на лечении", [c for c in res.columns if c["key"] != "cases"] , rows, len(rows), res.truncated, "fact"))
    r.evidence.append(Evidence("Животных на лечении", str(n), "fact", f"на {ref:%d.%m.%Y}", source="veterinary_records"))
    r.methodology = DATASETS["vet"].methodology
    r.caveats.append("Статус «на лечении» выводится из дат записей ветжурнала; если дата окончания не внесена, принимается длительность курса или 7 дней.")
    r.subject = {"ids": ids, "label": "животные на лечении"} if ids else None
    r.followups += ["А что с продуктивностью у них?", "Какие из них с ограничением на молоко?"]


# ------------------------------------------------------------------------------------------------ reproduction

def h_calving_expected(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.REPRO_READ, "воспроизводство")
    from app.services import tasks as task_service

    rules = task_service.rules(env.db)
    gest = int(rules["gestation_days"])
    ref = env.qctx.ref
    horizon = (f.period.end - ref).days if f.period and f.period.future else 30
    horizon = max(1, min(horizon, 300))
    items = task_service.pregnant_expected(env.db, ref, gest)
    ids_scope = set(f.subject["ids"]) if f.subject and f.subject.get("ids") is not None else None
    rows = []
    overdue = 0
    for ins, a, cat, exp in items:
        if ids_scope is not None and a.id not in ids_scope:
            continue
        if f.group and (a.group is None or a.group.name != f.group):
            continue
        if ref - timedelta(days=14) <= exp < ref:
            overdue += 1
        if ref - timedelta(days=14) <= exp <= ref + timedelta(days=horizon):
            rows.append({"animal_id": a.id, "inventory_number": a.inventory_number, "name": a.name,
                         "group": a.group.name if a.group else None, "insemination": ins.event_date.isoformat(),
                         "expected": exp.isoformat(), "days_left": (exp - ref).days})
    rows.sort(key=lambda x: x["expected"])
    r.basis = "rule"
    r.period_label = f"{ref:%d.%m.%Y} + {horizon} дн."
    future = [x for x in rows if x["days_left"] >= 0]
    r.headline = (f"В ближайшие {horizon} дн. (до {ref + timedelta(days=horizon):%d.%m.%Y}) ожидается отёл у "
                  f"**{count_phrase(len(future), 'коровы', 'коров', 'коров')}**.")
    if future:
        r.findings.append(f"Первый ожидаемый отёл — {date.fromisoformat(future[0]['expected']):%d.%m.%Y} (инв. № {future[0]['inventory_number']}).")
    if overdue:
        r.findings.append(f"Ещё у {count_phrase(overdue, 'коровы', 'коров', 'коров')} расчётная дата прошла (до 14 дн. назад), а отёл не зарегистрирован — проверьте журнал отёлов.")
    r.tables.append(table("Ожидаемые отёлы", [{"key": "inventory_number", "label": "Инв. №"}, {"key": "name", "label": "Кличка"},
                                              {"key": "group", "label": "Группа"}, {"key": "insemination", "label": "Осеменение", "type": "date"},
                                              {"key": "expected", "label": "Ожидаемый отёл", "type": "date"}, {"key": "days_left", "label": "Дней осталось"}],
                          rows, basis="rule"))
    src = "правило хозяйства" if rules.get("confirmed") else "значение по умолчанию (подтвердите в настройках задач)"
    r.methodology = f"Ожидаемый отёл = дата осеменения с подтверждённой стельностью (УЗИ) + {gest} дн. ({src}); без зарегистрированного после него отёла."
    r.caveats.append("Это расчётная дата по правилу, а не прогноз модели; коровы без внесённого результата УЗИ не учитываются.")
    r.evidence.append(Evidence("Ожидаемых отёлов", str(len(future)), "rule", r.period_label, source="inseminations, ultrasound_results, calvings"))
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "коровы, ожидающие отёла"} if rows else None
    r.links.append({"label": "Задачи на сегодня", "href": "/tasks"})
    r.tables_used.update(["inseminations", "ultrasound_results", "calvings", "animals"])
    r.plans.append({"service": "tasks.pregnant_expected", "gestation_days": gest, "horizon_days": horizon})
    r.followups += ["Какой удой у них сейчас?", "Кого из них пора перевести в сухостой?"]


def h_catalog_skill(intent_for: Callable[[Frame], str]) -> Callable[[Env, Frame, Reply], None]:
    def handler(env: Env, f: Frame, r: Reply) -> None:
        name = intent_for(f)
        res = catalog(env, r, name, legacy_params(f, name))
        rows = res.get("rows") or []
        if rows and any("animal_id" in x for x in rows[:1]):
            r.subject = {"ids": [x["animal_id"] for x in rows if isinstance(x.get("animal_id"), int)], "label": res.get("title") or name}
    return handler


def _repro_intent(f: Frame) -> str:
    if f.legacy and f.legacy[0] in ("insemination_count", "recent_inseminations", "conception_rate", "bull_usage", "pregnancy_check_due"):
        return f.legacy[0]
    q = " ".join(f.concepts)
    return "conception_rate" if "repro" in q else "insemination_count"


def _calvings_intent(f: Frame) -> str:
    if f.legacy and f.legacy[0] in ("calving_count", "recent_calvings"):
        return f.legacy[0]
    return "calving_count" if "count" in f.concepts else "recent_calvings"


def _movement_intent(f: Frame) -> str:
    if f.legacy and f.legacy[0] in ("moved_to_group", "recent_movements"):
        return f.legacy[0]
    return "recent_movements"


# ------------------------------------------------------------------------------------------------ animals

def resolve_animal(env: Env, f: Frame, r: Reply) -> dict | None:
    from app.ai.entity_resolver import resolve

    need(env, P.ANIMALS_READ, "реестр животных")
    for ref in f.animal_refs:
        res = resolve(env.db, ref)
        if res.status == "found":
            if res.note:
                r.caveats.append(res.note)
            return {"id": res.animal.id, "label": res.animal.label}
        if res.status == "ambiguous":
            r.status = "clarify"
            r.headline = f"Номер «{ref}» носят несколько животных в стаде. Уточните, о каком идёт речь:"
            r.clarification = {"question": "Какое животное?",
                               "options": [{"label": c.label + (f", {c.group}" if c.group else ""), "query": f"Найди корову {c.inzh or c.inventory_number}"}
                                           for c in res.candidates]}
            return None
        r.caveats.append(f"Животное «{ref}» в реестре не найдено.")
    if f.animal:
        return f.animal
    return None


def h_animal_lookup(env: Env, f: Frame, r: Reply) -> None:
    from app.models import Animal
    from app.services import passport

    a_ref = resolve_animal(env, f, r)
    if r.status == "clarify":
        return
    if not a_ref:
        r.status = "clarify" if not f.animal_refs else "not_found"
        r.headline = ("Не нашёл такое животное в реестре. Проверьте номер: можно указать инвентарный номер, ИНЖ или кличку."
                      if f.animal_refs else "Какое животное найти? Укажите инвентарный номер, ИНЖ или кличку.")
        return
    a = env.db.get(Animal, a_ref["id"])
    ov = passport.overview(env.db, a, env.user)
    r.basis = "fact"
    r.animal = {"id": a.id, "label": Candidate(a.id, a.inventory_number, a.inzh, a.name, a.status, None).label}
    r.subject = {"ids": [a.id], "label": f"животное {r.animal['label']}"}
    status = {"active": "в стаде", "sold": "продана", "culled": "выбракована", "dead": "пала"}.get(a.status, a.status)
    grp = a.group.name if a.group else "группа не указана"
    r.headline = (f"**{a.name or 'Без клички'}**, инв. № {a.inventory_number or '—'}, ИНЖ {a.inzh or 'не указан'} — {status}, {grp}"
                  + (f", родилась {a.birth_date:%d.%m.%Y}" if a.birth_date else "") + (f", {a.breed.name}" if a.breed else "") + ".")
    rs = ov.get("reproductive_state") or {}
    if rs.get("label"):
        r.findings.append(f"Репродуктивный статус: {rs['label']}.")
    if env.user.has(P.MILK_READ) and ov.get("latest_milk"):
        lm = ov["latest_milk"][0]
        r.findings.append(f"Последняя контрольная дойка {_d(lm.get('date'))}: удой {fmt_num(lm.get('milk_kg'))} кг"
                          + (f", СОМК {fmt_num(lm.get('scc_thousand'), 0)} тыс./мл" if lm.get("scc_thousand") is not None else "")
                          + (f", лактация {lm.get('lactation_number')}" if lm.get("lactation_number") else "") + ".")
        r.metrics.append(metric_card("Удой (посл. контроль)", lm.get("milk_kg"), "кг", 1, basis="fact"))
        if lm.get("scc_thousand") is not None:
            r.metrics.append(metric_card("СОМК", lm.get("scc_thousand"), "тыс./мл", 0, basis="fact"))
    if ov.get("active_restrictions"):
        r.findings.append(f"Действует ограничение на молоко: {ov['active_restrictions'][0].get('medication')}.")
    if env.user.has(P.VET_READ) and ov.get("latest_vet"):
        v = ov["latest_vet"][0]
        r.findings.append(f"Последняя ветзапись {_d(v.get('date'))}: {v.get('diagnosis') or 'без диагноза'}.")
    if ov.get("alerts"):
        r.findings.append(f"Открытых замечаний: {len(ov['alerts'])} (например, «{ov['alerts'][0]['title']}»).")
    if env.user.has(P.ML_READ):
        preds = ml_adapter.explain_animal(env.db, env.states(), a.id)
        for p in preds:
            if p["model"] == "yield_forecast" and p["value"] is not None:
                r.findings.append(f"ML-прогноз удоя на следующий контроль ({_d(p['target_date'])}): {fmt_num(p['value'])} кг (модель v{p['version']}).")
            elif p["model"] == "udder_risk":
                r.findings.append(f"Индекс риска для осмотра вымени: {fmt_num(p['value'], 3)}{' — выше порога' if p['flagged'] else ''} (модель v{p['version']}).")
    c = ov.get("counts") or {}
    r.tables.append(table("Записи в паспорте", [{"key": "kind", "label": "Тип"}, {"key": "n", "label": "Записей"}],
                          [{"kind": k, "n": v} for k, v in {"Осеменения": c.get("inseminations"), "Отёлы": c.get("calvings"),
                                                           "Контрольные дойки": c.get("milk_tests"), "Ветзаписи": c.get("vet_records"),
                                                           "Перемещения": c.get("movements")}.items()], basis="fact"))
    r.links.append({"label": "Открыть паспорт", "href": f"/animals/{a.id}"})
    r.tables_used.update(["animals", "milk_measurements", "veterinary_records", "inseminations", "calvings"])
    r.plans.append({"service": "passport.overview", "animal_id": a.id})
    r.followups += ["Покажи родословную этой коровы", "Почему модель считает её рискованной?", "Какой удой у неё за последние месяцы?"]


def _d(s: str | None) -> str:
    if not s:
        return "—"
    try:
        return f"{date.fromisoformat(s[:10]):%d.%m.%Y}"
    except ValueError:
        return s


def h_pedigree(env: Env, f: Frame, r: Reply) -> None:
    from app.models import Animal
    from app.services import passport

    need(env, P.PEDIGREE_READ, "родословная")
    a_ref = resolve_animal(env, f, r)
    if r.status == "clarify":
        return
    if not a_ref:
        r.status = "clarify"
        r.headline = "Родословную какого животного показать? Укажите инвентарный номер, ИНЖ или кличку (или сначала найдите животное)."
        r.clarification = {"question": "Укажите животное", "options": []}
        return
    a = env.db.get(Animal, a_ref["id"])
    ped = passport.pedigree(env.db, a)
    tree = ped["tree"] or {}
    r.basis = "fact"
    r.animal = a_ref

    def nm(n):
        if not n:
            return "не указан(а)"
        if n.get("kind") == "unknown":
            return f"«{n.get('ref')}» (не найден(а) в реестре)"
        if n.get("kind") == "bull":
            return f"бык {n.get('name')}" + (f" ({n['country']})" if n.get("country") else "")
        return f"{n.get('name') or 'без клички'} (инв. № {n.get('inventory_number') or '—'}, {n.get('status_label') or ''})"

    m, fa = tree.get("mother"), tree.get("father")
    r.headline = f"Родословная животного {a_ref['label']}: мать — {nm(m)}; отец — {nm(fa)}."
    rows = [{"relation": "Мать", "who": nm(m)}, {"relation": "Отец", "who": nm(fa)}]
    if m and m.get("kind") == "animal":
        rows += [{"relation": "Бабушка (по матери)", "who": nm(m.get("mother"))}, {"relation": "Дед (по матери)", "who": nm(m.get("father"))}]
    r.tables.append(table("Предки", [{"key": "relation", "label": "Родство"}, {"key": "who", "label": "Животное"}], rows, basis="fact"))
    comp = ped["completeness"]
    r.findings.append(f"Полнота родословной: известно {comp['known']} из {comp['of']} ближайших предков.")
    r.findings.append(ped["inbreeding"]["note"])
    if ped["offspring"]:
        r.findings.append(f"Потомков в реестре: {len(ped['offspring'])}.")
    r.links.append({"label": "Генеалогия в паспорте", "href": f"/animals/{a.id}?tab=pedigree"})
    r.tables_used.update(["animals", "bulls"])
    r.plans.append({"service": "passport.pedigree", "animal_id": a.id})


def _fmt_pct_value(v) -> str:
    return fmt_pct(v) if v is not None else "—"


__all__ = ["Env", "Frame", "Forbidden", "plural"]
