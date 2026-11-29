"""Extended analytical intents: productivity comparisons, rule-based follow-ups and ML results.

Same contract as the base catalogue (app.ai.intents): typed parameters, a predefined SELECT
(or a read-only service call), RBAC permission, row limit. ML intents read only *persisted*
predictions of the currently deployed model version — nothing is computed or invented here, and
when no model is deployed the assistant says so instead of answering.
"""
from __future__ import annotations

from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import Date, Numeric, String, and_, case, cast, func, literal, or_, select

from app.ai.intents import A_COLS, CATALOG, Ctx, FindParam, Intent, NoParam, _animal_cols
from app.core.permissions import P
from app.models import (
    Animal,
    Anomaly,
    Breed,
    Bull,
    ImportSourceRecord,
    Insemination,
    MilkMeasurement,
    MLPrediction,
    TechGroup,
    UltrasoundResult,
)


class WindowParam(BaseModel):
    days: int = Field(30, ge=7, le=730, description="Период в днях до последней даты данных")


class DropParam(BaseModel):
    min_drop_pct: int = Field(20, ge=5, le=90, description="Минимальное падение удоя к предыдущему контролю, %")


class LactationParam(BaseModel):
    lactation: int | None = Field(None, ge=1, le=15, description="Номер лактации; null = сравнение по номерам лактации")
    days: int = Field(30, ge=7, le=730, description="Период в днях")


class LimitParam(BaseModel):
    limit: int = Field(20, ge=1, le=100)


VALID_MILK = and_(MilkMeasurement.is_valid.is_(True), MilkMeasurement.animal_id.is_not(None), MilkMeasurement.milk_kg.is_not(None))
AGG_COLS = [{"key": "avg_milk", "label": "Средний удой, кг"}, {"key": "avg_fat", "label": "Жир, %"}, {"key": "avg_protein", "label": "Белок, %"},
            {"key": "animals", "label": "Коров"}, {"key": "tests", "label": "Контролей"}]


def _avg(col, label: str, digits: int = 1):
    return func.round(cast(func.avg(col), Numeric), digits).label(label)


def _window(ctx: Ctx, days: int):
    return [MilkMeasurement.event_date > ctx.as_of - timedelta(days=days), MilkMeasurement.event_date <= ctx.as_of]


def _milk_aggs():
    return [_avg(MilkMeasurement.milk_kg, "avg_milk"), _avg(MilkMeasurement.fat_pct, "avg_fat", 2), _avg(MilkMeasurement.protein_pct, "avg_protein", 2),
            func.count(func.distinct(MilkMeasurement.animal_id)).label("animals"), func.count(MilkMeasurement.id).label("tests")]


PERIOD_NOTE = "Период отсчитан от последней даты данных ({d:%d.%m.%Y})."


# ------------------------------------------------------------------------------------ productivity

def b_milk_by_breed(p: WindowParam, ctx: Ctx):
    q = select(func.coalesce(Breed.name, "Порода не указана").label("breed"), *_milk_aggs()) \
        .select_from(MilkMeasurement).join(Animal, Animal.id == MilkMeasurement.animal_id).outerjoin(Breed, Breed.id == Animal.breed_id) \
        .where(VALID_MILK, *_window(ctx, p.days)).group_by(Breed.name).order_by(func.avg(MilkMeasurement.milk_kg).desc())
    return q, [{"key": "breed", "label": "Порода"}] + AGG_COLS, f"Продуктивность по породам за {p.days} дн.", [PERIOD_NOTE.format(d=ctx.as_of)]


def b_milk_by_group(p: WindowParam, ctx: Ctx):
    q = select(func.coalesce(TechGroup.name, "Группа не указана").label("group"), *_milk_aggs()) \
        .select_from(MilkMeasurement).join(Animal, Animal.id == MilkMeasurement.animal_id).outerjoin(TechGroup, TechGroup.id == Animal.current_group_id) \
        .where(VALID_MILK, *_window(ctx, p.days), Animal.status == "active").group_by(TechGroup.name, TechGroup.sort_order) \
        .order_by(TechGroup.sort_order)
    return q, [{"key": "group", "label": "Группа"}] + AGG_COLS, f"Продуктивность по группам за {p.days} дн.", \
        [PERIOD_NOTE.format(d=ctx.as_of), "Группа — текущая группа животного (не группа на дату контроля); только животные в стаде."]


def b_milk_by_lactation(p: LactationParam, ctx: Ctx):
    if p.lactation:
        q = select(*_animal_cols(), *_milk_aggs()[:3], func.count(MilkMeasurement.id).label("tests"),
                   func.max(MilkMeasurement.days_in_milk).label("dim")) \
            .select_from(MilkMeasurement).join(Animal, Animal.id == MilkMeasurement.animal_id) \
            .where(VALID_MILK, *_window(ctx, p.days), MilkMeasurement.lactation_number == p.lactation, Animal.status == "active") \
            .group_by(Animal.id).order_by(func.avg(MilkMeasurement.milk_kg).desc())
        return q, A_COLS + AGG_COLS[:3] + [{"key": "tests", "label": "Контролей"}, {"key": "dim", "label": "Дней лактации (посл.)"}], \
            f"Коровы {p.lactation}-й лактации: средний удой за {p.days} дн.", \
            [PERIOD_NOTE.format(d=ctx.as_of), "Сравнивайте с учётом дней лактации: в начале и конце лактации удой естественно ниже."]
    lact = case((MilkMeasurement.lactation_number >= 4, "4+"), else_=cast(MilkMeasurement.lactation_number, String))
    q = select(lact.label("lactation"), *_milk_aggs()).where(VALID_MILK, *_window(ctx, p.days), MilkMeasurement.lactation_number.is_not(None)) \
        .group_by(lact).order_by(lact)
    return q, [{"key": "lactation", "label": "Лактация"}] + AGG_COLS, f"Продуктивность по номеру лактации за {p.days} дн.", \
        [PERIOD_NOTE.format(d=ctx.as_of)]


def b_yield_drop(p: DropParam, ctx: Ctx):
    rn = func.row_number().over(partition_by=MilkMeasurement.animal_id, order_by=(MilkMeasurement.event_date.desc(), MilkMeasurement.id.desc()))
    sub = select(MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.milk_kg, MilkMeasurement.lactation_number,
                 MilkMeasurement.days_in_milk, rn.label("rn")).where(VALID_MILK).subquery()
    last, prev = sub.alias("last"), sub.alias("prev")
    drop = func.round(cast(100.0 * (prev.c.milk_kg - last.c.milk_kg) / func.nullif(prev.c.milk_kg, 0), Numeric), 1)
    q = select(*_animal_cols(), last.c.event_date.label("date"), last.c.milk_kg.label("milk"), prev.c.milk_kg.label("prev_milk"),
               drop.label("drop_pct"), last.c.days_in_milk.label("dim")) \
        .join(last, and_(last.c.animal_id == Animal.id, last.c.rn == 1)).join(prev, and_(prev.c.animal_id == Animal.id, prev.c.rn == 2)) \
        .where(Animal.status == "active", last.c.event_date > ctx.as_of - timedelta(days=60),
               last.c.lactation_number.is_not_distinct_from(prev.c.lactation_number), drop >= p.min_drop_pct) \
        .order_by(drop.desc())
    return q, A_COLS + [{"key": "date", "label": "Последний контроль", "type": "date"}, {"key": "milk", "label": "Удой, кг"},
                        {"key": "prev_milk", "label": "Предыдущий, кг"}, {"key": "drop_pct", "label": "Падение, %"},
                        {"key": "dim", "label": "Дней лактации"}], \
        f"Коровы с падением удоя ≥ {p.min_drop_pct}% к предыдущему контролю", \
        ["Только последний контроль за 60 дней до последней даты данных, в той же лактации, что и предыдущий.",
         "Правило не учитывает естественное снижение удоя по кривой лактации — для этого есть ML-модель аномалий."]


# ------------------------------------------------------------------------------------ reproduction rule

def b_pregnancy_check_due(p: NoParam, ctx: Ctx):
    frm = int(ctx.rules.get("pregnancy_check_from_days", 28))
    ref = ctx.today or ctx.as_of
    ins2 = Insemination.__table__.alias("ins2")
    later = select(ins2.c.id).where(ins2.c.animal_id == Insemination.animal_id, ins2.c.event_date > Insemination.event_date).exists()
    has_us = select(UltrasoundResult.id).where(UltrasoundResult.insemination_id == Insemination.id).exists()
    days = (literal(ref, Date) - Insemination.event_date).label("days_since")
    q = select(*_animal_cols(), Insemination.event_date.label("date"), days, func.coalesce(Bull.name, Bull.code, Insemination.bull_raw).label("bull")) \
        .join(Insemination, Insemination.animal_id == Animal.id).outerjoin(Bull, Bull.id == Insemination.bull_id) \
        .where(Animal.status == "active", Insemination.event_date <= ref - timedelta(days=frm), Insemination.event_date > ref - timedelta(days=120),
               ~has_us, ~later).order_by(Insemination.event_date)
    src = "правило хозяйства" if ctx.rules.get("confirmed") else "значение по умолчанию (подтвердите в настройках)"
    return q, A_COLS + [{"key": "date", "label": "Осеменение", "type": "date"}, {"key": "days_since", "label": "Дней прошло"}, {"key": "bull", "label": "Бык"}], \
        "Коровы, ожидающие контроля стельности после осеменения", \
        [f"Правило: последнее осеменение не раньше чем {frm} дн. назад (и не позже 120 дн.), результата УЗИ нет — {src}.",
         f"Отсчёт от {ref:%d.%m.%Y}."]


# ------------------------------------------------------------------------------------ data quality

def b_unresolved(p: NoParam, ctx: Ctx):
    q = select(ImportSourceRecord.sheet.label("sheet"), func.coalesce(ImportSourceRecord.message, "Животное не определено").label("reason"),
               func.count(ImportSourceRecord.id).label("count")) \
        .where(ImportSourceRecord.status == "review").group_by(ImportSourceRecord.sheet, ImportSourceRecord.message) \
        .order_by(func.count(ImportSourceRecord.id).desc())
    return q, [{"key": "sheet", "label": "Лист"}, {"key": "reason", "label": "Причина"}, {"key": "count", "label": "Строк"}], \
        "Записи импорта с неразрешёнными идентификаторами (на ручной проверке)", \
        ["Это строки книги, которые не удалось однозначно связать с животным; они не потеряны и ждут решения в Центре качества."]


# ------------------------------------------------------------------------------------ ML (persisted outputs of deployed models)

def _latest_pred(model_id: int):
    rn = func.row_number().over(partition_by=MLPrediction.animal_id, order_by=(MLPrediction.as_of.desc(), MLPrediction.id.desc()))
    return select(MLPrediction, rn.label("rn")).where(MLPrediction.model_id == model_id).subquery()


def b_ml_forecast(p: LimitParam, ctx: Ctx):
    m = ctx.models["yield_forecast"]
    sub = _latest_pred(m.id)
    last = sub.c.features["milk_kg"].as_float()
    q = select(*_animal_cols(), sub.c.as_of.label("as_of"), last.label("last_milk"), sub.c.value.label("forecast"), sub.c.lower.label("p10"),
               sub.c.upper.label("p90"), func.round(cast(sub.c.value - last, Numeric), 1).label("change"), sub.c.target_date.label("target_date")) \
        .join(sub, and_(sub.c.animal_id == Animal.id, sub.c.rn == 1)).where(Animal.status == "active") \
        .order_by((sub.c.value - last).asc()).limit(p.limit)
    return q, A_COLS + [{"key": "as_of", "label": "Контроль", "type": "date"}, {"key": "last_milk", "label": "Удой, кг"},
                        {"key": "forecast", "label": "Прогноз, кг"}, {"key": "p10", "label": "P10"}, {"key": "p90", "label": "P90"},
                        {"key": "change", "label": "Изменение, кг"}, {"key": "target_date", "label": "На дату", "type": "date"}], \
        f"Прогноз удоя на следующий контроль: {p.limit} коров с наибольшим ожидаемым снижением", \
        ["P10/P90 пусты, если диапазон не прошёл проверку покрытия на тестовом периоде."]


def b_ml_udder(p: LimitParam, ctx: Ctx):
    m = ctx.models["udder_risk"]
    sub = _latest_pred(m.id)
    q = select(*_animal_cols(), sub.c.as_of.label("as_of"), sub.c.value.label("score")) \
        .join(sub, and_(sub.c.animal_id == Animal.id, sub.c.rn == 1)).where(Animal.status == "active", sub.c.flagged.is_(True)) \
        .order_by(sub.c.value.desc()).limit(p.limit)
    return q, A_COLS + [{"key": "as_of", "label": "Контроль", "type": "date"}, {"key": "score", "label": "Индекс риска"}], \
        "Сигналы модели риска для осмотра вымени", ["Индекс ранжирует животных для осмотра; это не диагноз и не вероятность заболевания."]


def b_ml_anomalies(p: WindowParam, ctx: Ctx):
    score = Anomaly.details["score"].as_float()
    q = select(*_animal_cols(), func.date(Anomaly.detected_at).label("date"), score.label("score"), Anomaly.severity.label("severity"),
               case((Anomaly.status == "open", "ждёт проверки"), else_="просмотрено").label("status"), Anomaly.description.label("description")) \
        .join(Anomaly, Anomaly.animal_id == Animal.id) \
        .where(Anomaly.code == "ML_MILK_ANOMALY", Anomaly.status.in_(["open", "reviewed"]), Animal.status == "active",
               Anomaly.details["model_id"].as_integer() == ctx.models["milk_anomaly"].id) \
        .order_by(score.desc())
    return q, A_COLS + [{"key": "date", "label": "Обнаружено", "type": "date"}, {"key": "score", "label": "Оценка аномальности"},
                        {"key": "severity", "label": "Важность"}, {"key": "status", "label": "Статус"}, {"key": "description", "label": "Описание"}], \
        "Необычная динамика продуктивности (модель аномалий)", \
        ["Оценка аномальности — не вероятность. Находка требует проверки специалистом в Центре качества."]


def b_ml_explain(p: FindParam, ctx: Ctx):
    ids = [m.id for m in ctx.models.values()]
    s = p.query.strip()
    rn = func.row_number().over(partition_by=(MLPrediction.animal_id, MLPrediction.model_id),
                                order_by=(MLPrediction.as_of.desc(), MLPrediction.id.desc()))
    sub = select(MLPrediction, rn.label("rn")).where(MLPrediction.model_id.in_(ids)).subquery()
    q = select(*_animal_cols(), sub.c.model_name.label("model"), sub.c.model_id.label("model_id"), sub.c.as_of.label("as_of"),
               sub.c.value.label("value"), sub.c.flagged.label("flagged"), sub.c.explanation.label("explanation")) \
        .join(sub, and_(sub.c.animal_id == Animal.id, sub.c.rn == 1)) \
        .where(or_(Animal.inventory_number == s, func.upper(Animal.inzh) == s.upper())).order_by(Animal.status, sub.c.model_name)
    return q, A_COLS + [{"key": "model", "label": "Модель"}, {"key": "version", "label": "Версия"}, {"key": "as_of", "label": "Контроль", "type": "date"},
                        {"key": "value", "label": "Результат"}, {"key": "flagged", "label": "Выше порога"}, {"key": "factors", "label": "Главные факторы"}], \
        f"Результаты моделей для животного «{s}»", \
        ["Факторы — вклад признаков в результат модели (TreeSHAP), а не причины. Для аномалий — по суррогатной модели."]


def _explain_rows(rows: list[dict], ctx: Ctx | None = None) -> list[dict]:
    from app.ml.registry import MODEL_NAMES

    versions = {m.id: m.version for m in (ctx.models.values() if ctx else [])}
    out = []
    for r in rows:
        exp = r.pop("explanation", None) or {}
        parts = []
        for c in (exp.get("contributions") or [])[:3]:
            sign = "↑" if c.get("direction") == "up" else "↓"
            val = c.get("value")
            parts.append(f"{c.get('label')}: {val if val is not None else 'нет данных'} {sign}")
        r["factors"] = "; ".join(parts) or "—"
        if exp.get("warning"):
            r["factors"] += " (объяснение приблизительное)"
        r["version"] = versions.get(r.get("model_id"))
        r["model"] = MODEL_NAMES.get(r.get("model"), r.get("model"))
        r["flagged"] = "да" if r.get("flagged") else "нет"
        r.pop("model_id", None)
        out.append(r)
    return out


# ------------------------------------------------------------------------------------ operational tasks (service)

def s_attention_today(db, user, p: NoParam, ctx: Ctx):
    from app.services import tasks

    res = tasks.compute(db, user.permissions)  # the same computation (and RBAC) as the «Задачи» screen
    pr = {"critical": "критично", "high": "высокий", "medium": "средний", "low": "низкий"}
    rows = [{"animal_id": (t["animal"] or {}).get("id"), "inventory_number": (t["animal"] or {}).get("inventory_number"),
             "title": t["title"], "reason": t["reason"], "priority": pr.get(t["priority"], t["priority"]), "due_date": t["due_date"]}
            for t in res["items"]]
    rows = [{k: v for k, v in r.items() if not (k == "animal_id" and v is None)} for r in rows]
    notes = [f"Список совпадает с экраном «Задачи на сегодня» на {res['reference_date']}."]
    if res.get("is_demo_reference"):
        notes.append("Демо-набор: «сегодня» — последняя дата данных.")
    cols = [{"key": "inventory_number", "label": "Инв. №"}, {"key": "title", "label": "Задача"}, {"key": "reason", "label": "Основание"},
            {"key": "priority", "label": "Приоритет"}, {"key": "due_date", "label": "Срок", "type": "date"}]
    return rows, cols, "Животные, требующие внимания сегодня", notes


# ------------------------------------------------------------------------------------ registration

_MILK_LINKS = [{"label": "Аналитика продуктивности", "href": "/analytics"}, {"label": "Журнал контрольных доек", "href": "/productivity"}]
_ML_LINKS = [{"label": "ML-платформа", "href": "/ml"}, {"label": "Центр качества", "href": "/quality?category=ml"}]

for _i in [
    Intent("milk_by_breed", "Сравнение продуктивности по породам за период", WindowParam, P.MILK_READ, b_milk_by_breed,
           ["Сравни удой по породам за последний месяц"], ["milk_measurements", "animals", "breeds"], basis="data",
           methodology="Среднее по всем достоверным контрольным дойкам за период; порода — из реестра.",
           chart={"type": "bar", "x": "breed", "y": "avg_milk"}, links=_MILK_LINKS),
    Intent("milk_by_group", "Продуктивность по технологическим группам за период", WindowParam, P.MILK_READ, b_milk_by_group,
           ["Покажи продуктивность по группам за 30 дней"], ["milk_measurements", "animals", "technological_groups"], basis="data",
           methodology="Среднее по достоверным контрольным дойкам за период, по текущей группе животного.",
           chart={"type": "bar", "x": "group", "y": "avg_milk"}, links=_MILK_LINKS),
    Intent("milk_by_lactation", "Продуктивность по номеру лактации / коровы N-й лактации", LactationParam, P.MILK_READ, b_milk_by_lactation,
           ["Сравни продуктивность животных второй лактации"], ["milk_measurements", "animals"], basis="data",
           methodology="Среднее по достоверным контрольным дойкам за период; номер лактации — из записи контроля.",
           chart={"type": "bar", "x": "lactation", "y": "avg_milk"}, links=_MILK_LINKS),
    Intent("yield_drop", "Коровы с падением удоя к предыдущему контролю", DropParam, P.MILK_READ, b_yield_drop,
           ["Покажи коров с падением удоя"], ["milk_measurements", "animals"], basis="rule",
           methodology="Детерминированное правило: (предыдущий − последний) / предыдущий ≥ порога, в одной лактации.", links=_MILK_LINKS),
    Intent("pregnancy_check_due", "Коровы, которым нужен контроль стельности после осеменения", NoParam, P.REPRO_READ, b_pregnancy_check_due,
           ["Какие коровы должны пройти контроль после осеменения?"], ["inseminations", "ultrasound_results", "animals", "bulls"], basis="rule",
           methodology="Правило хозяйства по срокам УЗИ (настройки задач): последнее осеменение без результата УЗИ.",
           links=[{"label": "Воспроизводство", "href": "/reproduction"}, {"label": "Задачи", "href": "/tasks"}]),
    Intent("unresolved_identifiers", "Записи импорта с неразрешёнными идентификаторами", NoParam, P.QUALITY_READ, b_unresolved,
           ["Какие животные имеют unresolved identifiers?"], ["import_source_records"], basis="data",
           methodology="Строки книги со статусом «на проверке» (не связаны с животным), по листам и причинам.",
           links=[{"label": "Центр качества", "href": "/quality"}, {"label": "Импорт", "href": "/import"}]),
    Intent("attention_today", "Животные и задачи, требующие внимания сегодня", NoParam, P.TASKS_READ, None,
           ["Какие животные сегодня требуют внимания?"], ["milk_restrictions", "inseminations", "calvings", "anomaly_records"], basis="rule",
           methodology="Те же правила, что на экране «Задачи»: ограничения на молоко, сроки УЗИ, запуск, отёлы, ML-находки, качество данных.",
           links=[{"label": "Задачи на сегодня", "href": "/tasks"}, {"label": "Ограничения на молоко", "href": "/milk-safety/today"}],
           service=s_attention_today),
    Intent("ml_forecast", "Прогноз удоя (ML): ожидаемое снижение на следующем контроле", LimitParam, P.ML_READ, b_ml_forecast,
           ["Покажи прогноз удоя"], ["ml_predictions", "animals"], basis="ml", requires_model="yield_forecast",
           methodology="Сохранённые прогнозы развёрнутой версии модели (последний контроль каждого животного).", links=_ML_LINKS),
    Intent("ml_udder_risk", "Сигналы модели риска для осмотра вымени (ML)", LimitParam, P.ML_READ, b_ml_udder,
           ["Каким коровам модель рекомендует осмотр вымени?"], ["ml_predictions", "animals"], basis="ml", requires_model="udder_risk",
           methodology="Животные выше порога развёрнутой модели риска (верхние 5% на валидации).", links=_ML_LINKS),
    Intent("ml_anomalies", "Необычная динамика продуктивности (ML-аномалии)", WindowParam, P.ML_READ, b_ml_anomalies,
           ["У кого необычная динамика продуктивности?"], ["anomaly_records", "animals"], basis="ml", requires_model="milk_anomaly",
           methodology="Открытые находки модели Isolation Forest текущей версии, ожидающие проверки специалистом.", links=_ML_LINKS),
    Intent("ml_explain", "Объяснить результат модели для животного", FindParam, P.ML_READ, b_ml_explain,
           ["Объясни результат модели для животного 1027"], ["ml_predictions", "animals"], basis="ml", requires_model="any",
           methodology="Последний сохранённый результат каждой развёрнутой модели и вклад признаков TreeSHAP.", links=_ML_LINKS,
           post=_explain_rows),
]:
    CATALOG[_i.name] = _i
