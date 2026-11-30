"""Allowlist of datasets the assistant may query, with their fields, metrics and dimensions.

This registry *is* the security boundary of the analytical engine: a plan can only refer to keys
defined here. Each dataset declares the RBAC permission of the matching UI screen, the tables it
touches (business tables only — never users, password hashes, audit logs or provider settings),
the date column used for periods and a maximum period length (cost guard).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Date, Float, Numeric, String, and_, case, cast, func, literal, select
from sqlalchemy.sql.elements import ColumnElement

from app.core.permissions import P
from app.etl.normalize import GROUPS
from app.models import (
    Animal,
    Breed,
    Bull,
    Calving,
    Departure,
    Insemination,
    MilkMeasurement,
    TechGroup,
    UltrasoundResult,
    VeterinaryRecord,
)

GROUP_NAMES = [g[1] for g in GROUPS]
STATUS = {"active": "В стаде", "sold": "Продана", "culled": "Выбракована", "dead": "Погибла", "departed": "Выбыла"}
VET_CATEGORIES = {"mastitis": "Мастит", "reproductive": "Репродуктивные", "hoof": "Копыта/конечности", "metabolic": "Обмен веществ",
                  "respiratory": "Респираторные", "digestive": "ЖКТ", "injury": "Травмы", "other": "Прочее"}
COURSES = {"normal": "Лёгкий", "assisted": "С помощью", "difficult": "Тяжёлый", "caesarean": "Кесарево сечение"}
DEPARTURE_TYPES = {"sold": "Продажа", "culled": "Выбраковка", "dead": "Падёж"}


@dataclass
class QCtx:
    ref: date                       # operational "today" (reference date)
    as_of: date                     # last data date
    scc_threshold: int = 200


@dataclass
class FieldSpec:
    expr: Callable[[QCtx], ColumnElement]
    type: str                        # str | enum | int | float | date | bool | special
    label: str
    ops: frozenset[str]
    values: dict[str, str] | None = None
    bounds: tuple[float, float] | None = None


@dataclass
class MetricSpec:
    expr: Callable[[QCtx], ColumnElement]
    label: str
    unit: str = ""
    digits: int = 1
    additive: bool = False           # a sum/count: depends on period length; averages do not
    higher_is_better: bool | None = None


@dataclass
class DimSpec:
    cols: Callable[[QCtx], list[ColumnElement]]  # labelled columns; the first is the key
    label: str
    keys: list[str]
    is_time: bool = False
    order: Callable[[QCtx], list[ColumnElement]] | None = None


@dataclass
class DatasetSpec:
    name: str
    title: str
    permission: P
    tables: list[str]
    source: Callable[[QCtx], Any]                  # from-clause
    base_where: Callable[[QCtx], list[ColumnElement]]
    animal_col: Callable[[], ColumnElement] | None
    date_col: Callable[[], ColumnElement] | None
    fields: dict[str, FieldSpec]
    metrics: dict[str, MetricSpec]
    dimensions: dict[str, DimSpec]
    max_period_days: int = 1100
    requires_period: bool = False
    methodology: str = ""
    notes: list[str] = field(default_factory=list)


EQ = frozenset({"eq", "ne", "in", "not_in"})
NUM = frozenset({"eq", "ne", "gt", "gte", "lt", "lte", "between", "is_null", "not_null"})
STR = frozenset({"eq", "ne", "in", "contains", "is_null", "not_null"})
BOOL = frozenset({"eq"})


def _round(expr, digits: int):
    return func.round(cast(expr, Numeric), digits)


def _animal_dim(extra: bool = True) -> DimSpec:
    def cols(ctx):
        c = [Animal.id.label("animal_id"), Animal.inventory_number.label("inventory_number"), Animal.inzh.label("inzh"),
             Animal.name.label("name")]
        if extra:
            c.append(TechGroup.name.label("group"))
        return c
    return DimSpec(cols, "Животное", ["animal_id", "inventory_number", "inzh", "name"] + (["group"] if extra else []))


def _group_dim() -> DimSpec:
    return DimSpec(lambda ctx: [func.coalesce(TechGroup.name, "Группа не указана").label("group")], "Группа", ["group"],
                   order=lambda ctx: [func.min(TechGroup.sort_order)])


def _breed_dim() -> DimSpec:
    return DimSpec(lambda ctx: [func.coalesce(Breed.name, "Порода не указана").label("breed")], "Порода", ["breed"])


def _time_dims(col: Callable[[], ColumnElement]) -> dict[str, DimSpec]:
    return {
        "day": DimSpec(lambda ctx: [cast(col(), Date).label("day")], "День", ["day"], is_time=True),
        "week": DimSpec(lambda ctx: [cast(func.date_trunc("week", col()), Date).label("week")], "Неделя", ["week"], is_time=True),
        "month": DimSpec(lambda ctx: [cast(func.date_trunc("month", col()), Date).label("month")], "Месяц", ["month"], is_time=True),
    }


def _group_field() -> FieldSpec:
    return FieldSpec(lambda ctx: TechGroup.name, "enum", "Группа", EQ, {g: g for g in GROUP_NAMES})


def _status_field() -> FieldSpec:
    return FieldSpec(lambda ctx: Animal.status, "enum", "Статус животного", EQ, STATUS)


def _treatment_active(ctx: QCtx, d: date | None = None):
    d = d or ctx.ref
    end = func.coalesce(VeterinaryRecord.end_date,
                        VeterinaryRecord.event_date + func.coalesce(VeterinaryRecord.duration_days, 7) * literal(timedelta(days=1)))
    return and_(VeterinaryRecord.event_date <= d, cast(end, Date) >= d)


# ------------------------------------------------------------------------------------------------ milk

_VALID_MILK = lambda ctx: [MilkMeasurement.is_valid.is_(True), MilkMeasurement.animal_id.is_not(None),  # noqa: E731
                           MilkMeasurement.milk_kg.is_not(None)]

MILK = DatasetSpec(
    name="milk", title="Контрольные дойки", permission=P.MILK_READ,
    tables=["milk_measurements", "animals", "technological_groups", "breeds"],
    source=lambda ctx: MilkMeasurement.__table__.join(Animal, Animal.id == MilkMeasurement.animal_id)
    .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id).outerjoin(Breed, Breed.id == Animal.breed_id),
    base_where=_VALID_MILK,
    animal_col=lambda: MilkMeasurement.animal_id, date_col=lambda: MilkMeasurement.event_date,
    fields={
        "group": _group_field(), "animal_status": _status_field(),
        "breed": FieldSpec(lambda ctx: Breed.name, "str", "Порода", STR),
        "lactation": FieldSpec(lambda ctx: MilkMeasurement.lactation_number, "int", "Лактация", NUM, bounds=(1, 20)),
        "dim": FieldSpec(lambda ctx: MilkMeasurement.days_in_milk, "int", "Дней лактации", NUM, bounds=(0, 1000)),
        "milk_kg": FieldSpec(lambda ctx: MilkMeasurement.milk_kg, "float", "Удой, кг", NUM, bounds=(0, 120)),
        "scc": FieldSpec(lambda ctx: MilkMeasurement.scc_thousand, "float", "СОМК, тыс./мл", NUM, bounds=(0, 20000)),
        "fat": FieldSpec(lambda ctx: MilkMeasurement.fat_pct, "float", "Жир, %", NUM, bounds=(0, 15)),
        "protein": FieldSpec(lambda ctx: MilkMeasurement.protein_pct, "float", "Белок, %", NUM, bounds=(0, 15)),
    },
    metrics={
        "avg_milk": MetricSpec(lambda ctx: _round(func.avg(MilkMeasurement.milk_kg), 1), "Средний удой", "кг", 1, higher_is_better=True),
        "total_milk": MetricSpec(lambda ctx: _round(func.sum(MilkMeasurement.milk_kg), 1), "Сумма удоев контрольных дней", "кг", 1, additive=True),
        "min_milk": MetricSpec(lambda ctx: _round(func.min(MilkMeasurement.milk_kg), 1), "Минимальный удой", "кг"),
        "max_milk": MetricSpec(lambda ctx: _round(func.max(MilkMeasurement.milk_kg), 1), "Максимальный удой", "кг"),
        "avg_fat": MetricSpec(lambda ctx: _round(func.avg(MilkMeasurement.fat_pct), 2), "Жир", "%", 2, higher_is_better=True),
        "avg_protein": MetricSpec(lambda ctx: _round(func.avg(MilkMeasurement.protein_pct), 2), "Белок", "%", 2, higher_is_better=True),
        "avg_scc": MetricSpec(lambda ctx: _round(func.avg(MilkMeasurement.scc_thousand), 0), "Средний СОМК", "тыс./мл", 0, higher_is_better=False),
        "high_scc_share": MetricSpec(lambda ctx: _round(100.0 * func.avg(case((MilkMeasurement.scc_thousand > ctx.scc_threshold, 1.0),
                                                                              (MilkMeasurement.scc_thousand.is_not(None), 0.0))), 1),
                                     "Доля проб с СОМК выше порога", "%", 1, higher_is_better=False),
        "avg_dim": MetricSpec(lambda ctx: _round(func.avg(MilkMeasurement.days_in_milk), 0), "Средние дни лактации", "дн.", 0),
        "animals": MetricSpec(lambda ctx: func.count(func.distinct(MilkMeasurement.animal_id)), "Коров с контролем", "", 0, additive=True),
        "tests": MetricSpec(lambda ctx: func.count(MilkMeasurement.id), "Контрольных доек", "", 0, additive=True),
        "corr_scc_milk": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.scc_thousand, MilkMeasurement.milk_kg), 3), "Корреляция СОМК–удой"),
        "corr_fat_milk": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.fat_pct, MilkMeasurement.milk_kg), 3), "Корреляция жир–удой"),
        "corr_protein_milk": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.protein_pct, MilkMeasurement.milk_kg), 3), "Корреляция белок–удой"),
        "corr_lactation_milk": MetricSpec(lambda ctx: _round(func.corr(cast(MilkMeasurement.lactation_number, Float), MilkMeasurement.milk_kg), 3),
                                          "Корреляция № лактации–удой"),
        "corr_dim_milk": MetricSpec(lambda ctx: _round(func.corr(cast(MilkMeasurement.days_in_milk, Float), MilkMeasurement.milk_kg), 3),
                                    "Корреляция дней лактации–удой"),
        "corr_scc_fat": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.scc_thousand, MilkMeasurement.fat_pct), 3), "Корреляция СОМК–жир"),
        "corr_scc_protein": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.scc_thousand, MilkMeasurement.protein_pct), 3), "Корреляция СОМК–белок"),
        "corr_fat_protein": MetricSpec(lambda ctx: _round(func.corr(MilkMeasurement.fat_pct, MilkMeasurement.protein_pct), 3), "Корреляция жир–белок"),
        "pairs_scc_milk": MetricSpec(lambda ctx: func.count(MilkMeasurement.scc_thousand), "Проб с СОМК", "", 0, additive=True),
    },
    dimensions={
        **_time_dims(lambda: MilkMeasurement.event_date),
        "group": _group_dim(), "breed": _breed_dim(),
        "lactation": DimSpec(lambda ctx: [case((MilkMeasurement.lactation_number >= 4, "4+"),
                                               else_=cast(MilkMeasurement.lactation_number, String)).label("lactation")], "Лактация", ["lactation"]),
        "scc_band": DimSpec(lambda ctx: [case((MilkMeasurement.scc_thousand < 100, "1: < 100"), (MilkMeasurement.scc_thousand < 200, "2: 100–199"),
                                              (MilkMeasurement.scc_thousand < 400, "3: 200–399"), (MilkMeasurement.scc_thousand.is_not(None), "4: ≥ 400"),
                                              else_="5: нет СОМК").label("scc_band")], "СОМК, тыс./мл", ["scc_band"]),
        "animal": _animal_dim(),
    },
    max_period_days=1100, requires_period=True,
    methodology="Средние и суммы по достоверным контрольным дойкам (milk_measurements, is_valid). Контрольная дойка — суточный удой коровы "
                "в день контроля, а не весь надой фермы за период.",
)

# ------------------------------------------------------------------------------------------------ animals

ANIMALS = DatasetSpec(
    name="animals", title="Реестр животных", permission=P.ANIMALS_READ, tables=["animals", "technological_groups", "breeds"],
    source=lambda ctx: Animal.__table__.outerjoin(TechGroup, TechGroup.id == Animal.current_group_id).outerjoin(Breed, Breed.id == Animal.breed_id),
    base_where=lambda ctx: [Animal.merged_into_id.is_(None)],
    animal_col=lambda: Animal.id, date_col=None,
    fields={
        "status": _status_field(), "group": _group_field(),
        "group_category": FieldSpec(lambda ctx: TechGroup.category, "enum", "Категория группы", EQ,
                                    {"lactating": "Дойные", "dry": "Сухостойные", "hospital": "Госпиталь", "young": "Молодняк", "heifer": "Тёлки и нетели"}),
        "breed": FieldSpec(lambda ctx: Breed.name, "str", "Порода", STR),
        "sex": FieldSpec(lambda ctx: Animal.sex, "enum", "Пол", EQ, {"F": "Самка", "M": "Самец"}),
        "birth_date": FieldSpec(lambda ctx: Animal.birth_date, "date", "Дата рождения", NUM),
        "under_treatment": FieldSpec(lambda ctx: select(VeterinaryRecord.id).where(VeterinaryRecord.animal_id == Animal.id, _treatment_active(ctx))
                                     .exists(), "bool", "На лечении", BOOL),
        "has_inzh": FieldSpec(lambda ctx: Animal.inzh.is_not(None), "bool", "Есть ИНЖ", BOOL),
    },
    metrics={"animals": MetricSpec(lambda ctx: func.count(Animal.id), "Животных", "", 0, additive=True)},
    dimensions={"group": _group_dim(), "breed": _breed_dim(),
                "status": DimSpec(lambda ctx: [Animal.status.label("status")], "Статус", ["status"]),
                "sex": DimSpec(lambda ctx: [Animal.sex.label("sex")], "Пол", ["sex"]),
                "animal": _animal_dim()},
    methodology="Подсчёт по реестру животных (без объединённых дублей).",
)

# ------------------------------------------------------------------------------------------------ veterinary

VET = DatasetSpec(
    name="vet", title="Ветеринарный журнал", permission=P.VET_READ, tables=["veterinary_records", "animals", "technological_groups"],
    source=lambda ctx: VeterinaryRecord.__table__.join(Animal, Animal.id == VeterinaryRecord.animal_id)
    .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id),
    base_where=lambda ctx: [VeterinaryRecord.animal_id.is_not(None)],
    animal_col=lambda: VeterinaryRecord.animal_id, date_col=lambda: VeterinaryRecord.event_date,
    fields={
        "category": FieldSpec(lambda ctx: VeterinaryRecord.diagnosis_category, "enum", "Категория диагноза", EQ, VET_CATEGORIES),
        "diagnosis": FieldSpec(lambda ctx: VeterinaryRecord.diagnosis, "str", "Диагноз", STR),
        "outcome": FieldSpec(lambda ctx: VeterinaryRecord.outcome, "str", "Исход", STR),
        "active_on": FieldSpec(lambda ctx: VeterinaryRecord.event_date, "special", "Лечение продолжается на дату", frozenset({"active_on"})),
        "group": _group_field(), "animal_status": _status_field(),
    },
    metrics={
        "cases": MetricSpec(lambda ctx: func.count(VeterinaryRecord.id), "Записей (случаев)", "", 0, additive=True, higher_is_better=False),
        "animals": MetricSpec(lambda ctx: func.count(func.distinct(VeterinaryRecord.animal_id)), "Животных", "", 0, additive=True,
                              higher_is_better=False),
        "avg_duration": MetricSpec(lambda ctx: _round(func.avg(VeterinaryRecord.duration_days), 1), "Средняя длительность", "дн."),
        "last_date": MetricSpec(lambda ctx: func.max(VeterinaryRecord.event_date), "Последняя запись"),
    },
    dimensions={
        **{k: v for k, v in _time_dims(lambda: VeterinaryRecord.event_date).items() if k == "month"},
        "category": DimSpec(lambda ctx: [func.coalesce(VeterinaryRecord.diagnosis_category, "other").label("category")], "Категория", ["category"]),
        "diagnosis": DimSpec(lambda ctx: [func.coalesce(VeterinaryRecord.diagnosis, "не указан").label("diagnosis")], "Диагноз", ["diagnosis"]),
        "group": _group_dim(), "animal": _animal_dim(),
    },
    methodology="Записи ветжурнала. «На лечении» = запись начата не позже даты и не закончена: дата окончания, иначе дата + длительность, "
                "иначе дата + 7 дн.",
)

# ------------------------------------------------------------------------------------------------ calvings

CALVINGS = DatasetSpec(
    name="calvings", title="Отёлы", permission=P.CALVING_READ, tables=["calvings", "animals", "technological_groups"],
    source=lambda ctx: Calving.__table__.outerjoin(Animal, Animal.id == Calving.animal_id).outerjoin(TechGroup, TechGroup.id == Animal.current_group_id),
    base_where=lambda ctx: [Calving.event_date.is_not(None)],
    animal_col=lambda: Calving.animal_id, date_col=lambda: Calving.event_date,
    fields={"course": FieldSpec(lambda ctx: Calving.course, "enum", "Ход отёла", EQ, COURSES),
            "has_complications": FieldSpec(lambda ctx: Calving.has_complications, "bool", "С осложнениями", BOOL),
            "lactation": FieldSpec(lambda ctx: Calving.lactation_number, "int", "Лактация", NUM, bounds=(1, 20)), "group": _group_field()},
    metrics={"calvings": MetricSpec(lambda ctx: func.count(Calving.id), "Отёлов", "", 0, additive=True),
             "animals": MetricSpec(lambda ctx: func.count(func.distinct(Calving.animal_id)), "Коров", "", 0, additive=True),
             "complications": MetricSpec(lambda ctx: func.count(case((Calving.has_complications.is_(True), 1))), "С осложнениями", "", 0, additive=True,
                                         higher_is_better=False),
             "complication_rate": MetricSpec(lambda ctx: _round(100.0 * func.avg(case((Calving.has_complications.is_(True), 1.0), else_=0.0)), 1),
                                             "Доля осложнённых", "%", 1, higher_is_better=False)},
    dimensions={**{k: v for k, v in _time_dims(lambda: Calving.event_date).items() if k == "month"},
                "course": DimSpec(lambda ctx: [func.coalesce(Calving.course, "unknown").label("course")], "Ход отёла", ["course"]),
                "animal": _animal_dim()},
    methodology="Журнал отёлов; двойня — один отёл.",
)

# ------------------------------------------------------------------------------------------------ inseminations

_US = lambda: select(UltrasoundResult.insemination_id.label("ins_id"), func.max(UltrasoundResult.result).label("us_result")) \
    .group_by(UltrasoundResult.insemination_id).subquery("us")  # noqa: E731
_us_sq = _US()

INSEMINATIONS = DatasetSpec(
    name="inseminations", title="Осеменения", permission=P.REPRO_READ,
    tables=["inseminations", "ultrasound_results", "animals", "bulls", "technological_groups"],
    source=lambda ctx: Insemination.__table__.outerjoin(Animal, Animal.id == Insemination.animal_id)
    .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id).outerjoin(Bull, Bull.id == Insemination.bull_id)
    .outerjoin(_us_sq, _us_sq.c.ins_id == Insemination.id),
    base_where=lambda ctx: [Insemination.event_date.is_not(None)],
    animal_col=lambda: Insemination.animal_id, date_col=lambda: Insemination.event_date,
    fields={"group": _group_field(), "technician": FieldSpec(lambda ctx: Insemination.technician, "str", "Осеменатор", STR),
            "semen_type": FieldSpec(lambda ctx: Insemination.semen_type, "str", "Тип семени", STR)},
    metrics={"inseminations": MetricSpec(lambda ctx: func.count(Insemination.id), "Осеменений", "", 0, additive=True),
             "animals": MetricSpec(lambda ctx: func.count(func.distinct(Insemination.animal_id)), "Животных", "", 0, additive=True),
             "diagnosed": MetricSpec(lambda ctx: func.count(_us_sq.c.us_result), "С результатом УЗИ", "", 0, additive=True),
             "pregnant": MetricSpec(lambda ctx: func.count(case((_us_sq.c.us_result == "pregnant", 1))), "Стельных", "", 0, additive=True),
             "conception_rate": MetricSpec(lambda ctx: _round(100.0 * func.count(case((_us_sq.c.us_result == "pregnant", 1)))
                                                              / func.nullif(func.count(_us_sq.c.us_result), 0), 1), "Оплодотворяемость", "%", 1,
                                           higher_is_better=True)},
    dimensions={**{k: v for k, v in _time_dims(lambda: Insemination.event_date).items() if k == "month"},
                "bull": DimSpec(lambda ctx: [func.coalesce(Bull.name, Bull.code, Insemination.bull_raw, "не указан").label("bull")], "Бык", ["bull"]),
                "technician": DimSpec(lambda ctx: [func.coalesce(Insemination.technician, "не указан").label("technician")], "Осеменатор", ["technician"]),
                "animal": _animal_dim()},
    methodology="Оплодотворяемость = стельные / осеменения с внесённым результатом УЗИ.",
)

DEPARTURES = DatasetSpec(
    name="departures", title="Выбытие", permission=P.DEPARTURES_READ, tables=["animal_departures", "animals"],
    source=lambda ctx: Departure.__table__.outerjoin(Animal, Animal.id == Departure.animal_id).outerjoin(TechGroup, TechGroup.id == Animal.current_group_id),
    base_where=lambda ctx: [Departure.event_date.is_not(None)],
    animal_col=lambda: Departure.animal_id, date_col=lambda: Departure.event_date,
    fields={"type": FieldSpec(lambda ctx: Departure.departure_type, "enum", "Вид выбытия", EQ, DEPARTURE_TYPES)},
    metrics={"departures": MetricSpec(lambda ctx: func.count(Departure.id), "Выбыло", "", 0, additive=True)},
    dimensions={**{k: v for k, v in _time_dims(lambda: Departure.event_date).items() if k == "month"},
                "type": DimSpec(lambda ctx: [func.coalesce(Departure.departure_type, "other").label("type")], "Вид", ["type"]),
                "reason": DimSpec(lambda ctx: [func.coalesce(Departure.reason, "не указана").label("reason")], "Причина", ["reason"]),
                "animal": _animal_dim()},
)

DATASETS: dict[str, DatasetSpec] = {d.name: d for d in (MILK, ANIMALS, VET, CALVINGS, INSEMINATIONS, DEPARTURES)}

# columns that must never become reachable through the engine (checked by tests over the compiled SQL)
FORBIDDEN_TABLES = ("users", "user_roles", "audit_logs", "app_settings", "ai_query_logs", "ai_conversations", "ai_messages", "password")


def catalog_summary() -> list[dict]:
    """Machine-readable allowlist (shown to administrators and, in hybrid mode, to the external planner)."""
    out = []
    for d in DATASETS.values():
        out.append({"dataset": d.name, "title": d.title, "permission": str(d.permission), "period": d.date_col is not None,
                    "metrics": {k: m.label for k, m in d.metrics.items()}, "dimensions": {k: v.label for k, v in d.dimensions.items()},
                    "filters": {k: {"type": f.type, "ops": sorted(f.ops), "values": list(f.values) if f.values else None}
                                for k, f in d.fields.items()}})
    return out

