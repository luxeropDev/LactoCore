"""Pure normalisation functions for heterogeneous farm records.

All functions are side-effect free and never raise on dirty input: they return a
normalised value (or ``None``) plus enough information for the caller to log an issue.
Raw values are always preserved separately by the pipeline.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

# ---------------------------------------------------------------- generic text helpers

_KAZ_FOLD = str.maketrans({"ә": "а", "қ": "к", "ң": "н", "ғ": "г", "ү": "у", "ұ": "у", "һ": "х", "і": "и", "ө": "о", "ё": "е"})
# Cyrillic letters that look like Latin ones (frequent in hand-typed identifiers)
_LOOKALIKE = str.maketrans({"К": "K", "Т": "T", "З": "3", "О": "0", "А": "A", "В": "B", "Е": "E", "Н": "H", "М": "M", "Р": "P", "С": "C", "Х": "X"})


def is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    if isinstance(v, str) and v.strip() in {"", "-", "—", "–", "nan", "NaN", "None", "н/д", "нет данных"}:
        return True
    try:  # pandas NaT / NA
        import pandas as pd

        if v is pd.NaT or v is pd.NA:
            return True
    except Exception:  # noqa: S110  # pragma: no cover - pandas is always installed
        pass
    return False


def clean_str(v: Any) -> str | None:
    if is_blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None


def fold(s: str) -> str:
    """Case/diacritic-insensitive key for dictionary matching (Russian + Kazakh)."""
    s = s.lower().translate(_KAZ_FOLD)
    s = re.sub(r"[^0-9a-zа-я/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_header(h: Any) -> str:
    s = clean_str(h) or ""
    s = s.lower().replace("ё", "е").replace("№", " номер ")
    s = re.sub(r"[^0-9a-zа-я%]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def inventory_key(v: Any) -> str | None:
    """Inventory numbers: '1027', 1027.0, ' 1027 ', '№1027' -> '1027'. Leading zeros kept."""
    s = clean_str(v)
    if not s:
        return None
    s = s.replace("№", "").replace(" ", "").strip()
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    return s.upper() or None


# ---------------------------------------------------------------- INZh

@dataclass(frozen=True)
class InzhResult:
    raw: str | None
    value: str | None
    status: str  # valid | repaired | malformed | missing
    note: str | None = None


def normalize_inzh(raw: Any, pattern: str = r"^KZT\d{9}$") -> InzhResult:
    """Normalise an individual identification number (ИНЖ).

    * strips spaces, dashes and dots, upper-cases, maps Cyrillic look-alikes to Latin;
    * restores a missing ``KZ`` prefix when the remainder is ``T`` + 9 digits (status *repaired*);
    * anything that still does not match the expected pattern is *malformed* and is NOT
      used for identity matching (it is kept raw for manual review).
    """
    s = clean_str(raw)
    if not s:
        return InzhResult(None, None, "missing")
    compact = re.sub(r"[\s\-_.]+", "", s).upper().translate(_LOOKALIKE)
    rx = re.compile(pattern)
    if rx.match(compact):
        note = None if compact == s else "приведён к канону (регистр/пробелы)"
        return InzhResult(s, compact, "valid", note)
    # Missing country prefix: T123456789 -> KZT123456789
    if re.fullmatch(r"T\d{9}", compact) and rx.match("KZ" + compact):
        return InzhResult(s, "KZ" + compact, "repaired", "восстановлен префикс KZ")
    # Missing KZT entirely but exactly 9 digits: ambiguous, do not repair automatically
    if re.fullmatch(r"\d{9}", compact):
        return InzhResult(s, None, "malformed", "нет префикса KZT — требуется проверка")
    if re.fullmatch(r"KZT\d{1,8}", compact):
        return InzhResult(s, None, "malformed", "усечённый номер")
    if re.fullmatch(r"KZT\d{10,}", compact):
        return InzhResult(s, None, "malformed", "лишние цифры")
    return InzhResult(s, None, "malformed", "не соответствует формату KZT + 9 цифр")


# ---------------------------------------------------------------- dates

_EXCEL_EPOCH = date(1899, 12, 30)
MIN_DATE = date(1995, 1, 1)


def parse_date(v: Any, max_date: date | None = None) -> tuple[date | None, str | None]:
    """Returns (date, error). Supports datetime, Excel serials and common RU formats."""
    if is_blank(v):
        return None, None
    max_date = max_date or date(2030, 12, 31)
    d: date | None = None
    if isinstance(v, datetime):
        d = v.date()
    elif isinstance(v, date):
        d = v
    elif hasattr(v, "to_pydatetime"):
        d = v.to_pydatetime().date()
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        if 20000 <= float(v) <= 60000:
            d = _EXCEL_EPOCH + timedelta(days=int(float(v)))
        else:
            return None, f"число {v} не является датой"
    else:
        s = str(v).strip()
        s = re.sub(r"\s*(г\.?|года)$", "", s)
        s = s.split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", s) else s
        if re.fullmatch(r"\d{5}(\.0+)?", s):
            return parse_date(float(s), max_date)
        m = re.fullmatch(r"(\d{1,2})[./\-](\d{1,2})[./\-](\d{2}|\d{4})", s)
        m2 = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
        try:
            if m:
                dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if yy < 100:
                    yy += 2000 if yy <= 69 else 1900
                d = date(yy, mm, dd)
            elif m2:
                d = date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
            else:
                return None, f"нераспознанный формат даты «{s}»"
        except ValueError:
            return None, f"некорректная дата «{s}»"
    if d < MIN_DATE or d > max_date:
        return None, f"дата {d.isoformat()} вне допустимого диапазона"
    return d, None


# ---------------------------------------------------------------- numbers

def parse_float(v: Any) -> tuple[float | None, str | None]:
    if is_blank(v):
        return None, None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        f = float(v)
    else:
        s = str(v).strip().replace(",", ".").replace(" ", "")
        s = re.sub(r"(кг|kg|%|тыс\.?)$", "", s, flags=re.I)
        try:
            f = float(s)
        except ValueError:
            return None, f"нечисловое значение «{v}»"
    if math.isnan(f) or math.isinf(f):
        return None, "пустое значение"
    return f, None


def parse_int(v: Any) -> tuple[int | None, str | None]:
    f, err = parse_float(v)
    if f is None:
        return None, err
    if not float(f).is_integer():
        return int(round(f)), f"дробное значение {f} округлено"
    return int(f), None


# ---------------------------------------------------------------- dictionaries

BREEDS: list[tuple[str, str, list[str]]] = [
    # code, canonical name, folded prefixes/aliases
    ("HOL", "Голштинская", ["голшт", "голштин", "holstein", "hol", "гол"]),
    ("BW", "Чёрно-пёстрая", ["черно пестр", "чернопестр", "ч/п", "чп", "ч п", "черно-пестр"]),
    ("SIM", "Симментальская", ["симмент", "сим"]),
    ("AYR", "Айрширская", ["айршир", "айр"]),
    ("RS", "Красная степная", ["красн степ", "красная степ", "к/с", "кс"]),
    ("JER", "Джерсейская", ["джерс", "jersey"]),
    ("ALT", "Алатауская", ["алатау"]),
    ("CROSS", "Помесь", ["помес", "кросс", "гибрид"]),
]

GROUPS: list[tuple[str, str, str, int, list[str]]] = [
    # code, name, category, sort, folded patterns (regex on folded text)
    ("RAZ", "Раздой", "lactating", 10, [r"^раздо"]),
    ("NOV", "Новотельные", "lactating", 20, [r"^новотел"]),
    ("D1", "Дойное 1", "lactating", 30, [r"^до[ий]н\w*( гр)?( номер)? ?1$", r"^1 до[ий]н"]),
    ("D2", "Дойное 2", "lactating", 40, [r"^до[ий]н\w*( гр)?( номер)? ?2$", r"^2 до[ий]н"]),
    ("DRY", "Сухостой", "dry", 50, [r"^сухост"]),
    ("HOSP", "Госпиталь", "hospital", 60, [r"^госпит", r"^больн", r"^лечеб"]),
    ("PROF", "Профилакторий", "young", 70, [r"^профилакт"]),
    ("C03", "Телята до 3 мес.", "young", 80, [r"^телят\w* (до )?(0 )?3", r"^телят\w* 0 3", r"^телята$"]),
    ("H36", "Тёлки 3–6 мес.", "heifer", 90, [r"^тел[её]?\w* 3 6", r"^телк\w* 3 6"]),
    ("H612", "Тёлки 6–12 мес.", "heifer", 100, [r"^телк\w* 6 12", r"^тел\w* 6 12"]),
    ("HBR", "Тёлки случного возраста", "heifer", 110, [r"случн", r"старш", r"^телк\w* 12", r"^телк\w* (от |старше )?1 ?(г|год)"]),
    ("NET", "Нетели", "heifer", 120, [r"^нети?ел"]),
]

# Regexes over folded text. Short tokens are anchored to word starts so that, e.g.,
# «палата» is not read as «пала» (dead).
STATUSES = {
    "active": [r"\bв стаде", r"\bактивн", r"\bдойн", r"\bна ферме", r"\bв наличии", r"^есть$"],
    "sold": [r"\bпрода", r"\bреализ"],
    "culled": [r"брак", r"\bсдан\w* на мясо", r"\bна мясо", r"\bубой"],
    "dead": [r"\bпогиб", r"\bпала\b", r"\bпал\b", r"\bпадеж", r"\bсдох"],
    "departed": [r"\bвыбыл", r"\bвыбыт"],
}
STATUS_LABELS = {"active": "В стаде", "departed": "Выбыла", "sold": "Продана", "culled": "Выбракована", "dead": "Погибла",
                 "merged": "Объединена (дубликат)"}

DEPARTURE_TYPES = {
    "sold": ["продаж", "продан", "реализ", "на племя"],
    "culled": ["выбрак", "брак", "убой", "на мясо", "мясокомб"],
    "dead": ["пад", "гибел", "погиб", "пала", "пал"],
}


def normalize_breed(v: Any) -> tuple[str | None, str | None]:
    """Returns (breed_code, canonical_name)."""
    s = clean_str(v)
    if not s:
        return None, None
    f = fold(s).replace("-", " ")
    for code, name, aliases in BREEDS:
        for a in aliases:
            fa = fold(a)
            if f == fa or f.startswith(fa) or f.replace(" ", "") == fa.replace(" ", ""):
                return code, name
    return None, None


def normalize_group(v: Any) -> tuple[str | None, str | None]:
    s = clean_str(v)
    if not s:
        return None, None
    f = fold(s.replace("–", "-").replace("—", "-")).replace("/", " ")
    f = re.sub(r"\b(группа|гр)\b", "гр", f)
    f = re.sub(r"\s+", " ", f).strip()
    for code, name, _cat, _sort, patterns in GROUPS:
        if fold(name) == f:
            return code, name
        for p in patterns:
            if re.search(p, f):
                return code, name
    return None, None


def normalize_status(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    # order matters: specific outcomes before the generic "выбыла"
    for key in ("sold", "culled", "dead", "departed", "active"):
        if any(re.search(p, f) for p in STATUSES[key]):
            return key
    return None


def normalize_departure_type(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    for key, aliases in DEPARTURE_TYPES.items():
        if any(fold(a) in f for a in aliases):
            return key
    return "other"


def normalize_sex(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    if f.startswith("телен") or f.startswith("телят"):  # «телёнок» says nothing about sex
        return None
    if f in {"ж", "жен", "f", "female", "самка", "корова", "телка", "телочка", "т", "нетель"} or f.startswith("жен") or f.startswith("тел"):
        return "F"
    if f in {"м", "муж", "m", "male", "самец", "бык", "бычок", "б"} or f.startswith("муж") or f.startswith("быч"):
        return "M"
    return None


def normalize_calf(v: Any) -> tuple[str | None, bool | None]:
    """Calving outcome cell -> (sex, alive). 'б'/'бычок' -> M, 'т'/'тёлочка' -> F, 'мёртв…' -> alive=False."""
    s = clean_str(v)
    if not s:
        return None, None
    f = fold(s)
    alive: bool | None = None
    if re.search(r"мертв|мертворожд|пал|погиб|аборт", f):
        alive = False
    sex = None
    if re.match(r"^(б|бык|бычок|быч|м|m)\b", f) or "бычок" in f:
        sex = "M"
    elif re.match(r"^(т|тел|телочка|телка|ж|f)\b", f) or "телочк" in f or "телк" in f:
        sex = "F"
    if alive is None and sex:
        alive = True
    return sex, alive


def normalize_calving_course(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    if "кесар" in f:
        return "caesarean"
    if re.search(r"тяж|трудн|патол|осложн", f):
        return "difficult"
    if re.search(r"помощ|родовспом|вспомож|ассист", f):
        return "assisted"
    if re.search(r"легк|норм|самост|без осл|благоп", f):
        return "normal"
    return None


CALVING_COURSE_LABELS = {"normal": "Лёгкий", "assisted": "С помощью", "difficult": "Тяжёлый", "caesarean": "Кесарево сечение"}


def normalize_ultrasound(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    if re.search(r"сомн|повтор|\?", s.lower()) or "сомн" in f:
        return "doubtful"
    if re.search(r"^(не |нестел|яловая|ялов|пуст|отриц|\-)", f) or "нестельн" in f or f in {"нет", "-"}:
        return "open"
    if re.search(r"стел|положит|\+|да$", f) or s.strip() == "+":
        return "pregnant"
    return None


US_LABELS = {"pregnant": "Стельная", "open": "Яловая", "doubtful": "Сомнительно"}


def normalize_semen(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    if "секс" in f:
        return "Сексированное"
    if "конв" in f or "обычн" in f or "станд" in f:
        return "Обычное"
    return s


def normalize_origin(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    if "импорт" in f or "ввоз" in f:
        return "import"
    if "покуп" in f or "закуп" in f or "приобр" in f:
        return "purchase"
    if "собств" in f or "свой" in f or "рожд" in f or "ремонт" in f:
        return "own"
    return None


ORIGIN_LABELS = {"own": "Собственное воспроизводство", "purchase": "Покупка", "import": "Импорт"}

_BULL_CODE = re.compile(r"\b([A-ZА-Я]{2}[-\s]?[A-ZА-Я]{2}[-\s]?\d{3,8})\b", re.I)


@dataclass(frozen=True)
class BullRef:
    raw: str | None
    name: str | None
    code: str | None
    key: str | None


def normalize_bull(v: Any) -> BullRef:
    """'Арлан (KZ-HO-0418)', 'KZ-HO-0418', 'ҚЫРАН' -> structured reference."""
    s = clean_str(v)
    if not s:
        return BullRef(None, None, None, None)
    code = None
    m = _BULL_CODE.search(s)
    if m:
        code = re.sub(r"[\s-]+", "", m.group(1).upper())
        code = f"{code[:2]}-{code[2:4]}-{code[4:]}"
        s_name = (s[: m.start()] + s[m.end():]).strip(" ()[],;-")
    else:
        s_name = s
    name = None
    if s_name:
        name = " ".join(w[:1].upper() + w[1:].lower() for w in s_name.split())
    key = fold(name) if name else None
    return BullRef(clean_str(v), name, code, key)


def normalize_vet_event_type(v: Any, title: str | None = None) -> str:
    f = fold(" ".join(x for x in [clean_str(v) or "", title or ""] if x))
    if "вакцин" in f or "иммуниз" in f or "привив" in f:
        return "vaccination"
    if "исслед" in f or "анализ" in f or "туберкул" in f or "проба" in f or "кров" in f:
        return "test"
    if "осмотр" in f or "обслед" in f or "диспанс" in f or "узи" in f:
        return "exam"
    if "обработ" in f or "дегельм" in f or "расчист" in f or "копыт" in f or "дезинф" in f:
        return "treatment"
    return "other"


VET_EVENT_LABELS = {"vaccination": "Вакцинация", "test": "Исследование", "exam": "Осмотр", "treatment": "Обработка", "other": "Другое"}


def diagnosis_category(v: Any) -> str | None:
    s = clean_str(v)
    if not s:
        return None
    f = fold(s)
    table = [
        ("mastitis", ["мастит"]),
        ("reproductive", ["эндометр", "метрит", "задерж", "киста", "яичник", "послед", "вагин"]),
        ("hoof", ["хромот", "копыт", "пододерм", "ламинит", "язва подошв", "дерматит"]),
        ("metabolic", ["кетоз", "ацидоз", "парез", "гипокальц", "смещен"]),
        ("respiratory", ["пневмон", "бронх", "респир"]),
        ("digestive", ["диспепс", "диаре", "энтерит", "тимпан", "гастро"]),
        ("injury", ["травм", "ушиб", "рана"]),
    ]
    for cat, keys in table:
        if any(k in f for k in keys):
            return cat
    return "other"


DIAGNOSIS_CATEGORY_LABELS = {
    "mastitis": "Мастит", "reproductive": "Репродуктивные", "hoof": "Конечности/копыта", "metabolic": "Обмен веществ",
    "respiratory": "Респираторные", "digestive": "ЖКТ", "injury": "Травмы", "other": "Прочее",
}
