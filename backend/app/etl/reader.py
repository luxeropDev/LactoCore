"""Workbook reader: detects sheets and maps heterogeneous headers to canonical fields.

Sheet and column names in farm spreadsheets drift over time («Инв. №», «Инв номер»,
«Инвентарный №»…). Each canonical field lists accepted header aliases (normalised with
``norm_header``). Unknown columns are preserved in ``raw`` and reported in the preview.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.etl.normalize import clean_str, is_blank, norm_header

log = logging.getLogger("lactocore.etl.reader")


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
    diagnostics: dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkbookData:
    sheets: dict[str, SheetData]
    unknown_sheets: list[str]
    legend_sheets: list[str]
    missing_sheets: list[str]
    file_hash: str
    duplicate_sheets: list[dict[str, str]] = field(default_factory=list)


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


def _dedupe_headers(headers: list[str]) -> tuple[list[str], list[str]]:
    """Two columns with the same title must not overwrite each other in ``raw``: the second becomes «X (2)»."""
    seen: dict[str, int] = {}
    out, dups = [], []
    for h in headers:
        k = norm_header(h)
        if k in seen:
            seen[k] += 1
            out.append(f"{h} ({seen[k]})")
            dups.append(h)
        else:
            seen[k] = 1
            out.append(h)
    return out, sorted(set(dups))


def _map_columns(headers: list[str], spec: SheetSpec) -> tuple[dict[str, int], list[str], dict[str, Any]]:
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
    unmapped = [headers[i] for i in range(len(headers)) if i not in used and clean_str(headers[i]) and not headers[i].startswith("Столбец ")]
    # diagnostics: never silent about columns we did not use or could have used differently
    ambiguous = []
    for i, h in enumerate(normed):
        flds = [f for f, al in spec.fields.items() if h in al]
        if len(flds) > 1:
            ambiguous.append({"header": headers[i], "fields": flds, "used_as": next((f for f, j in mapping.items() if j == i), None)})
    base = [norm_header(re.sub(r" \(\d+\)$", "", h)) for h in headers]  # «Жир, % (2)» is a candidate for the same field
    alternates = {f: [headers[i] for i, h in enumerate(base) if i != j and h in spec.fields[f]] for f, j in mapping.items()}
    alternates = {f: v for f, v in alternates.items() if v}
    all_aliases = {a: f for f, al in spec.fields.items() for a in al}
    suggestions = []
    for h in unmapped:
        close = difflib.get_close_matches(norm_header(h), list(all_aliases), n=1, cutoff=0.75)
        if close and all_aliases[close[0]] not in mapping:
            suggestions.append({"header": h, "suggested_field": all_aliases[close[0]], "matched_alias": close[0]})
    return mapping, unmapped, {"ambiguous_headers": ambiguous, "unused_candidates": alternates, "mapping_suggestions": suggestions}


def _is_repeated_header(values: list, header_norm: list[str]) -> bool:
    """A copy of the header row inside the data (sheets pasted together) — not a data row."""
    hits = sum(1 for v, h in zip(values, header_norm) if h and not is_blank(v) and norm_header(v) == h)
    return hits >= max(2, int(0.6 * sum(1 for h in header_norm if h)))


def _structure(path: Path) -> dict[str, dict[str, Any]]:
    """Hidden rows/columns, merged cells and formulas (values are read from the cached results)."""
    from openpyxl import load_workbook

    out: dict[str, dict[str, Any]] = {}
    try:
        wb = load_workbook(path, data_only=False, read_only=False)
    except Exception as e:  # never block an import because of the diagnostic pass
        log.warning("workbook structure scan failed: %s", e)
        return out
    for ws in wb.worksheets:
        hidden_rows = sorted(r for r, d in ws.row_dimensions.items() if d.hidden)
        hidden_cols = sorted(c for c, d in ws.column_dimensions.items() if d.hidden)
        formulas = []
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f":
                    formulas.append(c.coordinate)
        out[ws.title] = {"hidden_rows": hidden_rows, "hidden_columns": hidden_cols, "merged_ranges": [str(m) for m in ws.merged_cells.ranges],
                         "formula_cells": formulas, "sheet_hidden": ws.sheet_state != "visible"}
    wb.close()
    return out


def read_workbook(path: Path) -> WorkbookData:
    xls = pd.ExcelFile(path, engine="openpyxl")
    struct = _structure(path)
    sheets: dict[str, SheetData] = {}
    unknown, legend, duplicate_sheets = [], [], []
    for name in xls.sheet_names:
        spec = _match_sheet(name)
        if spec is None:
            (legend if "легенд" in name.lower() or "описан" in name.lower() or "справк" in name.lower() else unknown).append(name)
            continue
        if spec.key in sheets:
            unknown.append(name)
            duplicate_sheets.append({"sheet": name, "type": spec.title, "imported_sheet": sheets[spec.key].sheet_name})
            continue
        df = pd.read_excel(xls, sheet_name=name, header=None, dtype=object)
        hdr = _find_header_row(df, spec) if len(df) else 0
        headers = [clean_str(h) or f"Столбец {i + 1}" for i, h in enumerate(df.iloc[hdr].tolist())] if len(df) else []
        headers, dup_headers = _dedupe_headers(headers)
        mapping, unmapped, mdiag = _map_columns(headers, spec)
        missing = [f for f in spec.required if f not in mapping]
        sd = SheetData(spec, name, {f: headers[i] for f, i in mapping.items()}, unmapped, missing)
        header_norm = [norm_header(h) if not h.startswith("Столбец ") else "" for h in headers]
        repeated, blank_rows = [], 0
        for ridx in range(hdr + 1, len(df)):
            values = df.iloc[ridx].tolist()
            if all(is_blank(v) for v in values):
                blank_rows += 1
                continue
            if _is_repeated_header(values, header_norm):
                repeated.append(ridx + 1)
                continue
            raw = {headers[i]: _json_safe(v) for i, v in enumerate(values) if i < len(headers)}
            fields = {f: (values[i] if i < len(values) else None) for f, i in mapping.items()}
            sd.rows.append((ridx + 1, fields, raw))  # excel row numbers are 1-based
        st = struct.get(name, {})
        data_rows = {r for r, _f, _raw in sd.rows}
        hidden = [r for r in st.get("hidden_rows", []) if r in data_rows]
        # a formula whose cached value is empty arrives as a blank cell: report it, never guess the value
        empty_formulas = []
        for coord in st.get("formula_cells", []):
            col = "".join(ch for ch in coord if ch.isalpha())
            row = int("".join(ch for ch in coord if ch.isdigit()))
            ci = _col_index(col)
            if 0 <= row - 1 < len(df) and ci < df.shape[1] and is_blank(df.iat[row - 1, ci]):
                empty_formulas.append(coord)
        sd.diagnostics = {
            "header_row": hdr + 1, "duplicate_headers": dup_headers, **mdiag,
            "repeated_header_rows": repeated, "blank_rows_skipped": blank_rows,
            "hidden_rows": {"count": len(hidden), "rows": hidden[:30], "note": "скрытые строки импортируются как обычные"} if hidden else None,
            "hidden_columns": st.get("hidden_columns") or None,
            "merged_ranges": st.get("merged_ranges", [])[:20] or None,
            "formula_cells": len(st.get("formula_cells", [])),
            "formulas_without_value": empty_formulas[:30] or None,
            "sheet_hidden": st.get("sheet_hidden", False),
        }
        sheets[spec.key] = sd
    missing_sheets = [s.title for s in SHEETS if s.key not in sheets]
    return WorkbookData(sheets, unknown, legend, missing_sheets, file_sha256(path), duplicate_sheets)


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1
