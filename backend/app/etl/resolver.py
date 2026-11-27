"""Historical identifier resolution.

Inventory numbers are re-used after animals leave the farm, so an event referencing
inventory «1027» must be linked to the animal that carried that number *on the event
date*. INZh (when present and valid) wins over inventory numbers. When no confident
answer exists the event is left unlinked and surfaced for manual review.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

TOLERANCE = timedelta(days=2)


@dataclass(frozen=True)
class Candidate:
    animal_id: int
    inventory: str
    start: date | None  # birth or arrival
    end: date | None  # departure
    inzh: str | None = None


@dataclass(frozen=True)
class Resolution:
    animal_id: int | None
    status: str  # resolved | resolved_low | ambiguous | unresolved
    confidence: float
    note: str | None = None


class AnimalIndex:
    def __init__(self, candidates: list[Candidate]):
        self.by_inv: dict[str, list[Candidate]] = defaultdict(list)
        self.by_inzh: dict[str, list[Candidate]] = defaultdict(list)
        for c in candidates:
            if c.inventory:
                self.by_inv[c.inventory].append(c)
            if c.inzh:
                self.by_inzh[c.inzh].append(c)

    def add(self, c: Candidate) -> None:
        if c.inventory:
            self.by_inv[c.inventory].append(c)
        if c.inzh:
            self.by_inzh[c.inzh].append(c)

    @staticmethod
    def _alive(c: Candidate, on: date) -> bool:
        return (c.start is None or c.start - TOLERANCE <= on) and (c.end is None or on <= c.end + TOLERANCE)

    def resolve(self, inventory: str | None, on: date | None, inzh: str | None = None) -> Resolution:
        if inzh:
            hits = self.by_inzh.get(inzh, [])
            if len(hits) == 1:
                c = hits[0]
                note = None
                if inventory:
                    by_inv = self._resolve_inventory(inventory, on)
                    if by_inv.animal_id is not None and by_inv.animal_id != c.animal_id:
                        note = f"по инв. № {inventory} на дату события числится другое животное; связь установлена по ИНЖ"
                    elif inventory not in {x.inventory for x in self.by_inv.get(inventory, []) if x.animal_id == c.animal_id}:
                        note = f"ИНЖ совпал, инв. № {inventory} отличается от реестра ({c.inventory})"
                return Resolution(c.animal_id, "resolved", 1.0, note)
            if len(hits) > 1:
                alive = [c for c in hits if on and self._alive(c, on)]
                if len(alive) == 1:
                    return Resolution(alive[0].animal_id, "resolved_low", 0.7, "ИНЖ дублируется в реестре, выбран по дате")
                return Resolution(None, "ambiguous", 0.0, f"ИНЖ {inzh} принадлежит {len(hits)} записям реестра")
        if not inventory:
            return Resolution(None, "unresolved", 0.0, "нет инв. № и ИНЖ")
        return self._resolve_inventory(inventory, on)

    def _resolve_inventory(self, inventory: str, on: date | None) -> Resolution:
        cands = self.by_inv.get(inventory, [])
        if not cands:
            return Resolution(None, "unresolved", 0.0, f"инв. № {inventory} не найден в реестре")
        if on is None:
            if len(cands) == 1:
                return Resolution(cands[0].animal_id, "resolved_low", 0.6, "дата события не указана")
            return Resolution(None, "ambiguous", 0.0, f"инв. № {inventory} использовался {len(cands)} животными, дата не указана")
        alive = [c for c in cands if self._alive(c, on)]
        if len(alive) == 1:
            conf = 1.0 if len(cands) == 1 else 0.95
            note = None if len(cands) == 1 else f"инв. № использовался {len(cands)} животными; выбрано по жизненному циклу на {on:%d.%m.%Y}"
            return Resolution(alive[0].animal_id, "resolved", conf, note)
        if len(alive) > 1:
            return Resolution(None, "ambiguous", 0.0, f"на {on:%d.%m.%Y} инв. № {inventory} числится за {len(alive)} животными")
        if len(cands) == 1:
            return Resolution(cands[0].animal_id, "resolved_low", 0.5, "дата события вне жизненного цикла животного")
        return Resolution(None, "ambiguous", 0.0, f"на {on:%d.%m.%Y} ни одно из {len(cands)} животных с инв. № {inventory} не числилось в стаде")
