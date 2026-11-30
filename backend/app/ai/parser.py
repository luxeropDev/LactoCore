"""Deterministic Russian-language intent parser (works without any external LLM)."""
from __future__ import annotations

import re
from datetime import date

GROUP_PATTERNS = [
    (r"раздо", "Раздой"), (r"новотел", "Новотельные"), (r"до[ий]н\w*\s*(гр\w*\.?\s*)?(№\s*)?1\b", "Дойное 1"),
    (r"до[ий]н\w*\s*(гр\w*\.?\s*)?(№\s*)?2\b", "Дойное 2"), (r"сухост", "Сухостой"), (r"госпитал|больничн", "Госпиталь"),
    (r"профилакт", "Профилакторий"), (r"телят", "Телята до 3 мес."), (r"3\s*[-–—]\s*6", "Тёлки 3–6 мес."),
    (r"6\s*[-–—]\s*12", "Тёлки 6–12 мес."), (r"случн|старш\w* возраст", "Тёлки случного возраста"), (r"нети?ел", "Нетели"),
]


def find_group(t: str) -> str | None:
    for pat, name in GROUP_PATTERNS:
        if re.search(pat, t):
            return name
    return None


def find_days(t: str) -> int | None:
    m = re.search(r"(\d+)\s*(дн|день|дня|сут)", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*(недел)", t)
    if m:
        return int(m.group(1)) * 7
    m = re.search(r"(\d+)\s*(месяц|мес)", t)
    if m:
        return int(m.group(1)) * 30
    if re.search(r"недел", t):
        return 7
    if re.search(r"квартал", t):
        return 90
    if re.search(r"полгода|пол года", t):
        return 182
    if re.search(r"месяц", t):
        return 30
    if re.search(r"\bгод\b|за год", t):
        return 365
    return None


def find_year(t: str) -> int | None:
    m = re.search(r"\b(20\d{2})\b", t)
    if m:
        return int(m.group(1))
    return None


def parse(question: str, as_of: date) -> tuple[str, dict] | None:
    t = question.lower().replace("ё", "е").strip()
    group = find_group(t)
    year = find_year(t)
    if re.search(r"текущ\w* год|этом году|в этом год|сего года", t):
        year = as_of.year
    if re.search(r"прошл\w* год", t):
        year = as_of.year - 1
    days = find_days(t)

    ext = _parse_extended(t, days)
    if ext:
        return ext
    if re.search(r"огранич|запрет\w* .*молок|выдерж|каренц|молок\w* .*лечен", t):
        return "active_restrictions", {}
    if re.search(r"соматич|сомк|скс\b", t):
        m = re.search(r"(\d{3,4})", t)
        return "high_scc", {"threshold": int(m.group(1))} if m and 50 <= int(m.group(1)) <= 5000 and not year else {}
    if re.search(r"оплодотвор|стельност\w* .*(процент|доля|коэфф)|результативност", t):
        return "conception_rate", {"year": year}
    if re.search(r"повтор\w* (инв|номер)|одинаков\w* (инв|номер)|повторно использ\w* (инв|номер)|дубл\w* (инв|номер)|(инв\w*|номер\w*) .*повтор", t):
        return "reused_inventory", {}
    period = {"year": year} if year else {"days": days or (30 if re.search(r"недавн|последн|свеж", t) else None)}
    if re.search(r"осеменен|осеменил|осеменен[аы]", t) and re.search(r"сколько|количеств|число|скольк", t):
        return "insemination_count", {"year": year, "days": None if year else days}
    if re.search(r"осемен", t) and re.search(r"как\w+|покаж|списк|кто|котор", t):
        return "recent_inseminations", {**period, "days": period.get("days") or (None if year else 30)}
    if re.search(r"бык|производител", t) and re.search(r"использ|чаще|популяр|сколько", t):
        return "bull_usage", {"year": year}
    if re.search(r"осложн|тяжел\w* отел|трудн\w* отел|кесар", t):
        return "calving_complications", {"last_only": not re.search(r"все|любом|когда-либо|за все", t)}
    if re.search(r"родослов|без (матери|отца)|неизвестн\w* (мать|отец|родител)", t):
        return "missing_pedigree", {}
    if re.search(r"неполн|противореч|пропуск|недостающ|ошибк\w* в данных|качеств\w* данных", t):
        return "incomplete_history", {}
    if re.search(r"перемещ|переведен|перевед|перевод|поступил\w* в", t) and group:
        return "moved_to_group", {"group": group, "days": days or 30}
    if re.search(r"отел|отелил", t) and not re.search(r"осложн", t):
        if re.search(r"сколько|количеств|число", t):
            return "calving_count", {"year": year, "days": None if year else days}
        return "recent_calvings", {"year": year, "days": None if year else (days or 30)}
    if re.search(r"перемещ|переведен|перевод|перевел", t) and not group:
        return "recent_movements", {"year": year, "days": None if year else (days or 30)}
    if re.search(r"выбраков|брак", t):
        return "departures", {"type": "culled", "year": year}
    if re.search(r"продан|продаж|реализ", t):
        return "departures", {"type": "sold", "year": year}
    if re.search(r"\bпал[аио]?\b|падеж|погиб", t):
        return "departures", {"type": "dead", "year": year}
    if re.search(r"выбыл|выбыти", t):
        return "departures", {"type": None, "year": year}
    if re.search(r"мастит", t):
        return "diagnoses", {"category": "mastitis", "year": year}
    if re.search(r"диагноз|заболеван|болезн|болел", t):
        return "diagnoses", {"category": None, "year": year}
    if re.search(r"лучш|топ|самы\w* высок\w* удо|рекорд|больше всего молок", t):
        m = re.search(r"(\d+)", t)
        return "top_milk", {"limit": min(int(m.group(1)), 50) if m and not year else 10}
    if re.search(r"статус", t):
        return "status_counts", {}
    if group and re.search(r"сколько|количеств|число|голов", t):
        return "count_by_group", {"group": group}
    if re.search(r"по группам|распредел|структур\w* стада|кажд\w* групп", t):
        return "group_distribution", {}
    if group:
        return "list_group", {"group": group}
    m = re.search(r"\b(kz\s?t?\s?\d[\d\s]{5,}|t\d{9}|\d{3,6})\b", t)
    if m and re.search(r"найд|покаж|коров|животн|инв|номер|инж|кто", t):
        return "find_animal", {"query": re.sub(r"\s+", "", m.group(1)).upper() if not m.group(1).isdigit() else m.group(1)}
    m = re.search(r"(?:кличк\w*|корову|корова)\s+([А-ЯЁA-Z][а-яёa-z]+)", question)
    if m:
        return "find_animal", {"query": m.group(1)}
    if re.search(r"сколько\s+(всего\s+)?(животн|голов|коров)", t):
        return "status_counts", {}
    return None


ORDINALS = {"перв": 1, "втор": 2, "трет": 3, "четверт": 4, "пят": 5, "шест": 6}


def find_lactation(t: str) -> int | None:
    m = re.search(r"(\d{1,2})\s*-?\s*(?:[йяю]|ой|ей)?\s+лактац", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(перв|втор|трет|четверт|пят|шест)\w*\s+лактац", t)
    return ORDINALS[m.group(1)] if m else None


def _parse_extended(t: str, days: int | None) -> tuple[str, dict] | None:
    """Analytical / ML / follow-up questions (checked before the generic rules)."""
    if re.search(r"требу\w* внимани|внимани\w* сегодня|что (нужно )?сделать сегодня|задач\w* на сегодня|сегодня .*(задач|внимани)", t):
        return "attention_today", {}
    m = re.search(r"\b(kz\s?t?\s?\d[\d\s]{5,}|t\d{9}|\d{3,6})\b", t)
    if re.search(r"объясн|почему модел|результат\w* модел|что (говорит|показывает) модел", t):
        return ("ml_explain", {"query": re.sub(r"\s+", "", m.group(1)).upper() if not m.group(1).isdigit() else m.group(1)}) if m else None
    if re.search(r"риск\w* (мастит|вымен)|осмотр\w* вымен|сигнал\w* модел", t):
        return "ml_udder_risk", {}
    if re.search(r"прогноз", t):
        return "ml_forecast", {}
    if re.search(r"необычн\w* (динамик|продуктив|удо)|аномал\w* (удо|продукт|динамик|дое)|странн\w* динамик|ml.?аномал", t):
        return "ml_anomalies", {}
    if re.search(r"паден\w* удо|снижен\w* удо|упал\w* удо|удо\w* (упал|снизил|сниж)", t):
        p = re.search(r"(\d{1,2})\s*%", t)
        return "yield_drop", {"min_drop_pct": int(p.group(1))} if p else {}
    if re.search(r"контрол\w* (после осемен|стельн)|узи после|проверк\w* стельн|(должн|нужн)\w* .*(узи|контрол\w* стельн|контрол\w* после)|ждут узи", t):
        return "pregnancy_check_due", {}
    if re.search(r"unresolved|неразреш\w* идент|неопознан|не\s+опознан|не связан\w* с животн|нераспознан\w* (идент|номер|запис)|на ручной проверк", t):
        return "unresolved_identifiers", {}
    milk = re.search(r"удо|продуктив|надо|молок", t)
    if milk and re.search(r"пород", t):
        return "milk_by_breed", {"days": days or 30}
    if milk and re.search(r"по группам|групп\w* .*(удо|продуктив)|в каждой групп", t):
        return "milk_by_group", {"days": days or 30}
    if re.search(r"лактац", t) and (milk or re.search(r"сравн", t)):
        return "milk_by_lactation", {"lactation": find_lactation(t), "days": days or 30}
    return None
