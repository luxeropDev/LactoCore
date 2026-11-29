"""Workbook reader robustness (no database): header offset, merged title, duplicate/repeated headers,
hidden rows, formulas, near-miss column names, duplicate sheets, Cyrillic/whitespace variants."""
from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from app.etl.pipeline import build_preview
from app.etl.reader import read_workbook


@pytest.fixture(scope="module")
def tricky(tmp_path_factory) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "  Контрольные ДОЙКИ "
    ws["A1"] = "Контроль продуктивности, 2025"          # title row, merged across the table
    ws.merge_cells("A1:G1")
    ws.append([])                                        # blank row 2
    ws.append(["Дата контроля", "Инв. №", "Удой, кг", "Жир, %", "Жир, %", "СОМК тыс/мл", "Белок %%"])  # header row 3
    ws.append(["15.04.2025", "1027", 31.5, 3.9, 4.0, 180, 3.2])          # row 4
    ws.append(["Дата контроля", "Инв. №", "Удой, кг", "Жир, %", "Жир, %", "СОМК тыс/мл", "Белок %%"])  # row 5: repeated header
    ws.append(["16.04.2025", "1028", 28.0, 3.7, None, 150, 3.1])        # row 6 (hidden)
    ws.row_dimensions[6].hidden = True
    ws.append(["17.04.2025", "1029", "=C4*1", 3.6, None, 140, 3.0])     # row 7: formula without cached value
    ws.append(["18.04.2025", "1030", 25.0, 3.6, None, 140, 3.0, "лишнее"])  # row 8: extra unnamed column
    r2 = wb.create_sheet("Реестр")
    r2.append(["Инв. №", "ИНЖ", "Пол", "Удойность (примечание)"])
    r2.append(["1027", "KZT123456789", "Ж", "x"])
    r3 = wb.create_sheet("Реестр 2024")                 # second registry sheet: must be reported, not silently merged
    r3.append(["Инв. №", "ИНЖ"])
    r3.append(["5000", "KZT000000001"])
    p = tmp_path_factory.mktemp("rd") / "tricky.xlsx"
    wb.save(p)
    return p


def test_header_offset_and_excel_row_numbers(tricky):
    wb = read_workbook(tricky)
    milk = wb.sheets["milk"]
    assert milk.diagnostics["header_row"] == 3
    assert [r for r, _f, _raw in milk.rows] == [4, 6, 7, 8], "row numbers must point at the real Excel rows"
    assert milk.columns["date"] == "Дата контроля" and milk.columns["milk"] == "Удой, кг"


def test_duplicate_headers_do_not_overwrite_values(tricky):
    milk = read_workbook(tricky).sheets["milk"]
    assert milk.diagnostics["duplicate_headers"] == ["Жир, %"]
    raw = milk.rows[0][2]
    assert raw["Жир, %"] == 3.9 and raw["Жир, % (2)"] == 4, "second «Жир, %» column must be preserved, not lost"
    assert milk.diagnostics["unused_candidates"].get("fat") == ["Жир, % (2)"]


def test_repeated_header_hidden_rows_formulas_merged(tricky):
    d = read_workbook(tricky).sheets["milk"].diagnostics
    assert d["repeated_header_rows"] == [5]
    assert d["hidden_rows"]["rows"] == [6]
    assert d["formula_cells"] == 1 and d["formulas_without_value"] == ["C7"]
    assert d["merged_ranges"] == ["A1:G1"]
    assert d["blank_rows_skipped"] >= 0


def test_unknown_columns_get_suggestions_not_silent_mapping(tricky):
    wb = read_workbook(tricky)
    milk = wb.sheets["milk"]
    assert "protein" not in milk.columns, "a near-miss header is never auto-mapped"
    sug = {s["header"]: s["suggested_field"] for s in milk.diagnostics["mapping_suggestions"]}
    assert sug.get("Белок %%") == "protein"
    assert "Белок %%" in milk.unmapped


def test_duplicate_sheet_is_reported(tricky):
    wb = read_workbook(tricky)
    assert wb.duplicate_sheets == [{"sheet": "Реестр 2024", "type": "Реестр", "imported_sheet": "Реестр"}]
    prev = build_preview(wb)
    assert prev["duplicate_sheets"] and any(s["diagnostics"]["repeated_header_rows"] for s in prev["sheets"])
