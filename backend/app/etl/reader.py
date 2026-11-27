"""Workbook reader: detects sheets and maps heterogeneous headers to canonical fields.

Sheet and column names in farm spreadsheets drift over time («Инв. №», «Инв номер»,
«Инвентарный №»…). Each canonical field lists accepted header aliases (normalised with
``norm_header``). Unknown columns are preserved in ``raw`` and reported in the preview.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.etl.normalize import clean_str, is_blank, norm_header


@dataclass(frozen=True)
class SheetSpec:
    key: str
    title: str
    names: tuple[str, ...]
    fields: dict[str, tuple[str, ...]]
    required: tuple[str, ...]


INV = ("инв номер", "инв", "инвентарный номер", "инв номер животного", "номер животного", "инв номер коровы", "инвентарный", "инв н", "номер")
INZH = ("инж", "инж номер", "индивидуальный номер", "идентификационный номер", "rfid", "бирка инж")

SHEETS: list[SheetSpec] = [
    SheetSpec("registry", "Реестр", ("реестр", "реестр животных", "поголовье", "реестр поголовья"), {
        "inventory": INV,
        "inzh": INZH,
        "name": ("кличка", "имя", "кличка животного"),
        "sex": ("пол",),
        "breed": ("порода",),
        "birth_date": ("дата рождения", "д р", "дата рожд", "рождение"),
        "mother": ("мать инв номер", "мать", "мать инв", "номер матери", "инв номер матери"),
        "father": ("отец бык", "отец", "бык отец", "отец кличка код"),
        "origin": ("происхождение", "тип происхождения", "источник"),
        "country": ("страна происхождения", "страна"),
        "foreign_id": ("иностранный номер", "иностр номер", "зарубежный номер", "номер страны происхождения"),
        "arrival_date": ("дата поступления", "дата прибытия", "дата ввоза", "поступление"),
        "group": ("технологическая группа", "группа", "тех группа"),
        "status": ("статус", "состояние"),
        "notes": ("примечание", "примечания", "комментарий"),
    }, ("inventory",)),
    SheetSpec("inseminations", "Осеменения", ("осеменения", "осеменение", "осеменения и узи"), {
        "date": ("дата осеменения", "дата", "дата осем"),
        "inventory": INV,
        "inzh": INZH,
        "bull": ("бык", "бык производитель", "кличка быка", "код быка"),
        "semen_type": ("тип семени", "семя", "вид семени"),
        "technician": ("осеменатор", "техник", "техник осеменатор", "исполнитель"),
        "heat": ("выявление охоты", "метод выявления охоты", "охота", "способ выявления"),
        "us_date": ("дата узи", "узи дата", "дата диагностики"),
        "us_result": ("результат узи", "узи", "результат", "стельность"),
        "notes": ("примечание", "комментарий"),
    }, ("date", "inventory")),
    SheetSpec("calvings", "Отёлы", ("отелы", "отёлы", "отел"), {
        "date": ("дата отела", "дата", "дата отёла"),
        "inventory": INV,
        "inzh": INZH,
        "lactation": ("номер лактации", "лактация", "н лактации"),
        "course": ("ход отела", "ход отёла", "тип отела", "течение отела"),
        "calf": ("приплод", "пол теленка", "пол телёнка", "исход", "теленок"),
        "calf_weight": ("вес теленка кг", "вес теленка", "вес телёнка кг", "вес"),
        "calf_inventory": ("инв номер теленка", "инв теленка", "номер теленка"),
        "notes": ("примечание", "осложнения", "комментарий"),
    }, ("date", "inventory")),
    SheetSpec("milk", "Контрольные дойки", ("контрольные дойки", "контрольная дойка", "дойки", "продуктивность"), {
        "date": ("дата контроля", "дата", "дата дойки"),
        "inventory": INV,
        "inzh": INZH,
        "milk": ("удой кг", "удой", "надой кг", "надой"),
        "fat": ("жир %", "жир", "мдж", "жир, %"),
        "protein": ("белок %", "белок", "мдб"),
        "scc": ("сомк тыс мл", "сомк", "соматические клетки", "скс", "сомк тыс"),
        "lactation": ("лактация", "номер лактации"),
    }, ("date", "inventory")),
    SheetSpec("vet", "Ветжурнал", ("ветжурнал", "ветеринарный журнал", "журнал лечения", "вет журнал"), {
        "date": ("дата", "дата обращения", "дата лечения"),
        "inventory": INV,
        "inzh": INZH,
        "diagnosis": ("диагноз",),
        "treatment": ("лечение", "схема лечения"),
        "medication": ("препарат", "препараты", "лекарство"),
        "dose": ("доза", "дозировка"),
        "duration": ("курс дн", "курс", "длительность", "дней"),
        "vet": ("ветврач", "врач", "исполнитель"),
        "outcome": ("исход", "результат"),
        "notes": ("примечание", "комментарий"),
    }, ("date", "inventory")),
    SheetSpec("vet_events", "Ветмероприятия", ("ветмероприятия", "ветеринарные мероприятия", "мероприятия", "вакцинации"), {
        "date": ("дата",),
        "title": ("мероприятие", "наименование", "название"),
        "kind": ("вид", "тип", "вид мероприятия"),
        "product": ("препарат", "вакцина"),
        "group": ("группа", "технологическая группа"),
        "inventory": INV,
        "count": ("кол во голов", "количество голов", "голов"),
        "responsible": ("ответственный", "исполнитель", "ветврач"),
        "notes": ("примечание",),
    }, ("date", "title")),
    SheetSpec("movements", "Перемещения", ("перемещения", "переводы", "движение"), {
        "date": ("дата", "дата перевода"),
        "inventory": INV,
        "inzh": INZH,
        "from_group": ("из группы", "откуда", "прежняя группа"),
        "to_group": ("в группу", "куда", "новая группа"),
        "responsible": ("ответственный", "исполнитель"),
        "reason": ("причина", "основание", "примечание"),
    }, ("date", "inventory", "to_group")),
    SheetSpec("departures", "Выбытие", ("выбытие", "выбытия", "выбывшие"), {
        "date": ("дата выбытия", "дата"),
        "inventory": INV,
        "inzh": INZH,
        "kind": ("вид выбытия", "тип выбытия", "вид", "причина выбытия тип"),
        "reason": ("причина", "причина выбытия"),
        "destination": ("покупатель место", "покупатель", "куда", "место"),
        "weight": ("живая масса кг", "живая масса", "вес кг", "вес"),
    }, ("date", "inventory")),
    SheetSpec("bulls", "Быки", ("быки", "быки производители", "справочник быков"), {
        "code": ("код", "код быка", "номер", "идентификатор"),
        "name": ("кличка", "имя"),
        "breed": ("порода",),
        "country": ("страна",),
        "notes": ("примечание",),
    }, ()),
]
SPEC_BY_KEY = {s.key: s for s in SHEETS}


@dataclass
class SheetData:
    spec: SheetSpec
    sheet_name: str
    columns: dict[str, str]  # canonical field -> original header
    unmapped: list[str]
    missing_required: list[str]
    rows: list[tuple[int, dict[str, Any], dict[str, Any]]] = field(default_factory=list)  # (excel_row, fields, raw)


@dataclass
class WorkbookData:
    sheets: dict[str, SheetData]
    unknown_sheets: list[str]
    legend_sheets: list[str]
    missing_sheets: list[str]
    file_hash: str


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_safe(v: Any) -> Any:
    if is_blank(v):
        return None
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


def row_hash(sheet_key: str, raw: dict[str, Any]) -> str:
    payload = json.dumps({k: raw[k] for k in sorted(raw)}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(f"{sheet_key}|{payload}".encode()).hexdigest()


def _match_sheet(name: str) -> SheetSpec | None:
    n = norm_header(name)
    for spec in SHEETS:
        if n in spec.names or norm_header(spec.title) == n:
            return spec
    for spec in SHEETS:  # prefix match ("Реестр 2024")
        if any(n.startswith(a) for a in spec.names):
            return spec
    return None


def _find_header_row(df: pd.DataFrame, spec: SheetSpec) -> int:
    """Header is not always on the first row: pick the row within the first 10 matching most aliases."""
    best, best_score = 0, -1
    aliases = {a for al in spec.fields.values() for a in al}
    for i in range(min(10, len(df))):
        score = sum(1 for v in df.iloc[i].tolist() if norm_header(v) in aliases)
        if score > best_score:
            best, best_score = i, score
    return best


def _map_columns(headers: list[str], spec: SheetSpec) -> tuple[dict[str, int], list[str]]:
    normed = [norm_header(h) for h in headers]
    mapping: dict[str, int] = {}
    used: set[int] = set()
    # exact alias matches first, in field order, so "инв номер теленка" is not taken by "inventory"
    for fld, aliases in spec.fields.items():
        for i, h in enumerate(normed):
            if i not in used and h in aliases:
                mapping[fld] = i
                used.add(i)
                break
    unmapped = [headers[i] for i in range(len(headers)) if i not in used and clean_str(headers[i])]
    return mapping, unmapped


def read_workbook(path: Path) -> WorkbookData:
    xls = pd.ExcelFile(path, engine="openpyxl")
    sheets: dict[str, SheetData] = {}
    unknown, legend = [], []
    for name in xls.sheet_names:
        spec = _match_sheet(name)
        if spec is None:
            (legend if "легенд" in name.lower() or "описан" in name.lower() or "справк" in name.lower() else unknown).append(name)
            continue
        if spec.key in sheets:
            unknown.append(name)
            continue
        df = pd.read_excel(xls, sheet_name=name, header=None, dtype=object)
        hdr = _find_header_row(df, spec) if len(df) else 0
        headers = [clean_str(h) or f"Столбец {i + 1}" for i, h in enumerate(df.iloc[hdr].tolist())] if len(df) else []
        mapping, unmapped = _map_columns(headers, spec)
        missing = [f for f in spec.required if f not in mapping]
        sd = SheetData(spec, name, {f: headers[i] for f, i in mapping.items()}, unmapped, missing)
        for ridx in range(hdr + 1, len(df)):
            values = df.iloc[ridx].tolist()
            if all(is_blank(v) for v in values):
                continue
            raw = {headers[i]: _json_safe(v) for i, v in enumerate(values) if i < len(headers)}
            fields = {f: (values[i] if i < len(values) else None) for f, i in mapping.items()}
            sd.rows.append((ridx + 1, fields, raw))  # excel row numbers are 1-based
        sheets[spec.key] = sd
    missing_sheets = [s.title for s in SHEETS if s.key not in sheets]
    return WorkbookData(sheets, unknown, legend, missing_sheets, file_sha256(path))
