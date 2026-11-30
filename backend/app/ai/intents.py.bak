"""Closed catalogue of read-only query intents (a constrained query DSL).

The language model — or the rule-based parser — can only *choose* one of these intents and
fill typed, validated parameters. It never writes SQL. Each intent maps to a predefined
SQLAlchemy SELECT that:
  * touches only whitelisted tables/columns (no users, password hashes or audit logs);
  * is executed in a READ ONLY transaction with a statement timeout and a row limit;
  * is guarded by the same RBAC permission as the corresponding UI screen.
The compiled SQL is returned to the user for transparency.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Numeric, Select, and_, case, cast, extract, func, or_, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import aliased

from app.core.clock import farm_today
from app.core.permissions import P
from app.etl.normalize import GROUPS, normalize_group
from app.models import (
    Animal,
    Anomaly,
    Breed,
    Bull,
    Calving,
    Departure,
    GroupMovement,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    TechGroup,
    UltrasoundResult,
    VeterinaryRecord,
)

GROUP_NAMES = [g[1] for g in GROUPS]


class GroupParam(BaseModel):
    group: str = Field(description=f"Технологическая группа, одно из: {', '.join(GROUP_NAMES)}")

    @field_validator("group")
    @classmethod
    def _norm(cls, v: str) -> str:
        code, name = normalize_group(v)
        if not name:
            raise ValueError(f"неизвестная группа «{v}»")
        return name


class MovedParam(GroupParam):
    days: int = Field(30, ge=1, le=3650, description="Период в днях")


class DaysParam(BaseModel):
    days: int = Field(30, ge=1, le=3650)


class PeriodParam(BaseModel):
    """Either a calendar year or the last N days (counted back from the last data date)."""
    days: int | None = Field(None, ge=1, le=3650, description="Последние N дней; игнорируется, если указан год")
    year: int | None = Field(None, ge=2000, le=2100, description="Календарный год")


def _period(p: PeriodParam, ctx: Ctx, col, default_days: int | None = 30):
    """Returns (where-clauses, human label, notes)."""
    if p.year:
        return [extract("year", col) == p.year], f"за {p.year} год", []
    days = p.days or default_days
    if days is None:
        return [], "за весь период", []
    return [col > ctx.as_of - timedelta(days=days), col <= ctx.as_of], f"за {days} дн.", \
        [f"Период отсчитан от последней даты данных ({ctx.as_of:%d.%m.%Y})."]


class YearParam(BaseModel):
    year: int | None = Field(None, ge=2000, le=2100, description="Год; null = текущий год данных")


class SccParam(BaseModel):
    threshold: int = Field(200, ge=50, le=5000, description="Порог СОМК, тыс./мл")


class TopParam(BaseModel):
    limit: int = Field(10, ge=1, le=50)


class DepartureParam(BaseModel):
    type: str | None = Field(None, description="sold | culled | dead | null (все)")
    year: int | None = Field(None, ge=2000, le=2100)

    @field_validator("type")
    @classmethod
    def _t(cls, v):
        if v not in (None, "sold", "culled", "dead"):
            raise ValueError("type must be sold|culled|dead")
        return v


class ComplicationParam(BaseModel):
    last_only: bool = Field(True, description="Только последний отёл каждого животного")


class FindParam(BaseModel):
    query: str = Field(min_length=1, max_length=40, description="Инв. №, ИНЖ или кличка")


class DiagnosisParam(BaseModel):
    category: str | None = Field(None, description="mastitis | reproductive | hoof | metabolic | respiratory | digestive | injury | other")
    year: int | None = Field(None, ge=2000, le=2100)


class NoParam(BaseModel):
    pass


@dataclass
class Ctx:
    as_of: date                                         # last data date
    today: date | None = None                           # operational "today" (= as_of for a demo dataset)
    models: dict[str, Any] = field(default_factory=dict)  # deployed MLModel per name (only for ML intents)
    rules: dict[str, Any] = field(default_factory=dict)   # farm task rules (reproduction timings)


@dataclass
class Intent:
    name: str
    description: str
    params: type[BaseModel]
    permission: P
    build: Callable[[Any, Ctx], tuple[Select, list[dict], str, list[str]]] | None
    examples: list[str]
    tables: list[str]
    # answer metadata (shown to the user): what the result is based on and how it is computed
    basis: str = "data"            # data (records as stored) | rule (deterministic rule over records) | ml (deployed model output)
    methodology: str | None = None
    chart: dict | None = None      # {"type": "bar", "x": <column key>, "y": <column key>}
    links: list[dict] = field(default_factory=list)  # [{"label", "href"}] — where to continue in LactoCore
    requires_model: str | None = None  # ML intents: model name, or "any"; no deployed model → honest "no model" answer
    post: Callable[[list[dict], Any], list[dict]] | None = None  # pure row transformation (rows, ctx) → rows
    service: Callable[..., tuple[list[dict], list[dict], str, list[str]]] | None = None  # read-only service call instead of SQL


def _animal_cols():
    return [Animal.id.label("animal_id"), Animal.inventory_number.label("inventory_number"), Animal.inzh.label("inzh"), Animal.name.label("name")]


A_COLS = [{"key": "inventory_number", "label": "Инв. №"}, {"key": "inzh", "label": "ИНЖ"}, {"key": "name", "label": "Кличка"}]


def _group_id_sq(name: str):
    return select(TechGroup.id).where(TechGroup.name == name).scalar_subquery()


# ------------------------------------------------------------------------------------ builders

def b_count_by_group(p: GroupParam, ctx: Ctx):
    q = select(func.count(Animal.id).label("count")).where(Animal.status == "active", Animal.current_group_id == _group_id_sq(p.group))
    return q, [{"key": "count", "label": "Голов"}], f"Количество животных в группе «{p.group}»", ["Только животные со статусом «В стаде»."]


def b_list_group(p: GroupParam, ctx: Ctx):
    q = select(*_animal_cols(), Animal.birth_date.label("birth_date"), Breed.name.label("breed")).outerjoin(Breed, Breed.id == Animal.breed_id) \
        .where(Animal.status == "active", Animal.current_group_id == _group_id_sq(p.group)).order_by(Animal.inventory_number)
    return q, A_COLS + [{"key": "birth_date", "label": "Дата рождения", "type": "date"}, {"key": "breed", "label": "Порода"}], \
        f"Животные в группе «{p.group}»", []


def b_group_distribution(p: NoParam, ctx: Ctx):
    q = select(TechGroup.name.label("group"), func.count(Animal.id).label("count")).select_from(TechGroup) \
        .outerjoin(Animal, and_(Animal.current_group_id == TechGroup.id, Animal.status == "active")).group_by(TechGroup.name, TechGroup.sort_order) \
        .order_by(TechGroup.sort_order)
    return q, [{"key": "group", "label": "Группа"}, {"key": "count", "label": "Голов"}], "Распределение поголовья по группам", []


def b_status_counts(p: NoParam, ctx: Ctx):
    label = case((Animal.status == "active", "В стаде"), (Animal.status == "sold", "Продана"), (Animal.status == "culled", "Выбракована"),
                 (Animal.status == "dead", "Погибла"), else_="Выбыла")
    q = select(label.label("status"), func.count(Animal.id).label("count")).group_by(label).order_by(func.count(Animal.id).desc())
    return q, [{"key": "status", "label": "Статус"}, {"key": "count", "label": "Животных"}], "Животные по статусам", []


def b_calving_complications(p: ComplicationParam, ctx: Ctx):
    rn = func.row_number().over(partition_by=Calving.animal_id, order_by=Calving.event_date.desc()).label("rn")
    sub = select(Calving.id, Calving.animal_id, Calving.event_date, Calving.course, Calving.complications, Calving.has_complications, rn) \
        .where(Calving.animal_id.is_not(None)).subquery()
    course = case((sub.c.course == "normal", "Лёгкий"), (sub.c.course == "assisted", "С помощью"), (sub.c.course == "difficult", "Тяжёлый"),
                  (sub.c.course == "caesarean", "Кесарево сечение"), else_="Не указан")
    q = select(*_animal_cols(), sub.c.event_date.label("date"), sub.c.complications.label("complications"), course.label("course")) \
        .join(sub, sub.c.animal_id == Animal.id).where(sub.c.has_complications.is_(True))
    if p.last_only:
        q = q.where(sub.c.rn == 1)
    q = q.order_by(sub.c.event_date.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата отёла", "type": "date"}, {"key": "complications", "label": "Осложнения"},
                        {"key": "course", "label": "Ход отёла"}], \
        "Отёлы с осложнениями" + (" (последний отёл)" if p.last_only else ""), \
        ["Осложнение = указано осложнение в журнале или ход отёла «тяжёлый»/«кесарево»."]


def b_incomplete_history(p: NoParam, ctx: Ctx):
    open_cnt = select(Anomaly.animal_id, func.count().label("n")).where(Anomaly.status == "open", Anomaly.animal_id.is_not(None)) \
        .group_by(Anomaly.animal_id).subquery()
    q = select(*_animal_cols(), open_cnt.c.n.label("open_issues"),
               case((Animal.inzh.is_(None), "нет корректного ИНЖ"), (Animal.birth_date.is_(None), "нет даты рождения"), else_="").label("missing")) \
        .outerjoin(open_cnt, open_cnt.c.animal_id == Animal.id) \
        .where(Animal.status == "active", or_(open_cnt.c.n > 0, Animal.inzh.is_(None), Animal.birth_date.is_(None))) \
        .order_by(func.coalesce(open_cnt.c.n, 0).desc())
    return q, A_COLS + [{"key": "open_issues", "label": "Открытых замечаний"}, {"key": "missing", "label": "Ключевые пропуски"}], \
        "Животные с неполной или противоречивой историей", ["Учитываются открытые замечания центра контроля данных и отсутствие ИНЖ/даты рождения."]


def b_moved_to_group(p: MovedParam, ctx: Ctx):
    since = ctx.as_of - timedelta(days=p.days)
    fg = aliased(TechGroup)
    q = select(*_animal_cols(), GroupMovement.event_date.label("date"), fg.name.label("from_group"), GroupMovement.reason.label("reason")) \
        .join(GroupMovement, GroupMovement.animal_id == Animal.id).outerjoin(fg, fg.id == GroupMovement.from_group_id) \
        .where(GroupMovement.to_group_id == _group_id_sq(p.group), GroupMovement.event_date > since, GroupMovement.event_date <= ctx.as_of) \
        .order_by(GroupMovement.event_date.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата перевода", "type": "date"}, {"key": "from_group", "label": "Из группы"}, {"key": "reason", "label": "Причина"}], \
        f"Переводы в группу «{p.group}» за {p.days} дн.", [f"Период отсчитан от последней даты данных ({ctx.as_of:%d.%m.%Y})."]


def b_high_scc(p: SccParam, ctx: Ctx):
    rn = func.row_number().over(partition_by=MilkMeasurement.animal_id, order_by=MilkMeasurement.event_date.desc()).label("rn")
    sub = select(MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.scc_thousand, MilkMeasurement.milk_kg, rn) \
        .where(MilkMeasurement.is_valid.is_(True), MilkMeasurement.animal_id.is_not(None), MilkMeasurement.scc_thousand.is_not(None)).subquery()
    q = select(*_animal_cols(), sub.c.event_date.label("date"), sub.c.scc_thousand.label("scc"), sub.c.milk_kg.label("milk")) \
        .join(sub, sub.c.animal_id == Animal.id).where(sub.c.rn == 1, sub.c.scc_thousand > p.threshold, Animal.status == "active",
                                                       sub.c.event_date > ctx.as_of - timedelta(days=60)) \
        .order_by(sub.c.scc_thousand.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата дойки", "type": "date"}, {"key": "scc", "label": "СОМК, тыс./мл"}, {"key": "milk", "label": "Удой, кг"}], \
        f"Коровы с СОМК > {p.threshold} тыс./мл в последней контрольной дойке", \
        ["Только последние измерения за 60 дней до последней даты данных.", "Повышенный СОМК — показатель для проверки, а не диагноз."]


def b_insemination_count(p: PeriodParam, ctx: Ctx):
    notes = []
    if not p.year and not p.days:
        p = PeriodParam(year=ctx.as_of.year)
        notes.append(f"«Текущий год» — год последней даты данных ({ctx.as_of.year}).")
    where, label, n2 = _period(p, ctx, Insemination.event_date)
    q = select(func.count(Insemination.id).label("count"), func.count(func.distinct(Insemination.animal_id)).label("animals")).where(*where)
    return q, [{"key": "count", "label": "Осеменений"}, {"key": "animals", "label": "Животных"}], f"Осеменения {label}", notes + n2


def b_recent_inseminations(p: PeriodParam, ctx: Ctx):
    where, label, notes = _period(p, ctx, Insemination.event_date)
    us = select(UltrasoundResult.insemination_id, func.max(UltrasoundResult.result).label("result")).group_by(UltrasoundResult.insemination_id).subquery()
    result = case((us.c.result == "pregnant", "Стельная"), (us.c.result == "open", "Яловая"), (us.c.result == "doubtful", "Сомнительно"),
                  else_="нет результата")
    q = select(*_animal_cols(), Insemination.event_date.label("date"), func.coalesce(Bull.name, Bull.code, Insemination.bull_raw).label("bull"),
               Insemination.technician.label("technician"), result.label("us")) \
        .join(Insemination, Insemination.animal_id == Animal.id).outerjoin(Bull, Bull.id == Insemination.bull_id) \
        .outerjoin(us, us.c.insemination_id == Insemination.id).where(*where).order_by(Insemination.event_date.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата осеменения", "type": "date"}, {"key": "bull", "label": "Бык"},
                        {"key": "technician", "label": "Осеменатор"}, {"key": "us", "label": "УЗИ"}], f"Осеменения {label}", \
        notes + ["Только осеменения, сопоставленные с животным реестра."]


def b_calving_count(p: PeriodParam, ctx: Ctx):
    where, label, notes = _period(p, ctx, Calving.event_date)
    q = select(func.count(Calving.id).label("count"), func.count(func.distinct(Calving.animal_id)).label("animals")).where(*where)
    return q, [{"key": "count", "label": "Отёлов"}, {"key": "animals", "label": "Коров"}], f"Отёлы {label}", \
        notes + ["Двойня считается одним отёлом. Учтены и отёлы, не сопоставленные с животным (на проверке)."]


def b_recent_movements(p: PeriodParam, ctx: Ctx):
    where, label, notes = _period(p, ctx, GroupMovement.event_date)
    fg, tg = aliased(TechGroup), aliased(TechGroup)
    q = select(*_animal_cols(), GroupMovement.event_date.label("date"), func.coalesce(fg.name, GroupMovement.from_group_raw).label("from_group"),
               func.coalesce(tg.name, GroupMovement.to_group_raw).label("to_group"), GroupMovement.reason.label("reason")) \
        .join(GroupMovement, GroupMovement.animal_id == Animal.id).outerjoin(fg, fg.id == GroupMovement.from_group_id) \
        .outerjoin(tg, tg.id == GroupMovement.to_group_id).where(*where).order_by(GroupMovement.event_date.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата", "type": "date"}, {"key": "from_group", "label": "Из группы"},
                        {"key": "to_group", "label": "В группу"}, {"key": "reason", "label": "Причина"}], f"Перемещения {label}", notes


def b_reused_inventory(p: NoParam, ctx: Ctx):
    # an inventory number "reused" = carried by more than one animal (current number or any historical assignment)
    from app.models import AnimalIdentifier

    assign = select(AnimalIdentifier.value.label("inv"), AnimalIdentifier.animal_id.label("aid")).where(AnimalIdentifier.id_type == "inventory") \
        .union(select(Animal.inventory_number, Animal.id).where(Animal.inventory_number.is_not(None))).subquery()
    reused = select(assign.c.inv, func.count(func.distinct(assign.c.aid)).label("n")).group_by(assign.c.inv) \
        .having(func.count(func.distinct(assign.c.aid)) > 1).subquery()
    label = case((Animal.status == "active", "В стаде"), (Animal.status == "sold", "Продана"), (Animal.status == "culled", "Выбракована"),
                 (Animal.status == "dead", "Погибла"), else_="Выбыла")
    q = select(reused.c.inv.label("shared_inventory"), reused.c.n.label("holders"), *_animal_cols(), Animal.birth_date.label("birth_date"),
               Animal.departure_date.label("departure_date"), label.label("status")) \
        .join(assign, assign.c.inv == reused.c.inv).join(Animal, Animal.id == assign.c.aid) \
        .order_by(reused.c.n.desc(), reused.c.inv, Animal.birth_date)
    return q, [{"key": "shared_inventory", "label": "Инв. №"}, {"key": "holders", "label": "Животных с номером"}, {"key": "inzh", "label": "ИНЖ"},
               {"key": "name", "label": "Кличка"}, {"key": "birth_date", "label": "Рождение", "type": "date"},
               {"key": "departure_date", "label": "Выбытие", "type": "date"}, {"key": "status", "label": "Статус"}], \
        "Повторно использованные инвентарные номера", \
        ["Номер считается повторным, если в разные периоды (или одновременно) его носили разные животные реестра.",
         "События по таким номерам связываются по дате и жизненному циклу; неоднозначные — на ручной проверке."]


def b_conception_rate(p: YearParam, ctx: Ctx):
    year = p.year or ctx.as_of.year
    has = func.count(func.distinct(case((UltrasoundResult.result.is_not(None), UltrasoundResult.insemination_id))))
    preg = func.count(func.distinct(case((UltrasoundResult.result == "pregnant", UltrasoundResult.insemination_id))))
    q = select(func.count(func.distinct(Insemination.id)).label("inseminations"), has.label("diagnosed"), preg.label("pregnant"),
               func.round(cast(100.0 * preg / func.nullif(has, 0), Numeric), 1).label("rate")) \
        .select_from(Insemination).outerjoin(UltrasoundResult, UltrasoundResult.insemination_id == Insemination.id) \
        .where(extract("year", Insemination.event_date) == year)
    return q, [{"key": "inseminations", "label": "Осеменений"}, {"key": "diagnosed", "label": "С результатом УЗИ"},
               {"key": "pregnant", "label": "Стельных"}, {"key": "rate", "label": "Оплодотворяемость, %"}], \
        f"Оплодотворяемость за {year} год", ["Доля рассчитана только по осеменениям с внесённым результатом УЗИ."]


def b_missing_pedigree(p: NoParam, ctx: Ctx):
    q = select(*_animal_cols(), Animal.birth_date.label("birth_date"),
               case((and_(Animal.mother_id.is_(None), Animal.father_bull_id.is_(None)), "мать и отец"),
                    (Animal.mother_id.is_(None), "мать"), else_="отец").label("missing")) \
        .where(Animal.status == "active", or_(Animal.mother_id.is_(None), Animal.father_bull_id.is_(None))).order_by(Animal.inventory_number)
    return q, A_COLS + [{"key": "birth_date", "label": "Дата рождения", "type": "date"}, {"key": "missing", "label": "Не установлены"}], \
        "Животные с неполной родословной", ["«Не установлен» означает, что родитель не найден в реестре/справочнике быков, а не что он неизвестен в принципе."]


def b_active_restrictions(p: NoParam, ctx: Ctx):
    today = farm_today()
    q = select(*_animal_cols(), MilkRestriction.medication.label("medication"), MilkRestriction.start_date.label("start"),
               MilkRestriction.end_date.label("end"), MilkRestriction.created_by_name.label("vet")) \
        .join(MilkRestriction, MilkRestriction.animal_id == Animal.id) \
        .where(MilkRestriction.status == "active", or_(MilkRestriction.end_date.is_(None), MilkRestriction.end_date >= today)) \
        .order_by(MilkRestriction.end_date)
    return q, A_COLS + [{"key": "medication", "label": "Препарат"}, {"key": "start", "label": "С", "type": "date"},
                        {"key": "end", "label": "По", "type": "date"}, {"key": "vet", "label": "Ветврач"}], \
        "Действующие ограничения на молоко", ["Ограничения вносятся ветврачом вручную на основании инструкции к препарату."]


def b_recent_calvings(p: PeriodParam, ctx: Ctx):
    where, label, notes = _period(p, ctx, Calving.event_date)
    q = select(*_animal_cols(), Calving.event_date.label("date"), Calving.lactation_number.label("lactation"), Calving.calf_count.label("calves")) \
        .join(Calving, Calving.animal_id == Animal.id).where(*where).order_by(Calving.event_date.desc())
    return q, A_COLS + [{"key": "date", "label": "Дата отёла", "type": "date"}, {"key": "lactation", "label": "Лактация"}, {"key": "calves", "label": "Телят"}], \
        f"Отёлы {label}", notes


def b_departures(p: DepartureParam, ctx: Ctx):
    label = case((Departure.departure_type == "sold", "Продажа"), (Departure.departure_type == "culled", "Выбраковка"),
                 (Departure.departure_type == "dead", "Падёж"), else_="Другое")
    q = select(*_animal_cols(), Departure.event_date.label("date"), label.label("type"), Departure.reason.label("reason")) \
        .join(Departure, Departure.animal_id == Animal.id)
    if p.type:
        q = q.where(Departure.departure_type == p.type)
    if p.year:
        q = q.where(extract("year", Departure.event_date) == p.year)
    q = q.order_by(Departure.event_date.desc())
    t = {"sold": "Продажи", "culled": "Выбраковка", "dead": "Падёж"}.get(p.type or "", "Выбытие")
    return q, A_COLS + [{"key": "date", "label": "Дата", "type": "date"}, {"key": "type", "label": "Вид"}, {"key": "reason", "label": "Причина"}], \
        f"{t}{' за ' + str(p.year) + ' год' if p.year else ''}", []


def b_find_animal(p: FindParam, ctx: Ctx):
    s = p.query.strip()
    like = f"%{s.replace('%', '').replace('_', '')}%"
    label = case((Animal.status == "active", "В стаде"), else_="Выбыла")
    q = select(*_animal_cols(), Animal.birth_date.label("birth_date"), label.label("status"), TechGroup.name.label("group")) \
        .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id) \
        .where(or_(Animal.inventory_number == s, Animal.inzh.ilike(like), Animal.inzh_raw.ilike(like), Animal.name.ilike(like))) \
        .order_by(Animal.status, Animal.birth_date.desc())
    return q, A_COLS + [{"key": "birth_date", "label": "Дата рождения", "type": "date"}, {"key": "status", "label": "Статус"}, {"key": "group", "label": "Группа"}], \
        f"Поиск животного: «{s}»", ["Инвентарные номера могут повторяться у разных животных в разные периоды."]


def b_top_milk(p: TopParam, ctx: Ctx):
    rn = func.row_number().over(partition_by=MilkMeasurement.animal_id, order_by=MilkMeasurement.event_date.desc()).label("rn")
    sub = select(MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.milk_kg, MilkMeasurement.days_in_milk, rn) \
        .where(MilkMeasurement.is_valid.is_(True), MilkMeasurement.milk_kg.is_not(None), MilkMeasurement.animal_id.is_not(None)).subquery()
    q = select(*_animal_cols(), sub.c.event_date.label("date"), sub.c.milk_kg.label("milk"), sub.c.days_in_milk.label("dim")) \
        .join(sub, sub.c.animal_id == Animal.id).where(sub.c.rn == 1, Animal.status == "active", sub.c.event_date > ctx.as_of - timedelta(days=60)) \
        .order_by(sub.c.milk_kg.desc()).limit(p.limit)
    return q, A_COLS + [{"key": "date", "label": "Дата дойки", "type": "date"}, {"key": "milk", "label": "Удой, кг"}, {"key": "dim", "label": "Дней лактации"}], \
        f"Топ-{p.limit} коров по удою в последней контрольной дойке", []


def b_diagnoses(p: DiagnosisParam, ctx: Ctx):
    q = select(VeterinaryRecord.diagnosis.label("diagnosis"), func.count().label("count"), func.count(func.distinct(VeterinaryRecord.animal_id)).label("animals")) \
        .where(VeterinaryRecord.diagnosis.is_not(None))
    if p.category:
        q = q.where(VeterinaryRecord.diagnosis_category == p.category)
    if p.year:
        q = q.where(extract("year", VeterinaryRecord.event_date) == p.year)
    q = q.group_by(VeterinaryRecord.diagnosis).order_by(func.count().desc())
    return q, [{"key": "diagnosis", "label": "Диагноз (по журналу)"}, {"key": "count", "label": "Записей"}, {"key": "animals", "label": "Животных"}], \
        "Зарегистрированные диагнозы" + (f" за {p.year} год" if p.year else ""), ["Отражены записи ветжурнала; это не эпидемиологическая оценка."]


def b_bull_usage(p: YearParam, ctx: Ctx):
    q = select(func.coalesce(Bull.name, Bull.code, Insemination.bull_raw).label("bull"), Bull.code.label("code"), func.count(Insemination.id).label("count")) \
        .select_from(Insemination).outerjoin(Bull, Bull.id == Insemination.bull_id)
    if p.year:
        q = q.where(extract("year", Insemination.event_date) == p.year)
    q = q.group_by(Bull.name, Bull.code, Insemination.bull_raw).order_by(func.count(Insemination.id).desc())
    return q, [{"key": "bull", "label": "Бык"}, {"key": "code", "label": "Код"}, {"key": "count", "label": "Осеменений"}], \
        "Использование быков" + (f" в {p.year} году" if p.year else ""), []


CATALOG: dict[str, Intent] = {i.name: i for i in [
    Intent("count_by_group", "Сколько животных в технологической группе", GroupParam, P.ANIMALS_READ, b_count_by_group,
           ["Сколько животных находится в группе Сухостой?"], ["animals", "technological_groups"]),
    Intent("list_group", "Список животных в группе", GroupParam, P.ANIMALS_READ, b_list_group, ["Покажи животных в группе Госпиталь"], ["animals"]),
    Intent("group_distribution", "Распределение поголовья по группам", NoParam, P.ANIMALS_READ, b_group_distribution, ["Распределение по группам"], ["animals"]),
    Intent("status_counts", "Количество животных по статусам", NoParam, P.ANIMALS_READ, b_status_counts, ["Сколько животных выбыло?"], ["animals"]),
    Intent("calving_complications", "Животные с осложнениями при отёле", ComplicationParam, P.CALVING_READ, b_calving_complications,
           ["Покажи коров с осложнениями при последнем отёле."], ["calvings", "animals"]),
    Intent("incomplete_history", "Животные с неполной историей", NoParam, P.QUALITY_READ, b_incomplete_history,
           ["Какие животные имеют неполную историю?"], ["animals", "anomaly_records"]),
    Intent("moved_to_group", "Переводы в группу за период", MovedParam, P.MOVEMENTS_READ, b_moved_to_group,
           ["Покажи животных, которые были перемещены в госпиталь за последний месяц."], ["group_movements", "animals"]),
    Intent("high_scc", "Коровы с высоким СОМК в последних измерениях", SccParam, P.MILK_READ, b_high_scc,
           ["Какие коровы имеют высокий уровень соматических клеток в последних измерениях?"], ["milk_measurements", "animals"]),
    Intent("insemination_count", "Количество осеменений за год или последние N дней", PeriodParam, P.REPRO_READ, b_insemination_count,
           ["Сколько осеменений было зарегистрировано в текущем году?"], ["inseminations"]),
    Intent("recent_inseminations", "Список осеменённых животных за период", PeriodParam, P.REPRO_READ, b_recent_inseminations,
           ["Какие коровы были осеменены за последний месяц?"], ["inseminations", "ultrasound_results", "bulls", "animals"]),
    Intent("calving_count", "Количество отёлов за год или последние N дней", PeriodParam, P.CALVING_READ, b_calving_count,
           ["Сколько отёлов зарегистрировано в 2025 году?"], ["calvings"]),
    Intent("recent_movements", "Перемещения между группами за период", PeriodParam, P.MOVEMENTS_READ, b_recent_movements,
           ["Какие животные недавно перемещались?"], ["group_movements", "technological_groups", "animals"]),
    Intent("reused_inventory", "Животные с повторно использованными инвентарными номерами", NoParam, P.ANIMALS_READ, b_reused_inventory,
           ["Покажи животных с повторными инвентарными номерами."], ["animals", "animal_identifiers"]),
    Intent("conception_rate", "Оплодотворяемость за год", YearParam, P.REPRO_READ, b_conception_rate, ["Какая оплодотворяемость в 2025 году?"],
           ["inseminations", "ultrasound_results"]),
    Intent("missing_pedigree", "Животные без установленной родословной", NoParam, P.ANIMALS_READ, b_missing_pedigree,
           ["Покажи животных с отсутствующей родословной."], ["animals"]),
    Intent("active_restrictions", "Действующие ограничения на молоко", NoParam, P.RESTRICTIONS_READ, b_active_restrictions,
           ["У каких коров есть ограничение на молоко?"], ["milk_restrictions", "animals"]),
    Intent("recent_calvings", "Список отёлов за год или последние N дней", PeriodParam, P.CALVING_READ, b_recent_calvings, ["Какие отёлы были за последнюю неделю?"],
           ["calvings", "animals"]),
    Intent("departures", "Выбытие животных (продажа, выбраковка, падёж)", DepartureParam, P.DEPARTURES_READ, b_departures,
           ["Сколько коров выбраковано в 2025 году?"], ["animal_departures", "animals"]),
    Intent("find_animal", "Найти животное по номеру или кличке", FindParam, P.ANIMALS_READ, b_find_animal, ["Найди корову 1027"], ["animals"]),
    Intent("top_milk", "Лучшие коровы по удою", TopParam, P.MILK_READ, b_top_milk, ["Топ-10 коров по удою"], ["milk_measurements", "animals"]),
    Intent("diagnoses", "Зарегистрированные диагнозы", DiagnosisParam, P.VET_READ, b_diagnoses, ["Сколько случаев мастита в 2025 году?"],
           ["veterinary_records"]),
    Intent("bull_usage", "Использование быков-производителей", YearParam, P.REPRO_READ, b_bull_usage, ["Каких быков чаще использовали?"],
           ["inseminations", "bulls"]),
]}


def compile_sql(q: Select) -> str:
    try:
        return str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    except Exception:  # pragma: no cover - fall back to parameterised form
        return str(q.compile(dialect=postgresql.dialect()))


def catalog_for_llm(perms: set[str]) -> list[dict]:
    out = []
    for i in CATALOG.values():
        if str(i.permission) in perms:
            out.append({"intent": i.name, "description": i.description, "params": i.params.model_json_schema().get("properties", {}),
                        "examples": i.examples})
    return out



# extended analytical intents (registered into CATALOG on import)
from app.ai import intents_ext as _ext  # noqa: E402,F401
