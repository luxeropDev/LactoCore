"""Test configuration.

Unit tests need nothing. Integration tests (marked ``db``) need a disposable PostgreSQL
database given by TEST_DATABASE_URL (default: local dev instance on port 5433). They are
skipped automatically when the database is unreachable.
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://lactocore@localhost:5433/lactocore_test")
os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-42")
os.environ["SEED_DEMO"] = "false"


def _db_available() -> bool:
    try:
        import psycopg

        url = TEST_DB.replace("postgresql+psycopg://", "postgresql://")
        base, _, name = url.rpartition("/")
        with psycopg.connect(base + "/postgres", autocommit=True, connect_timeout=3) as c:
            exists = c.execute("select 1 from pg_database where datname=%s", (name,)).fetchone()
            if not exists:
                c.execute(f'create database "{name}"')
        return True
    except Exception:
        return False


DB_OK = _db_available()


def pytest_collection_modifyitems(config, items):
    if DB_OK:
        return
    if os.environ.get("REQUIRE_DB"):  # CI: a missing database is a failure, not a silent skip
        raise pytest.UsageError(f"REQUIRE_DB is set but PostgreSQL test database is unavailable ({TEST_DB})")
    skip = pytest.mark.skip(reason=f"PostgreSQL test database unavailable ({TEST_DB})")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


def build_workbook(path: Path) -> Path:
    """Small workbook with the exact tricky cases from the case brief."""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, headers, rows):
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in rows:
            ws.append(r)

    sheet("Реестр", ["Инв. №", "ИНЖ", "Кличка", "Пол", "Порода", "Дата рождения", "Мать (инв. №)", "Отец (бык)", "Происхождение", "Технологическая группа", "Статус", "Примечание"], [
        [1027, "KZ T1 98581599", "Старая", "Ж", "голшт.", "04.04.2018", None, "Арлан", "собственное", None, "Выбракована", None],     # holder #1 of 1027
        ["1027", "kzt222222222", "Новая", "ж", "ч/п", datetime(2023, 1, 10), None, "ҚЫРАН", "собственное", "Дойн.1", "В стаде", None],  # holder #2
        ["2001", "T126346630", "Префикс", "Ж", "Голштинская", "12/05/21", "1027", "KZ-HO-0418", "собственное", "Дойная гр. 1", "В стаде", None],  # repaired INZh; mother=1027 @2021 → Старая
        ["2002", "KZT12345", "Усечённая", "Ж", "голштинская", "01.02.2021", None, None, "покупка", "Сухостойные", "В стаде", "проверить ИНЖ"],
        ["2003", "KZT333333333", "Дубль-А", "Ж", "голштинская", "01.03.2021", None, None, "собственное", "Дойное 2", "В стаде", None],
        ["2004", "KZT333333333", "Дубль-Б", "Ж", "голштинская", "05.06.2021", None, None, "собственное", "Дойное 2", "В стаде", None],  # duplicate INZh, different animal
        ["2005", "KZT444444444", "Конфликт", "Ж", "голштинская", "01.01.2020", None, None, "собственное", "Дойное 1", "В стаде", None],  # active but has departure
        ["2006", "KZT555555555", "Безвыбытия", "Ж", "голштинская", "01.01.2019", None, None, "собственное", None, "Продана", None],  # sold w/o departure
        ["2006", "KZT555555555", "Безвыбытия", "Ж", "голштинская", "01.01.2019", None, None, "собственное", None, "Продана", None],  # exact duplicate row
    ])
    sheet("Выбытие", ["Дата выбытия", "Инв. №", "ИНЖ", "Вид выбытия", "Причина"], [
        ["01.06.2022", "1027", None, "брак", "Возраст"],
        ["15.03.2024", "2005", "KZT444444444", "продажа", "Продажа"],
    ])
    sheet("Осеменения", ["Дата осеменения", "Инв. №", "Бык", "Тип семени", "Осеменатор", "Дата УЗИ", "Результат УЗИ"], [
        ["01.03.2022", "1027", "Арлан (KZ-HO-0418)", "обычное", "Иванова", "05.04.2022", "+"],   # → Старая
        ["20.05.2024", "1027", "ҚЫРАН", "сексированное", "Иванова", "25.06.2024", "стельная"],    # → Новая
        ["01.09.2022", "1027", "Арлан", "обычное", "Иванова", None, None],                       # gap → ambiguous
        ["10.10.2024", "9999", "Неизвестный бык", "обычное", "Иванова", None, None],             # unresolved
    ])
    sheet("Отёлы", ["Дата отёла", "Инв. №", "№ лактации", "Ход отёла", "Приплод", "Вес телёнка, кг", "Инв. № телёнка", "Примечание"], [
        ["01.03.2025", "1027", 1, "тяжёлый", "б", 38, None, "Двойня"],
        ["01.03.2025", "1027", 1, "тяжёлый", "т (мертв.)", 30, None, "Двойня"],
    ])
    sheet("Контрольные дойки", ["Дата контроля", "Инв. №", "Удой, кг", "Жир, %", "Белок, %", "СОМК, тыс./мл"], [
        ["15.04.2025", "1027", 31.5, "3,9", 3.2, 180],
        ["15.05.2025", "1027", 315, 3.8, 3.1, 450],  # misplaced decimal → invalid
    ])
    sheet("Ветжурнал", ["Дата", "Инв. №", "Диагноз", "Лечение", "Препарат", "Курс, дн.", "Ветврач"], [
        ["10.05.2025", "1027", "Клинический мастит", "Интрацистернально", None, 3, "Жумабаев"],  # missing medication
        ["10.05.2023", "1027", "Хромота", "Расчистка", "Кобактан", 3, "Жумабаев"],            # → Новая (after 2023-01-10)
    ])
    sheet("Перемещения", ["Дата", "Инв. №", "Из группы", "В группу", "Ответственный"], [
        ["01.03.2025", "1027", "Нетели", "Новотельные", "Смирнов"],
        ["20.03.2025", "1027", "Новотельные", "Дойн.1", "Смирнов"],
    ])
    sheet("Ветмероприятия", ["Дата", "Мероприятие", "Вид", "Препарат", "Группа"], [["01.04.2025", "Вакцинация против ящура", "вакцинация", "Вакцина", "Дойное 1"]])
    sheet("Быки", ["Код", "Кличка", "Порода", "Страна"], [["KZ-HO-0418", "Арлан", "голшт.", "Казахстан"], ["KZ-HO-0522", "Қыран", "голшт.", "Казахстан"]])
    sheet("Легенда", ["Описание"], [["Тестовая книга"]])
    wb.save(path)
    return path


@pytest.fixture(scope="session")
def workbook(tmp_path_factory) -> Path:
    return build_workbook(tmp_path_factory.mktemp("wb") / "test.xlsx")


@pytest.fixture(scope="session")
def imported(workbook):
    """Fresh schema + one import of the test workbook. Returns (job_id, summary)."""
    if not DB_OK:
        pytest.skip("database unavailable")
    from app.db.session import Base, SessionLocal, engine
    from app.etl.pipeline import ImportPipeline, build_preview
    from app.etl.reader import read_workbook
    from app.models import ImportJob
    from app.seed import seed_users

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    from app.etl.pipeline import ensure_dictionaries

    ensure_dictionaries(db)
    seed_users(db)
    wb = read_workbook(workbook)
    job = ImportJob(filename="test.xlsx", file_hash=wb.file_hash, preview=build_preview(wb), status="running")
    db.add(job)
    db.flush()
    summary = ImportPipeline(db, job, wb).run()
    job.status = "completed"
    db.commit()
    db.close()
    return job.id, summary
