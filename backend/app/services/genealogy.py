"""Genealogy: ancestors / descendants and a relationship check before insemination.

Data model reality: cows have ``mother_id`` (cow) and ``father_bull_id`` (bull from the bull
dictionary); bulls themselves have no recorded parents. So a common ancestor of a planned calf
can only be found when the candidate bull appears somewhere in the cow's *known* ancestry
(her sire, her dam's sire, ...), or when the bull's daughters/granddaughters are the cow's
maternal line. The check reports exactly which paths were examined and how complete the
pedigree is; "no relationship found" with an incomplete pedigree is reported as *not proven*,
never as "no inbreeding".

Wright's coefficient for the planned calf with a single common ancestor A = the bull himself:
F = (1/2)^(n1 + n2 + 1) with n1 = 0 (sire is A) and n2 = generations from dam to A, assuming
F_A = 0 (bull pedigree unknown). Sire × daughter → 0.25, × granddaughter → 0.125, …
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Animal, Bull
from app.services import serializers as S

MAX_GENERATIONS = 4
WARN_F = 0.0625  # ≥ great-granddaughter level; configurable per farm via settings in future


def _animal_node(a: Animal) -> dict:
    return {"kind": "animal", "id": a.id, "name": a.name, "inzh": a.inzh, "inventory_number": a.inventory_number,
            "birth_date": S.d(a.birth_date), "breed": a.breed.name if a.breed else a.breed_raw, "sex": a.sex,
            "status": a.status, "status_label": S.STATUS_LABELS.get(a.status, a.status)}


def _bull_node(b: Bull) -> dict:
    return {"kind": "bull", "id": b.id, "name": b.display_name, "code": b.code, "country": b.country}


def ancestors(db: Session, a: Animal, generations: int = MAX_GENERATIONS) -> dict:
    """Nested tree with ``unknown`` markers (raw reference kept) where a parent is not linked."""
    cache: dict[int, Animal | None] = {}

    def get(i: int | None) -> Animal | None:
        if not i:
            return None
        if i not in cache:
            cache[i] = db.get(Animal, i)
        return cache[i]

    def node(x: Animal, depth: int) -> dict:
        n = _animal_node(x)
        n["generation"] = depth
        if depth >= generations:
            n["truncated"] = bool(x.mother_id or x.father_bull_id)
            return n
        m = get(x.mother_id)
        n["mother"] = node(m, depth + 1) if m else ({"kind": "unknown", "ref": x.mother_ref_raw, "generation": depth + 1})
        n["father"] = ({**_bull_node(x.father), "generation": depth + 1} if x.father else
                       {"kind": "unknown", "ref": x.father_ref_raw, "generation": depth + 1})
        return n

    return node(a, 0)


def completeness(tree: dict, generations: int = 3) -> dict:
    """Known ancestors per generation (bulls terminate a branch — their parents are not recorded)."""
    per = {g: {"known": 0, "possible": 0} for g in range(1, generations + 1)}

    def walk(n: dict | None, g: int, possible: bool):
        if g > generations or n is None:
            return
        if g >= 1:
            per[g]["possible"] += 1
            if n.get("kind") in ("animal", "bull"):
                per[g]["known"] += 1
        if n.get("kind") == "animal":
            walk(n.get("mother"), g + 1, True)
            walk(n.get("father"), g + 1, True)
        elif g + 1 <= generations:
            # unknown or bull: both its parents are unknown slots
            for _ in range(2):
                walk({"kind": "unknown"}, g + 1, False)

    walk(tree.get("mother"), 1, True)
    walk(tree.get("father"), 1, True)
    total_k = sum(v["known"] for v in per.values())
    total_p = sum(v["possible"] for v in per.values())
    return {"by_generation": [{"generation": g, **v} for g, v in per.items()], "known": total_k, "of": total_p,
            "share": round(total_k / total_p, 3) if total_p else None}


def descendants(db: Session, a: Animal, generations: int = 2) -> list[dict]:
    out = []
    level = [a.id]
    for g in range(1, generations + 1):
        kids = db.scalars(select(Animal).where(Animal.mother_id.in_(level), Animal.status != "merged").order_by(Animal.birth_date)).all() if level else []
        out += [{**_animal_node(k), "generation": g, "mother_id": k.mother_id} for k in kids]
        level = [k.id for k in kids]
    return out


def relationship_check(db: Session, cow: Animal, bull: Bull) -> dict[str, Any]:
    """Is the candidate bull a known ancestor of the cow? Walk her maternal line and every sire on it."""
    paths: list[dict] = []
    examined: list[str] = []
    chain: list[Animal] = [cow]
    cur = cow
    gen = 0
    while cur is not None and gen < MAX_GENERATIONS:
        label = "корова" if gen == 0 else ("мать" if gen == 1 else ("бабушка по матери" if gen == 2 else f"прабабушка ({gen}-е пок.)"))
        if cur.father_bull_id:
            examined.append(f"отец ({'коровы' if gen == 0 else label}) — {cur.father.display_name if cur.father else cur.father_bull_id}")
            if cur.father_bull_id == bull.id:
                n2 = gen + 1  # generations from the cow (dam of the calf) to the bull
                f = 0.5 ** (0 + n2 + 1)
                who = "отец коровы" if gen == 0 else f"отец её линии: {label}"
                paths.append({"generations_from_cow": n2, "via": [S.animal_brief(x) for x in chain], "role": who,
                              "relationship": {1: "дочь быка", 2: "внучка быка", 3: "правнучка быка"}.get(n2, f"потомок в {n2}-м поколении"),
                              "offspring_inbreeding": round(f, 5)})
        else:
            examined.append(f"отец ({'коровы' if gen == 0 else label}) — неизвестен")
        nxt = db.get(Animal, cur.mother_id) if cur.mother_id else None
        if nxt is None and gen + 1 < MAX_GENERATIONS:
            examined.append(f"мать ({'коровы' if gen == 0 else label}) — неизвестна, дальнейшая линия не проверяется")
        cur = nxt
        if cur is not None:
            chain.append(cur)
        gen += 1
    tree = ancestors(db, cow, 3)
    comp = completeness(tree, 3)
    f_total = round(sum(p["offspring_inbreeding"] for p in paths), 5)
    if paths:
        level = "warning" if f_total >= WARN_F else "notice"
        msg = (f"Возможно родственное спаривание: бык {bull.display_name} — {paths[0]['relationship']}. "
               f"Ожидаемый коэффициент инбридинга телёнка ≈ {f_total * 100:.2f}% (по известной родословной).")
    elif comp["share"] is not None and comp["share"] >= 0.5:
        level, msg = "clear_known", ("По известной родословной бык не является предком коровы. Проверены линии, перечисленные ниже; "
                                     "родство через предков быка не оценивается (их родословная не ведётся).")
    else:
        level, msg = "insufficient", ("Родословная коровы неполная — отсутствие родства не доказано. Проверены только известные линии; "
                                      "уточните происхождение перед осеменением.")
    return {"level": level, "message": msg, "paths": paths, "offspring_inbreeding": f_total, "warn_threshold": WARN_F,
            "examined": examined, "completeness": comp, "bull": _bull_node(bull), "cow": S.animal_brief(cow),
            "method": "Поиск быка среди известных предков коровы (до 4 поколений по материнской линии); F = Σ(1/2)^(n1+n2+1), F предка = 0.",
            "blocking": False}
