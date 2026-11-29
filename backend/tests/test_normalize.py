from datetime import date, datetime

import pytest

from app.etl import normalize as N


@pytest.mark.parametrize(
    "raw,value,status",
    [
        ("KZT198581599", "KZT198581599", "valid"),
        ("KZ T1 98581599", "KZT198581599", "valid"),  # embedded spaces
        ("kzt198581599", "KZT198581599", "valid"),  # lowercase prefix
        ("КZТ198581599", "KZT198581599", "valid"),  # Cyrillic look-alikes
        ("T126346630", "KZT126346630", "repaired"),  # missing KZ prefix
        ("KZT12634", None, "malformed"),  # truncated
        ("126346630", None, "malformed"),  # no prefix at all -> never auto-repaired
        ("", None, "missing"),
        (None, None, "missing"),
        ("проверить", None, "malformed"),
    ],
)
def test_inzh_normalisation(raw, value, status):
    r = N.normalize_inzh(raw)
    assert r.value == value
    assert r.status == status
    if raw:
        assert r.raw == raw.strip()  # raw value is preserved for audit


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("12.03.2022", date(2022, 3, 12)),
        ("12.03.22", date(2022, 3, 12)),
        ("12/03/2022", date(2022, 3, 12)),
        ("2022-03-12", date(2022, 3, 12)),
        (44632, date(2022, 3, 12)),  # Excel serial
        (44632.0, date(2022, 3, 12)),
        (datetime(2022, 3, 12, 10, 30), date(2022, 3, 12)),
        ("12.03.2022 г.", date(2022, 3, 12)),
    ],
)
def test_parse_date_formats(raw, expected):
    d, err = N.parse_date(raw)
    assert err is None
    assert d == expected


@pytest.mark.parametrize("raw", ["31.02.2023", "abc", "12.13.2022", 5, "01.01.1900"])
def test_parse_date_invalid(raw):
    d, err = N.parse_date(raw)
    assert d is None and err


def test_blank_date_is_not_an_error():
    assert N.parse_date(None) == (None, None)
    assert N.parse_date("  ") == (None, None)


@pytest.mark.parametrize("raw", ["голштинская", "Голштинская", "голшт.", "ГОЛШТИНСКАЯ"])
def test_breed_holstein(raw):
    assert N.normalize_breed(raw) == ("HOL", "Голштинская")


@pytest.mark.parametrize("raw", ["Чёрно-пёстрая", "Черно-пестрая", "черно-пестр.", "ч/п", "Ч/П"])
def test_breed_black_white(raw):
    assert N.normalize_breed(raw)[1] == "Чёрно-пёстрая"


def test_unknown_breed():
    assert N.normalize_breed("Неведомая") == (None, None)


@pytest.mark.parametrize(
    "raw,name",
    [
        ("Дойное 1", "Дойное 1"),
        ("Дойн.1", "Дойное 1"),
        ("Дойная гр. 1", "Дойное 1"),
        ("Дойная группа 2", "Дойное 2"),
        ("Сухостой", "Сухостой"),
        ("Сухостойные", "Сухостой"),
        ("Телята 0-3", "Телята до 3 мес."),
        ("Телки 3-6 мес", "Тёлки 3–6 мес."),
        ("тёлки 6-12", "Тёлки 6–12 мес."),
        ("Телки случн. возраста", "Тёлки случного возраста"),
        ("Тёлки старшего возраста", "Тёлки случного возраста"),  # legacy name → same canonical group
        ("Нетиели", "Нетели"),
        ("1 дойная", "Дойное 1"),
        ("Нетель", "Нетели"),
        ("Больничная", "Госпиталь"),
    ],
)
def test_group_aliases(raw, name):
    assert N.normalize_group(raw)[1] == name


def test_group_unknown_is_not_guessed():
    assert N.normalize_group("Карантин") == (None, None)


@pytest.mark.parametrize(
    "raw,name,code",
    [
        ("Арлан", "Арлан", None),
        ("KZ-HO-0418", None, "KZ-HO-0418"),
        ("Арлан (KZ-HO-0418)", "Арлан", "KZ-HO-0418"),
        ("ҚЫРАН", "Қыран", None),
        ("Қыран", "Қыран", None),
        ("kz ho 0418", None, "KZ-HO-0418"),
    ],
)
def test_bull_reference(raw, name, code):
    r = N.normalize_bull(raw)
    assert r.name == name and r.code == code


def test_bull_match_key_folds_kazakh_letters():
    assert N.normalize_bull("ҚЫРАН").key == N.normalize_bull("Кыран").key


@pytest.mark.parametrize(
    "raw,sex,alive",
    [("б", "M", True), ("бычок", "M", True), ("т", "F", True), ("тёлочка", "F", True), ("т (мертв.)", "F", False), ("", None, None)],
)
def test_calving_outcome(raw, sex, alive):
    assert N.normalize_calf(raw) == (sex, alive)


@pytest.mark.parametrize(
    "raw,status",
    [("В стаде", "active"), ("в СТАДЕ", "active"), ("Продана", "sold"), ("Выбракована", "culled"), ("Пала", "dead"), ("Погибла", "dead"), ("выбыла", "departed")],
)
def test_status(raw, status):
    assert N.normalize_status(raw) == status


def test_inventory_key():
    assert N.inventory_key(1027.0) == "1027"
    assert N.inventory_key(" №1027 ") == "1027"
    assert N.inventory_key(None) is None


def test_numbers_with_comma():
    assert N.parse_float("3,85") == (3.85, None)
    assert N.parse_float("abc")[0] is None


def test_ultrasound_results():
    assert N.normalize_ultrasound("стельная") == "pregnant"
    assert N.normalize_ultrasound("+") == "pregnant"
    assert N.normalize_ultrasound("не стельная") == "open"
    assert N.normalize_ultrasound("яловая") == "open"
