"""Resolve animal references from a question against the registry.

Inventory numbers are not unique in LactoCore (they are reused over time), so a number can map to
several animals: an active animal is preferred; several active candidates make the reference
ambiguous and the assistant asks which one was meant. Names are matched exactly first, then
fuzzily (difflib over the registry's distinct names, cached for a few minutes).
"""
from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Animal, TechGroup

_names_cache: dict[str, tuple[float, list[str]]] = {}
NAMES_TTL = 300


@dataclass
class Candidate:
    id: int
    inventory_number: str | None
    inzh: str | None
    name: str | None
    status: str
    group: str | None

    @property
    def label(self) -> str:
        parts = [f"инв. № {self.inventory_number}" if self.inventory_number else None, f"«{self.name}»" if self.name else None,
                 self.inzh, None if self.status == "active" else "выбыла"]
        return ", ".join(p for p in parts if p)


@dataclass
class AnimalResolution:
    ref: str
    status: str                       # found | ambiguous | not_found
    animal: Candidate | None = None
    candidates: list[Candidate] = field(default_factory=list)
    note: str | None = None
    fuzzy: bool = False


def _cands(db: Session, cond) -> list[Candidate]:
    rows = db.execute(select(Animal.id, Animal.inventory_number, Animal.inzh, Animal.name, Animal.status, TechGroup.name)
                      .outerjoin(TechGroup, TechGroup.id == Animal.current_group_id)
                      .where(cond, Animal.merged_into_id.is_(None)).order_by(Animal.status, Animal.birth_date.desc()).limit(20)).all()
    return [Candidate(*r) for r in rows]


def _names(db: Session) -> list[str]:
    key = str(db.get_bind().url)
    hit = _names_cache.get(key)
    if hit and time.monotonic() - hit[0] < NAMES_TTL:
        return hit[1]
    names = [n for (n,) in db.execute(select(func.distinct(Animal.name)).where(Animal.name.is_not(None)).limit(20000))]
    _names_cache[key] = (time.monotonic(), names)
    return names


def _pick(ref: str, cands: list[Candidate], fuzzy: bool = False) -> AnimalResolution:
    if not cands:
        return AnimalResolution(ref, "not_found")
    active = [c for c in cands if c.status == "active"]
    if len(cands) == 1:
        return AnimalResolution(ref, "found", cands[0], cands, fuzzy=fuzzy)
    if len(active) == 1:
        others = len(cands) - 1
        return AnimalResolution(ref, "found", active[0], cands, fuzzy=fuzzy,
                                note=f"Номер/кличка «{ref}» встречается ещё у {others} выбывш. животн.; выбрано животное в стаде.")
    return AnimalResolution(ref, "ambiguous", None, (active or cands)[:6], fuzzy=fuzzy)


def resolve(db: Session, ref: str) -> AnimalResolution:
    r = ref.strip()
    if not r:
        return AnimalResolution(ref, "not_found")
    if (re.fullmatch(r"(KZ)?T?\d{6,12}", r.upper()) and not r.isdigit()) or r.upper().startswith("KZ"):
        v = r.upper()
        return _pick(ref, _cands(db, or_(Animal.inzh == v, Animal.inzh.ilike(f"%{v[-9:]}"))))
    if r.isdigit():
        from app.models import AnimalIdentifier

        hist = select(AnimalIdentifier.animal_id).where(AnimalIdentifier.id_type == "inventory", AnimalIdentifier.value == r)
        return _pick(ref, _cands(db, or_(Animal.inventory_number == r, Animal.id.in_(hist))))
    exact = _cands(db, func.lower(Animal.name) == r.lower())
    if exact:
        return _pick(ref, exact)
    close = difflib.get_close_matches(r.lower(), [n.lower() for n in _names(db)], n=3, cutoff=0.8)
    if close:
        res = _pick(ref, _cands(db, func.lower(Animal.name).in_(close)), fuzzy=True)
        if res.status == "found":
            res.note = (res.note + " " if res.note else "") + f"Кличка «{ref}» не найдена точно; использовано ближайшее совпадение «{res.animal.name}»."
        return res
    return AnimalResolution(ref, "not_found")
