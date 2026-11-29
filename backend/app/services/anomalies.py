"""Data-quality anomaly detection.

Rules are deterministic and explainable. Each detected anomaly has a stable fingerprint,
so re-running detection never duplicates records and keeps reviewer decisions
(reviewed / resolved / dismissed). Anomalies that are no longer reproduced are marked
``obsolete`` rather than deleted. Nothing here modifies source data.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.models import (
    Animal,
    Anomaly,
    Calf,
    Calving,
    Departure,
    GroupMovement,
    ImportIssue,
    Insemination,
    MilkMeasurement,
    MilkRestriction,
    TechGroup,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
CATEGORY_LABELS = {
    "identity": "Идентификация", "lifecycle": "Жизненный цикл", "reproduction": "Воспроизводство",
    "veterinary": "Ветеринария", "productivity": "Продуктивность", "import": "Импорт",
    "ml": "ML-находки (требуют проверки)",
}

EVENT_TABLES = [
    (Insemination, "insemination", "осеменение"),
    (Calving, "calving", "отёл"),
    (MilkMeasurement, "milk", "контрольная дойка"),
    (VeterinaryRecord, "vet_record", "ветеринарная запись"),
    (GroupMovement, "movement", "перемещение"),
    (VeterinaryEvent, "vet_event", "ветмероприятие"),
]


class _Collector:
    def __init__(self, animals: dict[int, Any]):
        self.items: dict[str, dict] = {}
        self.animals = animals

    def label(self, aid: int | None) -> str:
        a = self.animals.get(aid)
        if not a:
            return "—"
        parts = [f"инв. № {a.inventory_number}" if a.inventory_number else None, a.inzh or (a.inzh_raw and f"ИНЖ «{a.inzh_raw}»"), a.name]
        return ", ".join(p for p in parts if p)

    def add(self, fp: str, code: str, category: str, severity: str, title: str, description: str, action: str,
            animal_id: int | None = None, entity_type: str | None = None, entity_id: int | None = None,
            sheet: str | None = None, row: int | None = None, details: dict | None = None):
        self.items[fp] = dict(fingerprint=fp, code=code, category=category, severity=severity, title=title, description=description,
                              suggested_action=action, animal_id=animal_id, entity_type=entity_type, entity_id=entity_id,
                              source_sheet=sheet, source_row=row, details=details)


def _fmt(d: date | None) -> str:
    return d.strftime("%d.%m.%Y") if d else "—"


def _scope_animal_ids(db: Session, animal_ids) -> set[int]:
    """The animals themselves plus every record sharing their INZh or inventory number (identity rules compare them)."""
    ids = {int(i) for i in animal_ids if i}
    if not ids:
        return set()
    base = db.execute(select(Animal.inzh, Animal.inventory_number).where(Animal.id.in_(ids))).all()
    inzhs = {r.inzh for r in base if r.inzh}
    invs = {r.inventory_number for r in base if r.inventory_number}
    cond = Animal.id.in_(ids)
    if inzhs:
        cond = or_(cond, Animal.inzh.in_(inzhs))
    if invs:
        cond = or_(cond, Animal.inventory_number.in_(invs))
    return set(db.scalars(select(Animal.id).where(cond)))


def detect_anomalies(db: Session, import_job_id: int | None = None, animal_ids=None) -> dict[str, Any]:
    """Run the rule set.

    ``animal_ids=None`` — full herd scan (after an import, on demand, scheduled job).
    ``animal_ids=[...]`` — incremental: only the given animals and the records that share their identifiers are
    loaded and re-evaluated; anomalies of other animals are not touched. Used after every journal form.
    """
    scoped = animal_ids is not None
    scope: set[int] = _scope_animal_ids(db, animal_ids) if scoped else set()
    if scoped and not scope:
        return {"detected": 0, "new": 0, "obsolete": 0, "by_severity": {}, "by_category": {}, "scope": 0}
    aq = select(Animal.id, Animal.inventory_number, Animal.inzh, Animal.inzh_raw, Animal.inzh_status,
                Animal.name, Animal.birth_date, Animal.arrival_date, Animal.departure_date,
                Animal.status, Animal.sex, Animal.notes, Animal.source_sheet, Animal.source_row,
                Animal.current_group_id, Animal.origin_type).where(Animal.status != "merged")
    if scoped:
        aq = aq.where(Animal.id.in_(scope))
    animals = {a.id: a for a in db.execute(aq).all()}
    c = _Collector(animals)
    today = farm_today()

    def lim(q, col):
        return q.where(col.in_(scope)) if scoped else q

    # ------------------------------------------------------------------ identity
    for a in animals.values():
        src = dict(sheet=a.source_sheet, row=a.source_row)
        if a.inzh_status == "missing":
            c.add(f"INZH_MISSING:{a.id}", "INZH_MISSING", "identity", "medium" if a.status == "active" else "low",
                  "Отсутствует ИНЖ", f"У животного ({c.label(a.id)}) не указан индивидуальный номер. Идентификация возможна только по инв. №, который может переиспользоваться.",
                  "Найти ИНЖ по бирке/паспорту и внести в реестр", a.id, "animal", a.id, **src)
        elif a.inzh_status == "malformed":
            c.add(f"INZH_MALFORMED:{a.id}", "INZH_MALFORMED", "identity", "high", "Некорректный формат ИНЖ",
                  f"ИНЖ «{a.inzh_raw}» не соответствует формату KZT + 9 цифр (усечён или искажён). Номер не используется для автоматического сопоставления.",
                  "Сверить номер с биркой и исправить в реестре", a.id, "animal", a.id, **src, details={"raw": a.inzh_raw})
        elif a.inzh_status == "repaired":
            c.add(f"INZH_REPAIRED:{a.id}", "INZH_REPAIRED", "identity", "low", "ИНЖ восстановлен автоматически",
                  f"Исходное значение «{a.inzh_raw}» дополнено префиксом KZ → {a.inzh}. Требуется подтверждение.",
                  "Подтвердить восстановленный номер", a.id, "animal", a.id, **src, details={"raw": a.inzh_raw, "normalized": a.inzh})
        if a.notes and "провер" in a.notes.lower():
            c.add(f"REGISTRY_CHECK_NOTE:{a.id}", "REGISTRY_CHECK_NOTE", "identity", "medium", "Запись помечена «проверить»",
                  f"В примечании реестра указано: «{a.notes}».", "Проверить запись и снять пометку", a.id, "animal", a.id, **src)
        if not a.birth_date:
            c.add(f"BIRTH_MISSING:{a.id}", "BIRTH_MISSING", "lifecycle", "medium", "Не указана дата рождения",
                  f"У животного ({c.label(a.id)}) нет даты рождения — возраст и проверки жизненного цикла недоступны.",
                  "Уточнить дату рождения по документам", a.id, "animal", a.id, **src)
        if a.birth_date and a.arrival_date and a.arrival_date < a.birth_date:
            c.add(f"ARRIVAL_BEFORE_BIRTH:{a.id}", "ARRIVAL_BEFORE_BIRTH", "lifecycle", "medium", "Дата поступления раньше рождения",
                  f"Поступление {_fmt(a.arrival_date)} раньше даты рождения {_fmt(a.birth_date)}.", "Исправить одну из дат", a.id, "animal", a.id, **src)

    by_inzh: dict[str, list] = defaultdict(list)
    for a in animals.values():
        if a.inzh:
            by_inzh[a.inzh].append(a)
    for inzh, lst in by_inzh.items():
        if len(lst) > 1:
            names = "; ".join(f"{x.name or '—'} (инв. {x.inventory_number}, р. {_fmt(x.birth_date)})" for x in lst)
            c.add(f"INZH_DUPLICATE:{inzh}", "INZH_DUPLICATE", "identity", "critical", "Один ИНЖ у нескольких животных",
                  f"ИНЖ {inzh} указан у {len(lst)} записей реестра: {names}. Записи не объединены автоматически.",
                  "Определить, одно ли это животное; исправить ИНЖ или объединить записи вручную", lst[0].id, "animal", lst[0].id,
                  lst[0].source_sheet, lst[0].source_row, details={"animal_ids": [x.id for x in lst]})

    by_inv: dict[str, list] = defaultdict(list)
    for a in animals.values():
        if a.inventory_number:
            by_inv[a.inventory_number].append(a)
    for inv, lst in by_inv.items():
        if len(lst) > 1:
            lst = sorted(lst, key=lambda x: x.birth_date or date.min)
            overlap = any((x.departure_date is None or (y.birth_date and x.departure_date >= y.birth_date)) for x, y in zip(lst, lst[1:]))
            c.add(f"INVENTORY_REUSED:{inv}", "INVENTORY_REUSED", "identity", "high" if overlap else "low",
                  f"Инв. № {inv} использовался повторно",
                  f"Номер присваивался {len(lst)} животным: " + "; ".join(f"{x.name or '—'} ({x.inzh or 'без ИНЖ'}, р. {_fmt(x.birth_date)}, выб. {_fmt(x.departure_date)})" for x in lst)
                  + (". Периоды пересекаются — события по этому номеру могут быть неоднозначны." if overlap else ". События сопоставлены по датам жизненного цикла."),
                  "Проверить привязку исторических событий" if overlap else "Информационно: проверить выборочно", lst[-1].id, "inventory", None,
                  details={"animal_ids": [x.id for x in lst], "overlap": overlap})
        same_birth = defaultdict(list)
        for x in lst:
            if x.birth_date:
                same_birth[x.birth_date].append(x)
        for bd, dl in same_birth.items():
            if len(dl) > 1 and len({x.inzh for x in dl}) > 1:
                c.add(f"POSSIBLE_DUPLICATE:{inv}:{bd}", "POSSIBLE_DUPLICATE", "identity", "high", "Возможный дубликат животного",
                      f"{len(dl)} записи с инв. № {inv} и датой рождения {_fmt(bd)}, но разными ИНЖ.",
                      "Сравнить записи и при необходимости объединить вручную", dl[0].id, "animal", dl[0].id, details={"animal_ids": [x.id for x in dl]})

    # unresolved / low-confidence links (events without an animal — only in a full scan)
    for model, etype, label in ([] if scoped else EVENT_TABLES + [(Departure, "departure", "выбытие")]):
        q = select(model.id, model.event_date, model.inventory_raw, model.resolution_status, model.resolution_note, model.source_sheet, model.source_row, model.animal_id) \
            .where(model.resolution_status.in_(["unresolved", "ambiguous", "resolved_low"]))
        if model is VeterinaryEvent:
            q = q.where(VeterinaryEvent.scope == "animal")
        for eid, d, inv, st, note, sheet, row, aid in db.execute(q):
            if st == "resolved_low":
                continue  # covered by lifecycle rules below with a more specific explanation
            sev = "high" if st == "ambiguous" else "medium"
            c.add(f"UNRESOLVED:{etype}:{eid}", "UNRESOLVED_REFERENCE", "identity", sev,
                  "Неоднозначная ссылка на животное" if st == "ambiguous" else "Событие не связано с животным",
                  f"{label.capitalize()} от {_fmt(d)} с инв. № «{inv or '—'}»: {note or 'животное не найдено'}.",
                  "Указать животное вручную или исправить номер в источнике", None, etype, eid, sheet, row)

    # ------------------------------------------------------------------ lifecycle
    for model, etype, label in EVENT_TABLES:
        q = lim(select(model.id, model.animal_id, model.event_date, model.source_sheet, model.source_row).where(
            model.animal_id.is_not(None), model.event_date.is_not(None)), model.animal_id)
        for eid, aid, d, sheet, row in db.execute(q):
            a = animals.get(aid)
            if not a:
                continue
            if a.birth_date and d < a.birth_date:
                c.add(f"EVENT_BEFORE_BIRTH:{etype}:{eid}", "EVENT_BEFORE_BIRTH", "lifecycle", "high", "Событие до даты рождения",
                      f"{label.capitalize()} {_fmt(d)} раньше рождения животного ({_fmt(a.birth_date)}), {c.label(aid)}.",
                      "Проверить дату события или привязку к животному", aid, etype, eid, sheet, row)
            if a.departure_date and d > a.departure_date + timedelta(days=2):
                c.add(f"EVENT_AFTER_DEPARTURE:{etype}:{eid}", "EVENT_AFTER_DEPARTURE", "lifecycle", "high", "Событие после выбытия",
                      f"{label.capitalize()} {_fmt(d)} зарегистрировано после выбытия животного ({_fmt(a.departure_date)}), {c.label(aid)}.",
                      "Проверить, не относится ли запись к другому животному с тем же инв. №", aid, etype, eid, sheet, row)

    dep_by_animal: dict[int, list] = defaultdict(list)
    for d in db.execute(lim(select(Departure.id, Departure.animal_id, Departure.event_date, Departure.departure_type, Departure.source_sheet,
                                   Departure.source_row).where(Departure.animal_id.is_not(None)), Departure.animal_id)):
        dep_by_animal[d.animal_id].append(d)
    type_to_status = {"sold": "sold", "culled": "culled", "dead": "dead"}
    status_ru = {"active": "В стаде", "sold": "Продана", "culled": "Выбракована", "dead": "Погибла", "departed": "Выбыла"}
    for aid, a in animals.items():
        deps = dep_by_animal.get(aid, [])
        if a.status == "active" and deps:
            d0 = deps[0]
            c.add(f"STATUS_DEPARTURE_CONFLICT:{aid}", "STATUS_DEPARTURE_CONFLICT", "lifecycle", "critical", "Статус «В стаде», но есть выбытие",
                  f"В реестре статус «В стаде», однако {_fmt(d0.event_date)} зарегистрировано выбытие. {c.label(aid)}.",
                  "Подтвердить выбытие и обновить статус, либо удалить ошибочную запись о выбытии", aid, "departure", d0.id, d0.source_sheet, d0.source_row)
        elif a.status in ("sold", "culled", "dead", "departed") and not deps:
            c.add(f"STATUS_WITHOUT_DEPARTURE:{aid}", "STATUS_WITHOUT_DEPARTURE", "lifecycle", "high", "Статус выбытия без записи о выбытии",
                  f"В реестре статус «{status_ru.get(a.status, a.status)}», но запись о выбытии отсутствует. {c.label(aid)}.",
                  "Зарегистрировать выбытие с датой и причиной", aid, "animal", aid, a.source_sheet, a.source_row)
        elif deps and a.status in type_to_status.values():
            t = deps[0].departure_type
            if t in type_to_status and type_to_status[t] != a.status:
                c.add(f"DEPARTURE_TYPE_MISMATCH:{aid}", "DEPARTURE_TYPE_MISMATCH", "lifecycle", "medium", "Статус не совпадает с видом выбытия",
                      f"Статус «{status_ru.get(a.status)}», вид выбытия — «{status_ru.get(type_to_status[t])}». {c.label(aid)}.",
                      "Уточнить фактический вид выбытия", aid, "departure", deps[0].id, deps[0].source_sheet, deps[0].source_row)
        if len(deps) > 1:
            c.add(f"MULTIPLE_DEPARTURES:{aid}", "MULTIPLE_DEPARTURES", "lifecycle", "high", "Несколько записей о выбытии",
                  f"Для животного зарегистрировано {len(deps)} выбытия: " + ", ".join(_fmt(x.event_date) for x in deps) + ".",
                  "Оставить одну корректную запись", aid, "departure", deps[1].id, deps[1].source_sheet, deps[1].source_row)

    groups = {g.id: g.name for g in db.scalars(select(TechGroup))}
    moves: dict[int, list] = defaultdict(list)
    for m in db.execute(lim(select(GroupMovement.id, GroupMovement.animal_id, GroupMovement.event_date, GroupMovement.from_group_id,
                                   GroupMovement.to_group_id).where(GroupMovement.animal_id.is_not(None), GroupMovement.event_date.is_not(None)),
                            GroupMovement.animal_id)
                        .order_by(GroupMovement.animal_id, GroupMovement.event_date, GroupMovement.id)):
        moves[m.animal_id].append(m)
    for aid, lst in moves.items():
        breaks = [(p, n) for p, n in zip(lst, lst[1:]) if n.from_group_id and p.to_group_id and n.from_group_id != p.to_group_id]
        if breaks:
            p, n = breaks[0]
            c.add(f"MOVEMENT_CHAIN_BREAK:{aid}", "MOVEMENT_CHAIN_BREAK", "lifecycle", "low", "Разрыв в истории перемещений",
                  f"{len(breaks)} несогласованных перевода. Например: {_fmt(p.event_date)} → «{groups.get(p.to_group_id)}», а {_fmt(n.event_date)} перевод из «{groups.get(n.from_group_id)}».",
                  "Проверить пропущенные переводы", aid, "movement", n.id)
        a = animals.get(aid)
        if a and a.status == "active" and a.current_group_id and lst[-1].to_group_id and lst[-1].to_group_id != a.current_group_id:
            c.add(f"GROUP_MISMATCH:{aid}", "GROUP_MISMATCH", "lifecycle", "medium", "Группа в реестре не совпадает с последним переводом",
                  f"В реестре — «{groups.get(a.current_group_id)}», последний перевод {_fmt(lst[-1].event_date)} — в «{groups.get(lst[-1].to_group_id)}».",
                  "Уточнить текущую группу", aid, "movement", lst[-1].id)

    # ------------------------------------------------------------------ reproduction
    ins_by_animal: dict[int, list] = defaultdict(list)
    for r in db.execute(lim(select(Insemination.id, Insemination.animal_id, Insemination.event_date, Insemination.bull_id, Insemination.bull_raw,
                                   Insemination.source_sheet, Insemination.source_row), Insemination.animal_id).order_by(Insemination.event_date)):
        if r.bull_raw and not r.bull_id:
            c.add(f"UNRESOLVED_BULL:{r.id}", "UNRESOLVED_BULL", "reproduction", "low", "Бык не найден в справочнике",
                  f"Осеменение {_fmt(r.event_date)}: бык «{r.bull_raw}» отсутствует в справочнике быков.",
                  "Добавить быка в справочник или исправить кличку/код", r.animal_id, "insemination", r.id, r.source_sheet, r.source_row)
        if r.animal_id and r.event_date:
            ins_by_animal[r.animal_id].append(r)
    us_results = {iid for (iid,) in db.execute(lim(select(UltrasoundResult.insemination_id).where(UltrasoundResult.result.is_not(None)),
                                                   UltrasoundResult.animal_id))}
    calv_by_animal: dict[int, list] = defaultdict(list)
    for r in db.execute(lim(select(Calving.id, Calving.animal_id, Calving.event_date, Calving.lactation_number, Calving.source_sheet, Calving.source_row)
                            .where(Calving.animal_id.is_not(None), Calving.event_date.is_not(None)), Calving.animal_id).order_by(Calving.event_date)):
        calv_by_animal[r.animal_id].append(r)
    first_ins = db.scalar(select(func.min(Insemination.event_date)))
    for aid, lst in ins_by_animal.items():
        a = animals.get(aid)
        if a and a.sex == "M":
            c.add(f"MALE_REPRO:{aid}", "MALE_REPRO_EVENT", "reproduction", "high", "Осеменение записано на самца",
                  f"Для животного мужского пола зарегистрировано {len(lst)} осеменений. {c.label(aid)}.", "Проверить пол или привязку событий", aid, "animal", aid)
        for i, r in enumerate(lst):
            if r.id in us_results or r.event_date > today - timedelta(days=60):
                continue
            nxt = lst[i + 1].event_date if i + 1 < len(lst) else None
            if nxt and (nxt - r.event_date).days <= 60:
                continue  # repeat service implies the previous one was not successful
            if any(255 <= (cv.event_date - r.event_date).days <= 300 for cv in calv_by_animal.get(aid, [])):
                continue
            if a and a.departure_date and a.departure_date < r.event_date + timedelta(days=60):
                continue
            c.add(f"US_MISSING:{r.id}", "US_RESULT_MISSING", "reproduction", "medium", "Нет результата диагностики стельности",
                  f"Осеменение {_fmt(r.event_date)}: нет результата УЗИ, повторного осеменения или отёла в ожидаемые сроки. {c.label(aid)}.",
                  "Внести результат УЗИ или уточнить статус стельности", aid, "insemination", r.id, r.source_sheet, r.source_row)
    for aid, lst in calv_by_animal.items():
        a = animals.get(aid)
        if a and a.sex == "M":
            c.add(f"MALE_CALVING:{aid}", "MALE_REPRO_EVENT", "reproduction", "high", "Отёл записан на самца",
                  f"Для животного мужского пола зарегистрирован отёл. {c.label(aid)}.", "Проверить пол или привязку событий", aid, "animal", aid)
        for p, n in zip(lst, lst[1:]):
            gap = (n.event_date - p.event_date).days
            if 0 < gap < 300:
                c.add(f"CALVING_INTERVAL:{n.id}", "CALVING_INTERVAL_SHORT", "reproduction", "high", "Слишком короткий межотёльный интервал",
                      f"Отёлы {_fmt(p.event_date)} и {_fmt(n.event_date)} — интервал {gap} дн. (физиологически невозможно < 300).",
                      "Проверить даты отёлов и привязку к животному", aid, "calving", n.id, n.source_sheet, n.source_row)
            if p.lactation_number and n.lactation_number and n.lactation_number != p.lactation_number + 1:
                c.add(f"LACTATION_SEQ:{n.id}", "LACTATION_SEQUENCE", "reproduction", "medium", "Нарушена нумерация лактаций",
                      f"После лактации {p.lactation_number} ({_fmt(p.event_date)}) следует лактация {n.lactation_number} ({_fmt(n.event_date)}).",
                      "Уточнить номер лактации", aid, "calving", n.id, n.source_sheet, n.source_row)
        for cv in lst:
            if first_ins and cv.event_date > first_ins + timedelta(days=300):
                has = any(255 <= (cv.event_date - r.event_date).days <= 300 for r in ins_by_animal.get(aid, []))
                if not has and not (a and a.origin_type in ("purchase", "import") and a.arrival_date and a.arrival_date > cv.event_date - timedelta(days=300)):
                    c.add(f"CALVING_NO_INSEM:{cv.id}", "CALVING_WITHOUT_INSEMINATION", "reproduction", "low", "Отёл без записи об осеменении",
                          f"Отёл {_fmt(cv.event_date)}: не найдено осеменение за 255–300 дней до отёла. {c.label(aid)}.",
                          "Внести недостающее осеменение (бык, дата)", aid, "calving", cv.id, cv.source_sheet, cv.source_row)
    for cid, sex_raw, cv in db.execute(lim(select(Calf.id, Calf.sex_raw, Calving).join(Calving, Calving.id == Calf.calving_id)
                                           .where(Calf.sex.is_(None)), Calving.animal_id)):
        c.add(f"CALF_NO_DATA:{cid}", "CALF_DATA_MISSING", "reproduction", "low", "Не указан пол приплода",
              f"Отёл {_fmt(cv.event_date)}: исход «{sex_raw or '—'}» не распознан.", "Уточнить пол и состояние телёнка",
              cv.animal_id, "calving", cv.id, cv.source_sheet, cv.source_row)

    # ------------------------------------------------------------------ veterinary
    for r in db.execute(lim(select(VeterinaryRecord.id, VeterinaryRecord.animal_id, VeterinaryRecord.event_date, VeterinaryRecord.diagnosis,
                                   VeterinaryRecord.treatment, VeterinaryRecord.medication, VeterinaryRecord.source_sheet, VeterinaryRecord.source_row),
                            VeterinaryRecord.animal_id)):
        if not r.diagnosis:
            c.add(f"VET_NO_DX:{r.id}", "VET_INCOMPLETE", "veterinary", "medium", "Не указан диагноз",
                  f"Ветеринарная запись {_fmt(r.event_date)} без диагноза (лечение: «{r.treatment or '—'}»).",
                  "Дополнить диагноз", r.animal_id, "vet_record", r.id, r.source_sheet, r.source_row)
        elif r.treatment and not r.medication:
            c.add(f"VET_NO_MED:{r.id}", "VET_NO_MEDICATION", "veterinary", "medium", "Лечение без указания препарата",
                  f"{_fmt(r.event_date)}: «{r.diagnosis}», лечение «{r.treatment}», препарат не указан. Ограничение на молоко не может быть проверено.",
                  "Указать применённый препарат", r.animal_id, "vet_record", r.id, r.source_sheet, r.source_row)
    for r in db.scalars(lim(select(MilkRestriction).where(MilkRestriction.status == "active", MilkRestriction.end_date.is_not(None),
                                                          MilkRestriction.end_date < today), MilkRestriction.animal_id)):
        c.add(f"RESTRICTION_EXPIRED:{r.id}", "RESTRICTION_EXPIRED_OPEN", "veterinary", "medium", "Истёкшее ограничение не закрыто",
              f"Ограничение на молоко ({r.medication}) истекло {_fmt(r.end_date)}, но не закрыто ветврачом.",
              "Ветврачу подтвердить снятие ограничения", r.animal_id, "restriction", r.id)

    # ------------------------------------------------------------------ productivity
    milk_by_animal: dict[int, list] = defaultdict(list)
    for r in db.execute(lim(select(MilkMeasurement.id, MilkMeasurement.animal_id, MilkMeasurement.event_date, MilkMeasurement.milk_kg,
                                   MilkMeasurement.fat_pct, MilkMeasurement.protein_pct, MilkMeasurement.scc_thousand, MilkMeasurement.is_valid,
                                   MilkMeasurement.lactation_number, MilkMeasurement.lactation_number_raw, MilkMeasurement.days_in_milk,
                                   MilkMeasurement.source_sheet, MilkMeasurement.source_row), MilkMeasurement.animal_id)):
        if not r.is_valid:
            c.add(f"MILK_INVALID:{r.id}", "MILK_INVALID", "productivity", "high", "Недопустимое значение контрольной дойки",
                  f"{_fmt(r.event_date)}: удой {r.milk_kg} кг, жир {r.fat_pct}%, белок {r.protein_pct}%, СОМК {r.scc_thousand} тыс./мл — значение вне физиологического диапазона (вероятна ошибка разделителя).",
                  "Исправить значение в источнике", r.animal_id, "milk", r.id, r.source_sheet, r.source_row)
        if r.animal_id:
            milk_by_animal[r.animal_id].append(r)
    for aid, lst in milk_by_animal.items():
        vals = [x.milk_kg for x in lst if x.milk_kg is not None and x.is_valid]
        if len(vals) >= 6:
            med = statistics.median(vals)
            mad = statistics.median([abs(v - med) for v in vals]) or 1.0
            for x in lst:
                if x.is_valid and x.milk_kg is not None and abs(x.milk_kg - med) / (1.4826 * mad) > 4.5:
                    c.add(f"MILK_OUTLIER:{x.id}", "MILK_OUTLIER", "productivity", "low", "Выброс удоя",
                          f"{_fmt(x.event_date)}: удой {x.milk_kg} кг при медиане животного {med:.1f} кг (робастный z-score > 4.5).",
                          "Проверить запись контрольной дойки", aid, "milk", x.id, x.source_sheet, x.source_row)
        mism = [x for x in lst if x.lactation_number_raw and x.lactation_number and x.lactation_number_raw != x.lactation_number]
        if mism:
            x = mism[0]
            c.add(f"MILK_LACT_MISMATCH:{aid}", "LACTATION_MISMATCH", "productivity", "medium", "Номер лактации в дойке не совпадает с отёлами",
                  f"{len(mism)} контрольных доек с номером лактации, отличным от рассчитанного по отёлам. Например, {_fmt(x.event_date)}: указано {x.lactation_number_raw}, по отёлам — {x.lactation_number}.",
                  "Проверить номер лактации или данные об отёлах", aid, "milk", x.id, x.source_sheet, x.source_row, details={"count": len(mism)})
        no_comp = [x for x in lst if x.milk_kg is not None and (x.fat_pct is None or x.protein_pct is None)]
        if no_comp:
            c.add(f"MILK_COMPONENTS:{aid}", "MILK_COMPONENTS_MISSING", "productivity", "low", "Неполные показатели качества молока",
                  f"{len(no_comp)} контрольных доек без жира или белка.", "Дополнить показатели из лабораторных данных", aid, "milk", no_comp[0].id,
                  no_comp[0].source_sheet, no_comp[0].source_row)

    # ------------------------------------------------------------------ import issues
    if import_job_id and not scoped:
        sev = {"INVALID_DATE": "medium", "MISSING_COLUMNS": "critical", "MISSING_SHEET": "critical", "DUPLICATE_SOURCE_ROW": "low",
               "UNKNOWN_GROUP": "medium", "UNKNOWN_BREED": "low", "UNKNOWN_STATUS": "medium", "INVALID_VALUE": "medium", "MISSING_DATE": "medium"}
        titles = {"INVALID_DATE": "Некорректная дата в источнике", "MISSING_COLUMNS": "Отсутствуют обязательные столбцы",
                  "MISSING_SHEET": "Отсутствует обязательный лист", "DUPLICATE_SOURCE_ROW": "Дубликат строки в источнике",
                  "UNKNOWN_GROUP": "Неизвестная технологическая группа", "UNKNOWN_BREED": "Неизвестная порода",
                  "UNKNOWN_STATUS": "Нераспознанный статус", "INVALID_VALUE": "Нечисловое значение", "MISSING_DATE": "Не указана дата"}
        for iss in db.scalars(select(ImportIssue).where(ImportIssue.job_id == import_job_id, ImportIssue.code.in_(list(sev)))):
            c.add(f"IMPORT:{import_job_id}:{iss.id}", iss.code, "import", sev[iss.code], titles[iss.code], iss.message,
                  "Исправить значение в исходном файле и повторить импорт", None, "import_issue", iss.id, iss.sheet, iss.row_number,
                  details={"column": iss.column, "value": iss.value, "job_id": import_job_id})

    stats = _persist(db, c.items, scope if scoped else None)
    stats["scope"] = len(scope) if scoped else "full"
    return stats


# Categories owned by other producers: import issues are tied to a job; ML findings are written by app.ml.inference.
EXTERNAL_CATEGORIES = ("import", "ml")


def _persist(db: Session, found: dict[str, dict], scope: set[int] | None = None) -> dict[str, Any]:
    now = datetime.now(UTC)
    if scope is None:
        existing = {a.fingerprint: a for a in db.scalars(select(Anomaly))}
        candidates = existing
    else:
        candidates = {a.fingerprint: a for a in db.scalars(select(Anomaly).where(Anomaly.animal_id.in_(scope)))}
        existing = dict(candidates)
        missing = [fp for fp in found if fp not in existing]
        for i in range(0, len(missing), 5000):
            existing.update({a.fingerprint: a for a in db.scalars(select(Anomaly).where(Anomaly.fingerprint.in_(missing[i:i + 5000])))})
    new = 0
    for fp, data in found.items():
        cur = existing.get(fp)
        if cur:
            cur.last_seen_at = now
            for k in ("severity", "title", "description", "details", "animal_id", "entity_id"):
                setattr(cur, k, data[k])
            if cur.status == "obsolete":
                cur.status = "open"
        else:
            db.add(Anomaly(**data, status="open", detected_at=now, last_seen_at=now))
            new += 1
    obsolete = 0
    for fp, a in candidates.items():
        if fp not in found and a.status in ("open", "reviewed") and a.category not in EXTERNAL_CATEGORIES:
            a.status = "obsolete"
            a.resolution_note = (a.resolution_note or "") + " [не воспроизводится при повторной проверке]"
            obsolete += 1
    db.flush()
    by_sev: dict[str, int] = defaultdict(int)
    by_cat: dict[str, int] = defaultdict(int)
    for d in found.values():
        by_sev[d["severity"]] += 1
        by_cat[d["category"]] += 1
    return {"detected": len(found), "new": new, "obsolete": obsolete, "by_severity": dict(by_sev), "by_category": dict(by_cat)}
