"""Excel → PostgreSQL import pipeline.

Stages: dictionaries → bulls → registry → departures → index → pedigree → movements →
inseminations/ultrasound → calvings/calves → milk → veterinary → vet events → derived
lactations → anomaly detection. Every processed row is written to the
``import_source_records`` ledger keyed by (sheet, row hash), which makes re-importing the
same workbook a no-op and keeps full traceability back to the source row.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.core.config import get_settings
from app.etl import normalize as N
from app.etl.reader import SheetData, WorkbookData, row_hash
from app.etl.resolver import AnimalIndex, Candidate, Resolution
from app.models import (
    Animal,
    AnimalIdentifier,
    Breed,
    Bull,
    Calf,
    Calving,
    Departure,
    GroupMovement,
    ImportIssue,
    ImportJob,
    ImportSourceRecord,
    Insemination,
    Lactation,
    MilkMeasurement,
    TechGroup,
    UltrasoundResult,
    VeterinaryEvent,
    VeterinaryRecord,
)

log = logging.getLogger("lactocore.etl")
TODAY = farm_today


# ---------------------------------------------------------------------------- dictionaries

def ensure_dictionaries(db: Session) -> None:
    existing = {g.code: g for g in db.scalars(select(TechGroup))}
    for code, name, cat, sort, _ in N.GROUPS:
        g = existing.get(code)
        if g is None:
            db.add(TechGroup(code=code, name=name, category=cat, sort_order=sort, is_system=True))
        elif g.is_system and (g.name != name or g.category != cat):
            # canonical names of system groups follow the code dictionary (ids stay stable)
            g.name, g.category = name, cat
    existing_b = {b.code for b in db.scalars(select(Breed))}
    for code, name, aliases in N.BREEDS:
        if code not in existing_b:
            db.add(Breed(code=code, name=name, aliases=aliases))
    db.flush()


# ---------------------------------------------------------------------------- preview

def build_preview(wb: WorkbookData) -> dict[str, Any]:
    """Dry-run analysis of the workbook: structure, counts and detected problems. No writes."""
    pattern = get_settings().inzh_pattern
    sheets = []
    conflicts: dict[str, Any] = {}
    for spec_key, sd in wb.sheets.items():
        date_field = "birth_date" if spec_key == "registry" else "date"
        invalid_dates = 0
        hashes: Counter[str] = Counter()
        blank_inv = 0
        for _r, f, raw in sd.rows:
            if date_field in f:
                d, err = N.parse_date(f.get(date_field))
                if err:
                    invalid_dates += 1
            if "inventory" in sd.columns and spec_key not in ("vet_events",) and not N.inventory_key(f.get("inventory")):
                blank_inv += 1
            hashes[row_hash(spec_key, raw)] += 1
        dups = sum(c - 1 for c in hashes.values() if c > 1) if spec_key != "calvings" else 0
        sheets.append({
            "key": spec_key,
            "title": sd.spec.title,
            "sheet_name": sd.sheet_name,
            "rows": len(sd.rows),
            "columns": sd.columns,
            "unmapped_columns": sd.unmapped,
            "missing_required": sd.missing_required,
            "invalid_dates": invalid_dates,
            "duplicate_rows": dups,
            "blank_identifiers": blank_inv,
            "sample": [raw for _r, _f, raw in sd.rows[:5]],
            "diagnostics": sd.diagnostics,
        })
    reg = wb.sheets.get("registry")
    if reg:
        inzh_status: Counter[str] = Counter()
        by_inzh: dict[str, list[dict]] = defaultdict(list)
        by_inv: dict[str, list[dict]] = defaultdict(list)
        for r, f, raw in reg.rows:
            res = N.normalize_inzh(f.get("inzh"), pattern)
            inzh_status[res.status] += 1
            inv = N.inventory_key(f.get("inventory"))
            entry = {"row": r, "inventory": inv, "inzh_raw": res.raw, "inzh": res.value, "name": N.clean_str(f.get("name")),
                     "birth_date": (N.parse_date(f.get("birth_date"))[0] or "").__str__() or None, "status": N.clean_str(f.get("status"))}
            if res.value:
                by_inzh[res.value].append(entry)
            if inv:
                by_inv[inv].append(entry)
        dup_inzh = {k: v for k, v in by_inzh.items() if len({(e["name"], e["birth_date"]) for e in v}) > 1}
        reused = {k: v for k, v in by_inv.items() if len({(e["inzh"] or e["inzh_raw"], e["birth_date"]) for e in v}) > 1}
        conflicts = {
            "inzh_status": dict(inzh_status),
            "duplicate_inzh": [{"inzh": k, "records": v} for k, v in list(dup_inzh.items())[:50]],
            "duplicate_inzh_count": len(dup_inzh),
            "reused_inventory": [{"inventory": k, "records": v} for k, v in sorted(reused.items(), key=lambda x: -len(x[1]))[:50]],
            "reused_inventory_count": len(reused),
            "malformed_examples": [
                {"row": r, "raw": N.clean_str(f.get("inzh")), "note": N.normalize_inzh(f.get("inzh"), pattern).note}
                for r, f, _ in reg.rows if N.normalize_inzh(f.get("inzh"), pattern).status in ("malformed", "repaired")
            ][:30],
        }
    return {
        "file_hash": wb.file_hash,
        "sheets": sheets,
        "missing_sheets": wb.missing_sheets,
        "unknown_sheets": wb.unknown_sheets,
        "duplicate_sheets": wb.duplicate_sheets,
        "legend_sheets": wb.legend_sheets,
        "total_rows": sum(s["rows"] for s in sheets),
        "conflicts": conflicts,
        "can_import": "registry" in wb.sheets and not wb.sheets["registry"].missing_required,
    }


# ---------------------------------------------------------------------------- pipeline

@dataclass
class Stats:
    imported: Counter = field(default_factory=Counter)
    review: Counter = field(default_factory=Counter)
    skipped: Counter = field(default_factory=Counter)
    duplicates: Counter = field(default_factory=Counter)
    matched: Counter = field(default_factory=Counter)  # row describes a record that already exists → nothing created
    updated: Counter = field(default_factory=Counter)  # existing registry record, empty fields filled from the row
    errors: Counter = field(default_factory=Counter)
    warnings: Counter = field(default_factory=Counter)
    resolution: Counter = field(default_factory=Counter)  # identity resolution outcome of event rows


# Ledger statuses whose row hash means "this exact source row is already reflected in the database".
KNOWN_STATUSES = ("imported", "review", "matched", "updated")


def _k(v: Any) -> str:
    return N.fold(str(v)) if v not in (None, "") else ""


class ImportPipeline:
    STAGES = ["bulls", "registry", "departures", "pedigree", "movements", "inseminations", "calvings", "milk", "vet", "vet_events", "derived", "anomalies"]

    def __init__(self, db: Session, job: ImportJob, wb: WorkbookData, progress: Callable[[int, str], None] | None = None,
                 dry_run: bool = False):
        self.db = db
        self.dry_run = dry_run  # caller rolls the transaction back; anomaly detection is skipped
        self.existing_keys: dict[str, set] = {}
        self.job = job
        self.wb = wb
        self.progress = progress or (lambda p, s: None)
        self.stats = Stats()
        self.settings = get_settings()
        self.groups: dict[str, TechGroup] = {}
        self.breeds: dict[str, Breed] = {}
        self.bulls_by_code: dict[str, Bull] = {}
        self.bulls_by_key: dict[str, Bull] = {}
        self.index: AnimalIndex | None = None
        self.known_hashes: dict[str, set[str]] = defaultdict(set)
        self.job_hashes: dict[str, set[str]] = defaultdict(set)
        self.ledger: list[ImportSourceRecord] = []
        self.issues: list[ImportIssue] = []
        self.unknown_groups: Counter[str] = Counter()
        self.unknown_breeds: Counter[str] = Counter()

    # ----------------------------------------------------------- helpers
    def issue(self, level: str, code: str, sheet: str | None, row: int | None, message: str, column: str | None = None, value: Any = None):
        self.issues.append(ImportIssue(job_id=self.job.id, level=level, code=code, sheet=sheet, row_number=row, column=column,
                                       value=None if value is None else str(value)[:500], message=message))
        (self.stats.errors if level == "error" else self.stats.warnings)[code] += 1

    def ledger_add(self, sd: SheetData, row: int, h: str, status: str, raw: dict, entity_type: str | None = None,
                   entity_id: int | None = None, message: str | None = None):
        self.ledger.append(ImportSourceRecord(job_id=self.job.id, sheet=sd.spec.title, row_number=row, row_hash=h, status=status,
                                              entity_type=entity_type, entity_id=entity_id, message=message, raw=raw))
        {"imported": self.stats.imported, "review": self.stats.review, "skipped": self.stats.skipped, "matched": self.stats.matched,
         "updated": self.stats.updated, "duplicate": self.stats.duplicates, "error": self.stats.errors}.get(status, self.stats.skipped)[sd.spec.title] += 1

    def check_row(self, sd: SheetData, row: int, raw: dict, ordinal: bool = False) -> str | None:
        """Returns the row hash, or None if the row must be skipped (already imported or duplicate)."""
        h = row_hash(sd.spec.key, raw)
        if ordinal:  # identical rows are legitimate in some sheets (e.g. twins without details)
            k = 0
            while h in self.job_hashes[sd.spec.title]:
                k += 1
                h = row_hash(sd.spec.key, {**raw, "__occurrence": k})
        if h in self.known_hashes[sd.spec.title]:
            self.ledger_add(sd, row, h, "skipped", raw, message="строка уже импортирована ранее")
            return None
        if h in self.job_hashes[sd.spec.title]:
            self.ledger_add(sd, row, h, "duplicate", raw, message="полный дубликат строки в файле")
            self.issue("warning", "DUPLICATE_SOURCE_ROW", sd.spec.title, row, "Полный дубликат строки — импортирована одна копия")
            return None
        self.job_hashes[sd.spec.title].add(h)
        return h

    def date_of(self, sd: SheetData, row: int, value: Any, column: str, required: bool = True) -> date | None:
        d, err = N.parse_date(value, max_date=TODAY() + timedelta(days=1))
        if err:
            self.issue("error" if required else "warning", "INVALID_DATE", sd.spec.title, row, err, sd.columns.get(column, column), value)
        elif d is None and required:
            self.issue("warning", "MISSING_DATE", sd.spec.title, row, "Не указана дата", sd.columns.get(column, column))
        return d

    def group_id(self, sd: SheetData, row: int, value: Any) -> int | None:
        raw = N.clean_str(value)
        if not raw:
            return None
        code, _ = N.normalize_group(raw)
        if code:
            return self.groups[code].id
        self.unknown_groups[raw] += 1
        if self.unknown_groups[raw] == 1:
            self.issue("warning", "UNKNOWN_GROUP", sd.spec.title, row, f"Неизвестная технологическая группа «{raw}» — значение сохранено как есть", sd.columns.get("group"), raw)
        return None

    def bull_for(self, value: Any) -> tuple[int | None, str | None]:
        ref = N.normalize_bull(value)
        if not ref.raw:
            return None, None
        b = (self.bulls_by_code.get(ref.code) if ref.code else None) or (self.bulls_by_key.get(ref.key) if ref.key else None)
        return (b.id if b else None), ref.raw

    def resolve(self, f: dict, on: date | None) -> Resolution:
        inzh = N.normalize_inzh(f.get("inzh"), self.settings.inzh_pattern).value if "inzh" in f else None
        return self.index.resolve(N.inventory_key(f.get("inventory")), on, inzh)

    def flush_ledger(self):
        if self.ledger:
            self.db.add_all(self.ledger)
            self.ledger = []
        if self.issues:
            self.db.add_all(self.issues)
            self.issues = []
        self.db.flush()

    def _apply_resolution(self, obj: Any, f: dict, res: Resolution):
        self.stats.resolution[res.status] += 1
        obj.animal_id = res.animal_id
        obj.inventory_raw = N.clean_str(f.get("inventory"))
        obj.inzh_raw = N.clean_str(f.get("inzh")) if "inzh" in f else None
        obj.resolution_status = res.status
        obj.resolution_confidence = res.confidence
        obj.resolution_note = res.note

    # ----------------------------------------------------------- cross-import matching
    # A row whose hash is new may still describe an event that already exists (the workbook was
    # re-exported with a corrected cell, or the event was entered by hand). Such rows are matched to the
    # existing record instead of creating a second one. Rows of the *same* file are never matched to each
    # other this way: two identical-key rows in one file are kept as distinct events.
    _NATURAL_KEYS: dict[str, tuple[Any, tuple[str, ...]]] = {
        "insemination": (Insemination, ("animal_id", "event_date")),
        "calving": (Calving, ("animal_id", "event_date")),
        "milk": (MilkMeasurement, ("animal_id", "event_date")),
        "vet_record": (VeterinaryRecord, ("animal_id", "event_date", "diagnosis")),
        "movement": (GroupMovement, ("animal_id", "event_date", "to_group_id", "to_group_raw")),
        "departure": (Departure, ("animal_id",)),
        "vet_event": (VeterinaryEvent, ("event_date", "title", "scope", "group_id", "animal_id")),
    }

    @staticmethod
    def _key(entity: str, r: tuple) -> tuple:
        if entity == "vet_record":
            return (r[0], r[1], _k(r[2]))
        if entity == "movement":
            return (r[0], r[1], r[2] or _k(r[3]))
        if entity == "vet_event":
            return (r[0], _k(r[1]), r[2], r[3], r[4])
        return tuple(r)

    def _seen(self, entity: str, key: tuple) -> bool:
        if entity not in self.existing_keys:
            model, cols = self._NATURAL_KEYS[entity]
            q = select(*[getattr(model, c) for c in cols]).where((model.source_job_id.is_(None)) | (model.source_job_id != self.job.id))
            if entity != "vet_event":
                q = q.where(model.animal_id.is_not(None))
            self.existing_keys[entity] = {self._key(entity, tuple(r)) for r in self.db.execute(q)}
        return key in self.existing_keys[entity]

    def _matched(self, sd: SheetData, row: int, h: str, raw: dict, entity: str) -> None:
        self.ledger_add(sd, row, h, "matched", raw, entity, None,
                        "событие уже есть в базе (предыдущий импорт или ручной ввод) — повторно не создано")

    def _src(self, sd: SheetData, row: int, raw: dict) -> dict:
        return {"source_job_id": self.job.id, "source_sheet": sd.spec.title, "source_row": row, "raw": raw}

    def _event_rows(self, key: str):
        sd = self.wb.sheets.get(key)
        if not sd:
            return None, []
        if sd.missing_required:
            self.issue("error", "MISSING_COLUMNS", sd.spec.title, None,
                       f"Лист «{sd.sheet_name}»: отсутствуют обязательные столбцы: {', '.join(sd.missing_required)}. Лист пропущен.")
            return sd, []
        return sd, sd.rows

    # ----------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        db = self.db
        ensure_dictionaries(db)
        self.groups = {g.code: g for g in db.scalars(select(TechGroup))}
        self.breeds = {b.code: b for b in db.scalars(select(Breed))}
        for sheet, h in db.execute(select(ImportSourceRecord.sheet, ImportSourceRecord.row_hash).where(
                ImportSourceRecord.status.in_(KNOWN_STATUSES))):
            self.known_hashes[sheet].add(h)
        steps: list[tuple[str, Callable[[], None]]] = [
            ("Справочник быков", self.import_bulls),
            ("Реестр животных", self.import_registry),
            ("Выбытие", self.import_departures),
            ("Родословная и индекс идентификаторов", self.link_pedigree),
            ("Перемещения", self.import_movements),
            ("Осеменения и УЗИ", self.import_inseminations),
            ("Отёлы", self.import_calvings),
            ("Контрольные дойки", self.import_milk),
            ("Ветжурнал", self.import_vet),
            ("Ветмероприятия", self.import_vet_events),
            ("Лактации и производные данные", self.derive),
        ]
        for i, (label, fn) in enumerate(steps):
            self.progress(int(i / (len(steps) + 1) * 100), label)
            fn()
            self.flush_ledger()
        if self.dry_run:
            return self.summary({"detected": None, "note": "в проверочном прогоне аномалии не пересчитываются"})
        self.progress(92, "Проверка качества данных")
        from app.services.anomalies import detect_anomalies

        anomaly_stats = detect_anomalies(db, import_job_id=self.job.id)
        return self.summary(anomaly_stats)

    def summary(self, anomaly_stats: dict) -> dict[str, Any]:
        st = self.stats
        titles = {s.spec.title for s in self.wb.sheets.values()}
        sheets = sorted(titles & (set(st.imported) | set(st.review) | set(st.skipped) | set(st.duplicates) | set(st.matched)
                                  | set(st.updated) | set(st.errors)))
        return {
            "sheets": [{
                "sheet": s,
                "imported": st.imported.get(s, 0),
                "review": st.review.get(s, 0),
                "matched": st.matched.get(s, 0),
                "updated": st.updated.get(s, 0),
                "skipped": st.skipped.get(s, 0),
                "duplicates": st.duplicates.get(s, 0),
                "errors": st.errors.get(s, 0),
            } for s in sheets],
            "totals": {
                "imported": sum(st.imported.values()),
                "review": sum(st.review.values()),
                "matched": sum(st.matched.values()),
                "updated": sum(st.updated.values()),
                "skipped": sum(st.skipped.values()),
                "duplicates": sum(st.duplicates.values()),
                "errors": sum(v for k, v in st.errors.items() if k.isupper()),
                "warnings": sum(st.warnings.values()),
            },
            "resolution": dict(st.resolution),
            "dry_run": self.dry_run,
            "issues_by_code": {**{k: v for k, v in self.stats.errors.items() if k.isupper()}, **dict(self.stats.warnings)},
            "unknown_groups": dict(self.unknown_groups),
            "unknown_breeds": dict(self.unknown_breeds),
            "anomalies": anomaly_stats,
        }

    # ----------------------------------------------------------- bulls
    def import_bulls(self):
        for b in self.db.scalars(select(Bull)):
            if b.code:
                self.bulls_by_code[b.code] = b
            if b.match_key:
                self.bulls_by_key[b.match_key] = b
        sd = self.wb.sheets.get("bulls")
        if not sd:
            return
        for row, f, raw in sd.rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            code_ref = N.normalize_bull(f.get("code"))
            name_ref = N.normalize_bull(f.get("name"))
            code = code_ref.code or N.clean_str(f.get("code"))
            name = name_ref.name
            key = name_ref.key
            existing = (self.bulls_by_code.get(code) if code else None) or (self.bulls_by_key.get(key) if key else None)
            if existing:
                if existing.source_job_id == self.job.id:
                    self.issue("warning", "DUPLICATE_BULL", sd.spec.title, row, f"Повторная запись быка {existing.display_name}")
                self.ledger_add(sd, row, h, "imported", raw, "bull", existing.id, "сопоставлен с существующей записью")
                continue
            bcode, _ = N.normalize_breed(f.get("breed"))
            bull = Bull(code=code, name=name, match_key=key, breed_id=self.breeds[bcode].id if bcode else None,
                        country=N.clean_str(f.get("country")), notes=N.clean_str(f.get("notes")), **self._src(sd, row, raw))
            self.db.add(bull)
            self.db.flush()
            if code:
                self.bulls_by_code[code] = bull
            if key:
                self.bulls_by_key[key] = bull
            self.ledger_add(sd, row, h, "imported", raw, "bull", bull.id)

    # ----------------------------------------------------------- registry
    def import_registry(self):
        sd = self.wb.sheets.get("registry")
        if not sd:
            self.issue("error", "MISSING_SHEET", "Реестр", None, "В книге нет листа реестра — события не могут быть связаны с животными")
            return
        if sd.missing_required:
            self.issue("error", "MISSING_COLUMNS", sd.spec.title, None, f"Отсутствуют обязательные столбцы: {', '.join(sd.missing_required)}")
            return
        pattern = self.settings.inzh_pattern
        existing_by_inzh: dict[str, list[Animal]] = defaultdict(list)
        existing_by_inv_birth: dict[tuple[str, date], list[Animal]] = defaultdict(list)
        for a in self.db.scalars(select(Animal)):
            if a.inzh:
                existing_by_inzh[a.inzh].append(a)
            if a.inventory_number and a.birth_date:
                existing_by_inv_birth[(a.inventory_number, a.birth_date)].append(a)
        created: list[tuple[Animal, int, dict, str, str | None]] = []
        for row, f, raw in sd.rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            inv = N.inventory_key(f.get("inventory"))
            inzh = N.normalize_inzh(f.get("inzh"), pattern)
            birth = self.date_of(sd, row, f.get("birth_date"), "birth_date", required=True)
            arrival = self.date_of(sd, row, f.get("arrival_date"), "arrival_date", required=False)
            # Re-import of an animal that is already in the database → link, never duplicate.
            # Strong key: valid INZh + birth date. Without a usable INZh: inventory number + birth date
            # (an inventory number alone is reused over time and is never enough).
            match: list[Animal] = []
            how = ""
            if inzh.value and existing_by_inzh.get(inzh.value):
                match = [a for a in existing_by_inzh[inzh.value] if a.birth_date == birth and a.source_job_id != self.job.id]
                how = "совпали ИНЖ и дата рождения"
            elif not inzh.value and inv and birth:
                match = [a for a in existing_by_inv_birth.get((inv, birth), []) if a.source_job_id != self.job.id]
                sex = N.normalize_sex(f.get("sex"))
                match = [a for a in match if not (sex and a.sex and a.sex != sex)]
                how = "совпали инв. № и дата рождения (ИНЖ не указан или некорректен)"
            if len(match) == 1:
                self._merge_registry_row(sd, row, h, raw, f, match[0], how)
                continue
            if len(match) > 1:
                self.issue("warning", "AMBIGUOUS_REGISTRY_MATCH", sd.spec.title, row,
                           f"Строка реестра подходит к {len(match)} животным в базе ({how}) — создана новая запись, требуется проверка",
                           sd.columns.get("inventory"), inv)
            if inzh.status in ("malformed",):
                self.issue("warning", "MALFORMED_INZH", sd.spec.title, row, f"ИНЖ «{inzh.raw}»: {inzh.note}", sd.columns.get("inzh"), inzh.raw)
            if not inv:
                self.issue("warning", "MISSING_INVENTORY", sd.spec.title, row, "Не указан инвентарный номер", sd.columns.get("inventory"))
            bcode, _ = N.normalize_breed(f.get("breed"))
            breed_raw = N.clean_str(f.get("breed"))
            if breed_raw and not bcode:
                self.unknown_breeds[breed_raw] += 1
                if self.unknown_breeds[breed_raw] == 1:
                    self.issue("warning", "UNKNOWN_BREED", sd.spec.title, row, f"Неизвестная порода «{breed_raw}»", sd.columns.get("breed"), breed_raw)
            status_raw = N.clean_str(f.get("status"))
            status = N.normalize_status(status_raw)
            if status_raw and not status:
                self.issue("warning", "UNKNOWN_STATUS", sd.spec.title, row, f"Нераспознанный статус «{status_raw}»", sd.columns.get("status"), status_raw)
            father_id, father_raw = self.bull_for(f.get("father"))
            notes = N.clean_str(f.get("notes"))
            animal = Animal(
                inzh=inzh.value, inzh_raw=inzh.raw, inzh_status=inzh.status, inventory_number=inv,
                name=N.clean_str(f.get("name")), sex=N.normalize_sex(f.get("sex")), breed_id=self.breeds[bcode].id if bcode else None,
                breed_raw=breed_raw, birth_date=birth, mother_ref_raw=N.clean_str(f.get("mother")),
                father_bull_id=father_id, father_ref_raw=father_raw, origin_type=N.normalize_origin(f.get("origin")),
                origin_raw=N.clean_str(f.get("origin")), origin_country=N.clean_str(f.get("country")),
                foreign_id=N.clean_str(f.get("foreign_id")), arrival_date=arrival,
                current_group_id=self.group_id(sd, row, f.get("group")), group_raw=N.clean_str(f.get("group")),
                status=status or "active", status_raw=status_raw, notes=notes,
                needs_review=bool(notes and re.search(r"провер", notes.lower())) or inzh.status == "malformed",
                **self._src(sd, row, raw),
            )
            self.db.add(animal)
            created.append((animal, row, raw, h, inzh.value))
            if inzh.value:
                existing_by_inzh[inzh.value].append(animal)
        self.db.flush()
        # duplicate normalised INZh among *different* animals → never merge automatically
        for value, animals in existing_by_inzh.items():
            if len(animals) > 1:
                for a in animals:
                    a.inzh_status = "duplicate"
                    a.needs_review = True
        for animal, row, raw, h, _ in created:
            status = "review" if animal.needs_review else "imported"
            self.ledger_add(sd, row, h, status, raw, "animal", animal.id, "требует проверки" if animal.needs_review else None)
            start = animal.birth_date or animal.arrival_date
            if animal.inzh:
                self.db.add(AnimalIdentifier(animal_id=animal.id, id_type="inzh", value_raw=animal.inzh_raw, value=animal.inzh,
                                             valid_from=start, is_current=True, source=sd.spec.title))
            if animal.inventory_number:
                self.db.add(AnimalIdentifier(animal_id=animal.id, id_type="inventory", value_raw=N.clean_str(raw.get(sd.columns.get("inventory", ""), animal.inventory_number)),
                                             value=animal.inventory_number, valid_from=start, is_current=True, source=sd.spec.title))
            if animal.foreign_id:
                self.db.add(AnimalIdentifier(animal_id=animal.id, id_type="foreign", value_raw=animal.foreign_id, value=animal.foreign_id.upper().replace(" ", ""),
                                             valid_from=animal.arrival_date, is_current=True, source=sd.spec.title))
        self._build_index()

    # Fields a later workbook may fill in for an animal that already exists. Values are never
    # overwritten silently: differences are reported as warnings for a person to review.
    _FILLABLE = ("name", "sex", "breed_id", "breed_raw", "mother_ref_raw", "father_bull_id", "father_ref_raw", "origin_type", "origin_raw",
                 "origin_country", "foreign_id", "arrival_date", "notes")

    def _merge_registry_row(self, sd: SheetData, row: int, h: str, raw: dict, f: dict, a: Animal, how: str) -> None:
        bcode, _ = N.normalize_breed(f.get("breed"))
        father_id, father_raw = self.bull_for(f.get("father"))
        incoming = {
            "name": N.clean_str(f.get("name")), "sex": N.normalize_sex(f.get("sex")), "breed_id": self.breeds[bcode].id if bcode else None,
            "breed_raw": N.clean_str(f.get("breed")), "mother_ref_raw": N.clean_str(f.get("mother")), "father_bull_id": father_id,
            "father_ref_raw": father_raw, "origin_type": N.normalize_origin(f.get("origin")), "origin_raw": N.clean_str(f.get("origin")),
            "origin_country": N.clean_str(f.get("country")), "foreign_id": N.clean_str(f.get("foreign_id")),
            "arrival_date": N.parse_date(f.get("arrival_date"))[0], "notes": N.clean_str(f.get("notes")),
        }
        filled, differs = [], []
        for k in self._FILLABLE:
            new, old = incoming[k], getattr(a, k)
            if new is None:
                continue
            if old is None:
                setattr(a, k, new)
                filled.append(k)
            elif k in ("name", "sex", "arrival_date") and old != new:
                differs.append(f"{k}: «{old}» → «{new}»")
        if a.current_group_id is None and a.group_raw is None and N.clean_str(f.get("group")):
            a.current_group_id, a.group_raw = self.group_id(sd, row, f.get("group")), N.clean_str(f.get("group"))
            filled.append("group")
        status_raw = N.clean_str(f.get("status"))
        status = N.normalize_status(status_raw)
        if status and status != a.status:
            # a status change in the source (e.g. active → sold) is flagged, not applied: departures drive status
            differs.append(f"статус: «{a.status}» → «{status_raw}»")
        if differs:
            a.needs_review = True
            self.issue("warning", "REGISTRY_VALUE_CHANGED", sd.spec.title, row,
                       f"Животное уже есть в базе (#{a.id}); значения в файле отличаются: {'; '.join(differs)}. Изменения не применены — проверьте вручную.")
        status_l = "updated" if filled else "matched"
        msg = f"животное уже есть в базе ({how})" + (f"; заполнены пустые поля: {', '.join(filled)}" if filled else "")
        self.ledger_add(sd, row, h, status_l, raw, "animal", a.id, msg)

    def _build_index(self):
        cands = []
        rows = self.db.execute(select(Animal.id, Animal.inventory_number, Animal.birth_date, Animal.arrival_date, Animal.departure_date, Animal.inzh,
                                      Animal.inzh_status, Animal.origin_type))
        for aid, inv, birth, arrival, dep, inzh, inzh_status, origin in rows:
            start = arrival if origin in ("purchase", "import") and arrival else (birth or arrival)
            cands.append(Candidate(aid, inv or "", start, dep, inzh if inzh_status != "duplicate" else None))
        # historical (non-current) inventory assignments
        for aid, value, vfrom, vto in self.db.execute(select(AnimalIdentifier.animal_id, AnimalIdentifier.value, AnimalIdentifier.valid_from,
                                                             AnimalIdentifier.valid_to).where(AnimalIdentifier.id_type == "inventory",
                                                                                               AnimalIdentifier.is_current.is_(False))):
            cands.append(Candidate(aid, value, vfrom, vto, None))
        self.index = AnimalIndex(cands)

    # ----------------------------------------------------------- departures
    def import_departures(self):
        sd, rows = self._event_rows("departures")
        if self.index is None:
            self._build_index()
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            if res.animal_id and self._seen("departure", (res.animal_id,)):
                self._matched(sd, row, h, raw, "departure")
                continue
            dep = Departure(event_date=d, departure_type=N.normalize_departure_type(f.get("kind")), departure_type_raw=N.clean_str(f.get("kind")),
                            reason=N.clean_str(f.get("reason")), destination=N.clean_str(f.get("destination")),
                            weight_kg=N.parse_float(f.get("weight"))[0], **self._src(sd, row, raw))
            self._apply_resolution(dep, f, res)
            self.db.add(dep)
            self.db.flush()
            if res.animal_id and d:
                a = self.db.get(Animal, res.animal_id)
                if a.departure_date is None or d < a.departure_date:
                    a.departure_date = d
                # Only fill a missing status; contradictions are flagged by the anomaly detector, never silently overwritten.
                if not a.status_raw and dep.departure_type in ("sold", "culled", "dead"):
                    a.status = dep.departure_type
            self.ledger_add(sd, row, h, "imported" if res.status == "resolved" else "review", raw, "departure", dep.id, res.note)
        self.db.flush()
        # close inventory assignments at the departure date
        for ident in self.db.scalars(select(AnimalIdentifier).join(Animal, Animal.id == AnimalIdentifier.animal_id)
                                     .where(AnimalIdentifier.id_type == "inventory", Animal.departure_date.is_not(None),
                                            AnimalIdentifier.valid_to.is_(None))):
            ident.valid_to = self.db.get(Animal, ident.animal_id).departure_date
        self._build_index()

    # ----------------------------------------------------------- pedigree
    def link_pedigree(self):
        animals = self.db.scalars(select(Animal).where(Animal.mother_ref_raw.is_not(None), Animal.mother_id.is_(None))).all()
        for a in animals:
            inv = N.inventory_key(a.mother_ref_raw)
            res = self.index.resolve(inv, a.birth_date)
            if res.animal_id and res.animal_id != a.id and res.status == "resolved":
                a.mother_id = res.animal_id

    # ----------------------------------------------------------- movements
    def import_movements(self):
        sd, rows = self._event_rows("movements")
        batch = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            to_gid = self.group_id(sd, row, f.get("to_group"))
            if res.animal_id and d and self._seen("movement", (res.animal_id, d, to_gid or _k(N.clean_str(f.get("to_group"))))):
                self._matched(sd, row, h, raw, "movement")
                continue
            m = GroupMovement(event_date=d, from_group_id=self.group_id(sd, row, f.get("from_group")), to_group_id=to_gid,
                              from_group_raw=N.clean_str(f.get("from_group")), to_group_raw=N.clean_str(f.get("to_group")),
                              responsible=N.clean_str(f.get("responsible")), reason=N.clean_str(f.get("reason")), **self._src(sd, row, raw))
            self._apply_resolution(m, f, res)
            batch.append((m, row, raw, h, res))
        self._persist(sd, batch, "movement")

    def _persist(self, sd: SheetData | None, batch: list, entity: str):
        if not batch:
            return
        self.db.add_all([b[0] for b in batch])
        self.db.flush()
        for obj, row, raw, h, res in batch:
            self.ledger_add(sd, row, h, "imported" if res.status == "resolved" else "review", raw, entity, obj.id, res.note)

    # ----------------------------------------------------------- inseminations
    def import_inseminations(self):
        sd, rows = self._event_rows("inseminations")
        batch = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            if res.animal_id and d and self._seen("insemination", (res.animal_id, d)):
                self._matched(sd, row, h, raw, "insemination")
                continue
            bull_id, bull_raw = self.bull_for(f.get("bull"))
            if bull_raw and not bull_id:
                self.issue("warning", "UNRESOLVED_BULL", sd.spec.title, row, f"Бык «{bull_raw}» не найден в справочнике", sd.columns.get("bull"), bull_raw)
            ins = Insemination(event_date=d, bull_id=bull_id, bull_raw=bull_raw, semen_type=N.normalize_semen(f.get("semen_type")),
                               technician=N.clean_str(f.get("technician")), heat_detection=N.clean_str(f.get("heat")),
                               notes=N.clean_str(f.get("notes")), **self._src(sd, row, raw))
            self._apply_resolution(ins, f, res)
            us_date = self.date_of(sd, row, f.get("us_date"), "us_date", required=False)
            us_raw = N.clean_str(f.get("us_result"))
            if us_date or us_raw:
                ins.ultrasounds.append(UltrasoundResult(exam_date=us_date, result=N.normalize_ultrasound(us_raw), result_raw=us_raw,
                                                        animal_id=res.animal_id, **self._src(sd, row, None)))
            batch.append((ins, row, raw, h, res))
        self._persist(sd, batch, "insemination")

    # ----------------------------------------------------------- calvings
    def import_calvings(self):
        sd, rows = self._event_rows("calvings")
        groups: dict[tuple, list] = {}
        order: list[tuple] = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw, ordinal=True)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            key = (res.animal_id or f"unres:{N.inventory_key(f.get('inventory'))}", d)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append((row, f, raw, h, res, d))
        batch = []
        for key in order:
            items = groups[key]
            row, f, raw, h, res, d = items[0]
            if res.animal_id and d and self._seen("calving", (res.animal_id, d)):
                for r2, _f2, raw2, h2, _res2, _d2 in items:
                    self._matched(sd, r2, h2, raw2, "calving")
                continue
            lact, lerr = N.parse_int(f.get("lactation"))
            course_raw = N.clean_str(f.get("course"))
            notes = [N.clean_str(x[1].get("notes")) for x in items if N.clean_str(x[1].get("notes"))]
            note_text = "; ".join(dict.fromkeys(notes)) or None
            course = N.normalize_calving_course(course_raw)
            compl = None
            if note_text and not re.fullmatch(r"(?i)двойн\w*", note_text):
                compl = re.sub(r"(?i)двойня;?\s*", "", note_text).strip() or None
            c = Calving(event_date=d, lactation_number=lact, course=course, course_raw=course_raw, complications=compl,
                        has_complications=bool(compl) or course in ("difficult", "caesarean"), calf_count=len(items), notes=note_text,
                        **self._src(sd, row, raw))
            self._apply_resolution(c, f, res)
            for r2, f2, _raw2, _h2, _res2, _d2 in items:
                sex, alive = N.normalize_calf(f2.get("calf"))
                c.calves.append(Calf(sex=sex, sex_raw=N.clean_str(f2.get("calf")), weight_kg=N.parse_float(f2.get("calf_weight"))[0],
                                     inventory_number=N.inventory_key(f2.get("calf_inventory")), is_alive=alive, source_row=r2))
            batch.append((c, items))
        if batch:
            self.db.add_all([b[0] for b in batch])
            self.db.flush()
        for c, items in batch:
            for row, _f, raw, h, res, _d in items:
                self.ledger_add(sd, row, h, "imported" if res.status == "resolved" else "review", raw, "calving", c.id, res.note)
            # link calf records to registry animals born on the calving date
            for calf in c.calves:
                if calf.inventory_number and c.event_date:
                    r = self.index.resolve(calf.inventory_number, c.event_date + timedelta(days=1))
                    if r.animal_id and r.status == "resolved":
                        calf.calf_animal_id = r.animal_id

    # ----------------------------------------------------------- milk
    def import_milk(self):
        sd, rows = self._event_rows("milk")
        batch = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            if res.animal_id and d and self._seen("milk", (res.animal_id, d)):
                self._matched(sd, row, h, raw, "milk")
                continue
            vals = {}
            valid = True
            for fld, lo, hi in (("milk", 0, 80), ("fat", 1.5, 9.0), ("protein", 1.5, 6.5), ("scc", 1, 20000)):
                v, err = N.parse_float(f.get(fld))
                if err:
                    self.issue("warning", "INVALID_VALUE", sd.spec.title, row, err, sd.columns.get(fld), f.get(fld))
                if v is not None and not (lo <= v <= hi):
                    valid = False
                vals[fld] = v
            lact, _ = N.parse_int(f.get("lactation"))
            m = MilkMeasurement(event_date=d, milk_kg=vals["milk"], fat_pct=vals["fat"], protein_pct=vals["protein"], scc_thousand=vals["scc"],
                                lactation_number_raw=lact, lactation_number=lact, is_valid=valid, **self._src(sd, row, raw))
            self._apply_resolution(m, f, res)
            batch.append((m, row, raw, h, res))
            if len(batch) >= 3000:
                self._persist(sd, batch, "milk")
                self.flush_ledger()
                batch = []
        self._persist(sd, batch, "milk")

    # ----------------------------------------------------------- veterinary
    def import_vet(self):
        sd, rows = self._event_rows("vet")
        batch = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            res = self.resolve(f, d)
            dur, _ = N.parse_int(f.get("duration"))
            dx = N.clean_str(f.get("diagnosis"))
            if res.animal_id and d and self._seen("vet_record", (res.animal_id, d, _k(dx))):
                self._matched(sd, row, h, raw, "vet_record")
                continue
            v = VeterinaryRecord(event_date=d, diagnosis=dx, diagnosis_category=N.diagnosis_category(dx), treatment=N.clean_str(f.get("treatment")),
                                 medication=N.clean_str(f.get("medication")), dose=N.clean_str(f.get("dose")), duration_days=dur,
                                 end_date=(d + timedelta(days=dur - 1)) if d and dur and dur > 0 else None,
                                 veterinarian=N.clean_str(f.get("vet")), outcome=N.clean_str(f.get("outcome")), notes=N.clean_str(f.get("notes")),
                                 **self._src(sd, row, raw))
            self._apply_resolution(v, f, res)
            batch.append((v, row, raw, h, res))
        self._persist(sd, batch, "vet_record")

    def import_vet_events(self):
        sd, rows = self._event_rows("vet_events")
        batch = []
        for row, f, raw in rows:
            h = self.check_row(sd, row, raw)
            if not h:
                continue
            d = self.date_of(sd, row, f.get("date"), "date")
            title = N.clean_str(f.get("title")) or "Мероприятие"
            inv = N.inventory_key(f.get("inventory"))
            gid = self.group_id(sd, row, f.get("group"))
            res = Resolution(None, "resolved", 1.0, None)
            scope = "herd"
            if inv:
                res = self.resolve(f, d)
                scope = "animal"
            elif gid or N.clean_str(f.get("group")):
                scope = "group"
            if d and self._seen("vet_event", (d, _k(title), scope, gid, res.animal_id)):
                self._matched(sd, row, h, raw, "vet_event")
                continue
            cnt, _ = N.parse_int(f.get("count"))
            ev = VeterinaryEvent(event_date=d, event_type=N.normalize_vet_event_type(f.get("kind"), title), title=title,
                                 product=N.clean_str(f.get("product")), scope=scope, group_id=gid, responsible=N.clean_str(f.get("responsible")),
                                 animals_count=cnt, notes=N.clean_str(f.get("notes")), **self._src(sd, row, raw))
            self._apply_resolution(ev, f, res)
            batch.append((ev, row, raw, h, res))
        self._persist(sd, batch, "vet_event")

    # ----------------------------------------------------------- derived data
    def derive(self):
        rebuild_lactations(self.db)
        # Fill (never overwrite) a missing current group from the latest movement.
        latest = {}
        for aid, gid, d in self.db.execute(select(GroupMovement.animal_id, GroupMovement.to_group_id, GroupMovement.event_date)
                                           .where(GroupMovement.animal_id.is_not(None), GroupMovement.event_date.is_not(None))
                                           .order_by(GroupMovement.event_date)):
            latest[aid] = gid
        for a in self.db.scalars(select(Animal).where(Animal.current_group_id.is_(None), Animal.group_raw.is_(None), Animal.status == "active")):
            if latest.get(a.id):
                a.current_group_id = latest[a.id]
        # number insemination attempts per animal and lactation
        rows = self.db.execute(select(Insemination.id, Insemination.animal_id, Insemination.event_date)
                               .where(Insemination.animal_id.is_not(None), Insemination.event_date.is_not(None))
                               .order_by(Insemination.animal_id, Insemination.event_date)).all()
        calvings = defaultdict(list)
        for aid, d in self.db.execute(select(Calving.animal_id, Calving.event_date).where(Calving.animal_id.is_not(None), Calving.event_date.is_not(None))):
            calvings[aid].append(d)
        counter: dict[tuple, int] = defaultdict(int)
        updates = []
        for iid, aid, d in rows:
            lac = sum(1 for c in calvings[aid] if c <= d)
            counter[(aid, lac)] += 1
            updates.append({"id": iid, "attempt_number": counter[(aid, lac)]})
        if updates:
            t = Insemination.__table__
            self.db.execute(t.update().where(t.c.id == bindparam("b_id")).values(attempt_number=bindparam("b_attempt")),
                            [{"b_id": u["id"], "b_attempt": u["attempt_number"]} for u in updates])


def rebuild_lactations(db: Session, animal_ids: list[int] | None = None) -> None:
    """Derive lactations from calvings and attach lactation context to milk tests.

    The source lactation number in a milk test is kept in ``lactation_number_raw``; the
    derived value is written to ``lactation_number``. Disagreements become anomalies.
    """
    from sqlalchemy import delete

    q = select(Calving.id, Calving.animal_id, Calving.event_date, Calving.lactation_number).where(
        Calving.animal_id.is_not(None), Calving.event_date.is_not(None)).order_by(Calving.animal_id, Calving.event_date)
    if animal_ids:
        q = q.where(Calving.animal_id.in_(animal_ids))
        db.execute(delete(Lactation).where(Lactation.animal_id.in_(animal_ids)))
    else:
        db.execute(delete(Lactation))
    by_animal: dict[int, list] = defaultdict(list)
    for cid, aid, d, lnum in db.execute(q):
        by_animal[aid].append((cid, d, lnum))
    deps = dict(db.execute(select(Animal.id, Animal.departure_date).where(Animal.departure_date.is_not(None))).all())
    lacts = []
    for aid, items in by_animal.items():
        for i, (cid, d, lnum) in enumerate(items):
            # lactation number: trust the source when present, otherwise count calvings
            number = lnum or (i + 1)
            end = items[i + 1][1] - timedelta(days=1) if i + 1 < len(items) else deps.get(aid)
            lacts.append(Lactation(animal_id=aid, number=number, calving_id=cid, start_date=d, end_date=end))
    db.add_all(lacts)
    db.flush()
    # attach DIM and derived lactation number to milk tests
    mq = select(MilkMeasurement.id, MilkMeasurement.animal_id, MilkMeasurement.event_date).where(
        MilkMeasurement.animal_id.is_not(None), MilkMeasurement.event_date.is_not(None))
    if animal_ids:
        mq = mq.where(MilkMeasurement.animal_id.in_(animal_ids))
    updates = []
    for mid, aid, d in db.execute(mq):
        lst = by_animal.get(aid, [])
        prev = [(i, x) for i, x in enumerate(lst) if x[1] <= d]
        if prev:
            i, (cid, cd, lnum) = prev[-1]
            updates.append({"b_id": mid, "b_l": lnum or (i + 1), "b_dim": (d - cd).days})
        else:
            updates.append({"b_id": mid, "b_l": None, "b_dim": None})
    t = MilkMeasurement.__table__
    if updates:
        db.execute(t.update().where(t.c.id == bindparam("b_id")).values(lactation_number=bindparam("b_l"), days_in_milk=bindparam("b_dim")), updates)


def run_import(db: Session, job: ImportJob, wb: WorkbookData, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    job.status = "running"
    job.started_at = datetime.now(UTC)
    db.flush()
    pipe = ImportPipeline(db, job, wb, progress)
    summary = pipe.run()
    job.summary = summary
    job.status = "completed"
    job.progress = 100
    job.stage = "Завершено"
    job.finished_at = datetime.now(UTC)
    return summary
