"""Safe executor for query plans: validate → compile to a SQLAlchemy SELECT → run read-only.

The executor never trusts a plan, whoever produced it (local planner, a follow-up from context or
an external LLM): every name is checked against the dataset allowlist, every value is type-checked
and bounded, RBAC is checked for the dataset *and* for the subject set, and execution happens in a
``READ ONLY`` transaction with a statement timeout and a row cap. Values are bound parameters —
user text is never concatenated into SQL.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, literal, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai.datasets import ANIMALS, DATASETS, FORBIDDEN_TABLES, DatasetSpec, QCtx, _treatment_active
from app.ai.query_plan import Filter, PlanError, PlanPeriod, QueryPlan
from app.core.config import get_settings
from app.core.deps import CurrentUser
from app.models import VeterinaryRecord


@dataclass
class QueryResult:
    plan: QueryPlan
    columns: list[dict]
    rows: list[dict]
    truncated: bool
    sql: str
    duration_ms: int
    previous: list[dict] | None = None          # rows of the comparison period
    previous_period: PlanPeriod | None = None
    tables: list[str] = field(default_factory=list)


class ExecutionError(RuntimeError):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # timeout | db_error


# ------------------------------------------------------------------------------------------------ validation

def _coerce(value: Any, ftype: str, spec_values: dict | None, bounds: tuple | None, name: str, problems: list[str]) -> Any:
    def one(v):
        if ftype == "enum":
            if not isinstance(v, str) or v not in (spec_values or {}):
                problems.append(f"значение «{str(v)[:40]}» недопустимо для поля {name}")
            return v
        if ftype == "str":
            if not isinstance(v, str) or not v.strip() or len(v) > 64:
                problems.append(f"поле {name}: ожидается строка до 64 символов")
                return v
            return v.strip()
        if ftype in ("int", "float"):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                problems.append(f"поле {name}: ожидается число")
                return v
            if bounds and not (bounds[0] <= v <= bounds[1]):
                problems.append(f"поле {name}: значение вне диапазона {bounds[0]}–{bounds[1]}")
            return int(v) if ftype == "int" else float(v)
        if ftype in ("date", "special"):
            try:
                d = v if isinstance(v, date) else date.fromisoformat(str(v))
            except ValueError:
                problems.append(f"поле {name}: некорректная дата")
                return v
            if not 2000 <= d.year <= 2100:
                problems.append(f"поле {name}: год вне диапазона")
            return d
        if ftype == "bool":
            if not isinstance(v, bool):
                problems.append(f"поле {name}: ожидается true/false")
            return v
        problems.append(f"поле {name}: неподдерживаемый тип")
        return v

    if isinstance(value, list):
        if len(value) > 50:
            problems.append(f"поле {name}: не больше 50 значений")
            return value
        return [one(v) for v in value]
    return one(value)


def _check_filters(filters: list[Filter], spec: DatasetSpec, problems: list[str]) -> list[Filter]:
    out = []
    for f in filters:
        fs = spec.fields.get(f.field)
        if not fs:
            problems.append(f"фильтр по полю «{f.field}» не разрешён для набора «{spec.name}»")
            continue
        if f.op not in fs.ops:
            problems.append(f"операция {f.op} не разрешена для поля {f.field}")
            continue
        if f.op in ("is_null", "not_null"):
            out.append(f)
            continue
        if f.op in ("in", "not_in", "between") and not isinstance(f.value, list):
            problems.append(f"операция {f.op} требует список значений")
            continue
        if f.op == "between" and len(f.value) != 2:
            problems.append("between требует два значения")
            continue
        if f.op not in ("in", "not_in", "between") and isinstance(f.value, list):
            problems.append(f"операция {f.op} требует одно значение")
            continue
        v = _coerce(f.value, fs.type, fs.values, fs.bounds, f.field, problems)
        out.append(Filter(field=f.field, op=f.op, value=v))
    return out


def validate(plan: QueryPlan, user: CurrentUser) -> DatasetSpec:
    """Raise PlanError listing every problem; return the dataset spec when the plan is acceptable."""
    problems: list[str] = []
    spec = DATASETS.get(plan.dataset)
    if not spec:
        raise PlanError([f"набор данных «{plan.dataset}» не входит в разрешённый список"])
    if not user.has(spec.permission):
        raise PlanError([f"нет прав на набор «{spec.title}» ({spec.permission})"])
    for m in plan.metrics:
        if m not in spec.metrics:
            problems.append(f"метрика «{m}» не поддерживается набором «{spec.name}»")
    for d in plan.dimensions:
        if d not in spec.dimensions:
            problems.append(f"группировка «{d}» не поддерживается набором «{spec.name}»")
    if len(set(plan.dimensions)) != len(plan.dimensions):
        problems.append("повторяющаяся группировка")
    if sum(1 for d in plan.dimensions if d in spec.dimensions and spec.dimensions[d].is_time) > 1:
        problems.append("допускается одна временная группировка")
    plan.filters = _check_filters(plan.filters, spec, problems)
    known_keys = set(plan.metrics) | {k for d in plan.dimensions if d in spec.dimensions for k in spec.dimensions[d].keys}
    for s in plan.sort:
        if s.key not in known_keys:
            problems.append(f"сортировка по «{s.key}» невозможна: такого столбца нет в результате")
    for h in plan.having:
        if h.metric not in spec.metrics:
            problems.append(f"условие по метрике «{h.metric}» не поддерживается")
        if h.value == "dataset_avg" and not plan.dimensions:
            problems.append("сравнение со средним требует группировки")
    if plan.period:
        if spec.date_col is None:
            problems.append(f"набор «{spec.title}» не имеет даты — период неприменим")
        elif (plan.period.end - plan.period.start).days + 1 > spec.max_period_days:
            problems.append(f"период длиннее {spec.max_period_days} дн. — сузьте его")
    elif spec.requires_period:
        problems.append(f"для набора «{spec.title}» нужен период (ограничение стоимости запроса)")
    if plan.comparison != "none" and not plan.period:
        problems.append("сравнение с предыдущим периодом требует периода")
    if plan.subject:
        if spec.animal_col is None:
            problems.append("набор не связан с животными — выборку животных применить нельзя")
        if not user.has(ANIMALS.permission):
            problems.append("нет прав на реестр животных")
        if plan.subject.animal_ids is None and not plan.subject.animal_filters:
            problems.append("пустое описание выборки животных")
        plan.subject.animal_filters = _check_filters(plan.subject.animal_filters, ANIMALS, problems)
    if problems:
        raise PlanError(problems)
    return spec


# ------------------------------------------------------------------------------------------------ compile

def _cond(expr, f: Filter, qctx: QCtx):
    v, op = f.value, f.op
    if op == "eq":
        return expr.is_(v) if isinstance(v, bool) else expr == v
    if op == "ne":
        return expr != v
    if op == "in":
        return expr.in_(v)
    if op == "not_in":
        return expr.not_in(v)
    if op == "gt":
        return expr > v
    if op == "gte":
        return expr >= v
    if op == "lt":
        return expr < v
    if op == "lte":
        return expr <= v
    if op == "between":
        return expr.between(v[0], v[1])
    if op == "is_null":
        return expr.is_(None)
    if op == "not_null":
        return expr.is_not(None)
    if op == "contains":
        safe = str(v).replace("\\", "").replace("%", "").replace("_", "")
        return expr.ilike(f"%{safe}%")
    if op == "active_on":
        return _treatment_active(qctx, v)
    raise ValueError(op)


def _field_cond(spec: DatasetSpec, f: Filter, qctx: QCtx):
    fs = spec.fields[f.field]
    if fs.type == "special":
        return _cond(None, f, qctx)
    if fs.type == "bool" and f.field in ("under_treatment", "has_inzh"):
        e = fs.expr(qctx)
        return e if f.value else ~e
    return _cond(fs.expr(qctx), f, qctx)


def _subject_cond(spec: DatasetSpec, plan: QueryPlan, qctx: QCtx):
    col = spec.animal_col()
    subj = plan.subject
    if subj.animal_ids is not None:
        return col.in_(subj.animal_ids or [-1])
    from app.models import Animal

    sub = select(Animal.id).select_from(ANIMALS.source(qctx)).where(*ANIMALS.base_where(qctx),
                                                                     *[_field_cond(ANIMALS, f, qctx) for f in subj.animal_filters])
    return col.in_(sub)


def compile_plan(plan: QueryPlan, spec: DatasetSpec, qctx: QCtx, period: PlanPeriod | None) -> Select:
    dim_cols, group_cols, order_extra = [], [], []
    for d in plan.dimensions:
        ds = spec.dimensions[d]
        cols = ds.cols(qctx)
        dim_cols += cols
        group_cols += cols
        if ds.order:
            order_extra += ds.order(qctx)
    met_cols = [spec.metrics[m].expr(qctx).label(m) for m in plan.metrics]
    where = list(spec.base_where(qctx))
    where += [_field_cond(spec, f, qctx) for f in plan.filters]
    if period and spec.date_col:
        where += [spec.date_col() >= period.start, spec.date_col() <= period.end]
    if plan.subject:
        where.append(_subject_cond(spec, plan, qctx))
    q = select(*dim_cols, *met_cols).select_from(spec.source(qctx)).where(and_(*where))
    if group_cols:
        q = q.group_by(*group_cols)
    for h in plan.having:
        expr = spec.metrics[h.metric].expr(qctx)
        if h.value == "dataset_avg":
            ref = select(expr).select_from(spec.source(qctx)).where(and_(*where)).scalar_subquery()
            val = ref
        else:
            val = literal(h.value)
        q = q.having({"gt": expr > val, "gte": expr >= val, "lt": expr < val, "lte": expr <= val}[h.op])
    orders = []
    labelled = {c.key: c for c in dim_cols + met_cols}
    for s in plan.sort:
        c = labelled[s.key]
        orders.append(c.desc().nulls_last() if s.direction == "desc" else c.asc().nulls_last())
    if not orders:
        time_dims = [d for d in plan.dimensions if spec.dimensions[d].is_time]
        if time_dims:
            orders = [labelled[spec.dimensions[time_dims[0]].keys[0]].asc()]
        elif order_extra:
            orders = order_extra
        elif plan.metrics and plan.dimensions:
            orders = [met_cols[0].desc().nulls_last()]
    if orders:
        q = q.order_by(*orders)
    if plan.dimensions:
        q = q.limit(plan.limit + 1).offset(plan.offset)
    return q


def compiled_sql(q: Select) -> str:
    try:
        return str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    except Exception:
        return str(q.compile(dialect=postgresql.dialect()))


def assert_safe_sql(sql: str) -> None:
    """Defence in depth over the compiled statement (the plan itself never contains SQL)."""
    import re

    low = sql.lower().lstrip()
    if not low.startswith(("select", "with")):
        raise PlanError(["разрешены только запросы SELECT"])
    for w in ("insert ", "update ", "delete ", "drop ", "alter ", "truncate ", "grant ", "revoke ", "create ", "copy "):
        if re.search(rf"\b{w}", low):
            raise PlanError([f"запрещённая операция: {w.strip()}"])
    for t in FORBIDDEN_TABLES:
        if re.search(rf"\b{t}\b", low):
            raise PlanError([f"обращение к закрытому объекту: {t}"])


# ------------------------------------------------------------------------------------------------ execute

def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if hasattr(v, "__float__") and not isinstance(v, (int, float, bool)):
        return float(v)
    return v


def _run(conn, q: Select) -> tuple[list[str], list[dict]]:
    res = conn.execute(q)
    keys = list(res.keys())
    return keys, [{k: _jsonable(v) for k, v in zip(keys, r)} for r in res.fetchall()]


def execute(db: Session, user: CurrentUser, plan: QueryPlan, qctx: QCtx) -> QueryResult:
    from app.ai.service import _ai_engine

    spec = validate(plan, user)
    s = get_settings()
    t0 = time.monotonic()
    q = compile_plan(plan, spec, qctx, plan.period)
    sql = compiled_sql(q)
    assert_safe_sql(sql)
    prev_rows, prev_period = None, None
    try:
        with _ai_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(s.ai_query_timeout_ms)}"))
            keys, rows = _run(conn, q)
            if plan.comparison == "previous_period" and plan.period:
                n = (plan.period.end - plan.period.start).days + 1
                if _is_calendar_month(plan.period):
                    pe = plan.period.start - timedelta(days=1)
                    from app.ai.temporal import MONTH_NAMES
                    prev_period = PlanPeriod(start=pe.replace(day=1), end=pe, label=f"{MONTH_NAMES[pe.month]} {pe.year}")
                else:
                    pe = plan.period.start - timedelta(days=1)
                    ps = pe - timedelta(days=n - 1)
                    prev_period = PlanPeriod(start=ps, end=pe, label=f"предыдущие {n} дн. ({ps:%d.%m}–{pe:%d.%m.%Y})")
                _, prev_rows = _run(conn, compile_plan(plan, spec, qctx, prev_period))
            conn.rollback()
    except DBAPIError as e:
        msg = str(e.orig or e).lower()
        if "statement timeout" in msg or "canceling statement" in msg:
            raise ExecutionError("timeout", "Запрос выполнялся дольше допустимого и был остановлен. Сузьте период или условия.") from None
        raise ExecutionError("db_error", "Не удалось выполнить запрос к базе данных.") from None
    truncated = bool(plan.dimensions) and len(rows) > plan.limit
    rows = rows[: plan.limit]
    cols = []
    for d in plan.dimensions:
        ds = spec.dimensions[d]
        for k in ds.keys:
            if k == "animal_id":
                continue
            cols.append({"key": k, "label": {"inventory_number": "Инв. №", "inzh": "ИНЖ", "name": "Кличка", "group": "Группа"}.get(k, ds.label),
                         "type": "date" if ds.is_time else None})
    for m in plan.metrics:
        ms = spec.metrics[m]
        cols.append({"key": m, "label": ms.label + (f", {ms.unit}" if ms.unit else ""), "type": "number"})
    return QueryResult(plan=plan, columns=cols, rows=rows, truncated=truncated, sql=sql, duration_ms=int((time.monotonic() - t0) * 1000),
                       previous=prev_rows, previous_period=prev_period, tables=spec.tables)


def _is_calendar_month(p: PlanPeriod) -> bool:
    return (p.start.day == 1 and (p.end + timedelta(days=1)).day == 1) or (p.start.day == 1 and p.end.month == p.start.month)


# helpers for other modules
def active_treatment_ids(db: Session, qctx: QCtx, limit: int = 5000) -> list[int]:
    return [r for (r,) in db.execute(select(func.distinct(VeterinaryRecord.animal_id)).where(VeterinaryRecord.animal_id.is_not(None),
                                                                                         _treatment_active(qctx)).limit(limit))]
