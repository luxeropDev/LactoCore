"""Herd registry and the digital animal passport."""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import farm_today
from app.core.config import get_settings
from app.core.deps import CurrentUser, client_ip, get_current_user, require
from app.core.permissions import P
from app.db.session import get_db
from app.etl.normalize import STATUS_LABELS, normalize_inzh
from app.models import (
    Animal,
    AnimalIdentifier,
    Anomaly,
    Breed,
    MilkRestriction,
    TechGroup,
)
from app.pdf.passport import build_passport_pdf, qr_png, verify_url
from app.services import passport as PS
from app.services import serializers as S
from app.services.audit import audit
from app.services.dataset import dataset_state

router = APIRouter(prefix="/api/animals", tags=["animals"])
SEV_RANK = case((Anomaly.severity == "critical", 4), (Anomaly.severity == "high", 3), (Anomaly.severity == "medium", 2), else_=1)
SEV_NAME = {4: "critical", 3: "high", 2: "medium", 1: "low"}


def get_animal(db: Session, animal_id: int) -> Animal:
    a = db.get(Animal, animal_id)
    if not a:
        raise HTTPException(404, "Животное не найдено")
    return a


def _registry_query(q: str | None, group_id: int | None, status: str | None, breed_id: int | None, sex: str | None,
                    alerts: bool | None, needs_review: bool | None, restricted: bool | None) -> tuple[Select, object, object]:
    alert_sq = select(Anomaly.animal_id, func.count().label("n"), func.max(SEV_RANK).label("sev")) \
        .where(Anomaly.status == "open", Anomaly.animal_id.is_not(None)).group_by(Anomaly.animal_id).subquery()
    today = farm_today()
    restr_sq = select(MilkRestriction.animal_id).where(MilkRestriction.status == "active",
                                                       or_(MilkRestriction.end_date.is_(None), MilkRestriction.end_date >= today)).distinct().subquery()
    stmt = select(Animal, alert_sq.c.n, alert_sq.c.sev, restr_sq.c.animal_id.label("restricted")) \
        .outerjoin(alert_sq, alert_sq.c.animal_id == Animal.id).outerjoin(restr_sq, restr_sq.c.animal_id == Animal.id)
    if q:
        s = q.strip()
        inzh_norm = normalize_inzh(s).value or s.replace(" ", "").upper()
        like = f"%{s.replace('%', '').replace('_', '')}%"
        hist = select(AnimalIdentifier.animal_id).where(AnimalIdentifier.id_type == "inventory", AnimalIdentifier.value == s)
        stmt = stmt.where(or_(Animal.inventory_number == s, Animal.id.in_(hist), Animal.inzh.ilike(f"%{inzh_norm}%"), Animal.inzh_raw.ilike(like),
                              Animal.name.ilike(like), Animal.foreign_id.ilike(like)))
    if group_id:
        stmt = stmt.where(Animal.current_group_id == group_id)
    if status:
        sts = [x for x in status.split(",") if x]
        stmt = stmt.where(Animal.status.in_(sts))
    else:
        stmt = stmt.where(Animal.status != "merged")  # merged duplicates are shown only when asked for explicitly
    if breed_id:
        stmt = stmt.where(Animal.breed_id == breed_id)
    if sex in ("F", "M"):
        stmt = stmt.where(Animal.sex == sex)
    if alerts is True:
        stmt = stmt.where(alert_sq.c.n > 0)
    if needs_review is True:
        stmt = stmt.where(Animal.needs_review.is_(True))
    if restricted is True:
        stmt = stmt.where(restr_sq.c.animal_id.is_not(None))
    return stmt, alert_sq, restr_sq


SORTS = {"name": Animal.name, "inventory_number": Animal.inventory_number, "inzh": Animal.inzh, "birth_date": Animal.birth_date,
         "status": Animal.status, "breed": Animal.breed_id, "group": Animal.current_group_id}


def _row(a: Animal, n, sev, restricted) -> dict:
    out = S.animal_brief(a)
    out.update({"alerts": n or 0, "alert_severity": SEV_NAME.get(sev) if sev else None, "restricted": bool(restricted),
                "needs_review": a.needs_review, "origin_type": a.origin_type})
    return out


@router.get("", summary="Реестр животных (поиск, фильтры, сортировка, пагинация)")
def registry(
    q: str | None = None, group_id: int | None = None, status: str | None = Query(None, description="active,sold,culled,dead,departed"),
    breed_id: int | None = None, sex: str | None = None, alerts: bool | None = None, needs_review: bool | None = None,
    restricted: bool | None = None, sort: str = "inventory_number", order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_READ)),
):
    stmt, alert_sq, _r = _registry_query(q, group_id, status, breed_id, sex, alerts, needs_review, restricted)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    if sort == "alerts":
        col = func.coalesce(alert_sq.c.sev * 1000 + alert_sq.c.n, 0)
    elif sort == "inventory_number":
        col = func.lpad(func.coalesce(Animal.inventory_number, ""), 12, "0")
    else:
        col = SORTS.get(sort, Animal.inventory_number)
    stmt = stmt.order_by(col.desc().nulls_last() if order == "desc" else col.asc().nulls_last(), Animal.id)
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [_row(*r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/lookup", summary="Быстрый поиск для глобального поиска и выбора животного")
def lookup(q: str = Query(..., min_length=1), active_only: bool = False, limit: int = Query(8, le=30),
           db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_READ))):
    stmt, *_ = _registry_query(q, None, "active" if active_only else None, None, None, None, None, None)
    exact_first = case((Animal.inventory_number == q.strip(), 0), else_=1)
    rows = db.execute(stmt.order_by(exact_first, case((Animal.status == "active", 0), else_=1), Animal.birth_date.desc()).limit(limit)).all()
    return [_row(*r) for r in rows]


@router.get("/export", summary="Экспорт реестра в CSV/XLSX с учётом фильтров")
def export(request: Request, fmt: Literal["csv", "xlsx"] = "xlsx", q: str | None = None, group_id: int | None = None, status: str | None = None,
           breed_id: int | None = None, sex: str | None = None, alerts: bool | None = None, ids: str | None = None,
           db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.EXPORT))):
    stmt, *_ = _registry_query(q, group_id, status, breed_id, sex, alerts, None, None)
    if ids:
        stmt = stmt.where(Animal.id.in_([int(x) for x in ids.split(",") if x.isdigit()]))
    rows = [_row(*r) for r in db.execute(stmt.order_by(Animal.inventory_number).limit(50000)).all()]
    headers = ["Инв. №", "ИНЖ", "Кличка", "Пол", "Порода", "Дата рождения", "Возраст", "Группа", "Статус", "Открытых замечаний", "Ограничение на молоко"]
    data = [[r["inventory_number"], r["inzh"] or r["inzh_raw"], r["name"], {"F": "Ж", "M": "М"}.get(r["sex"] or "", ""), r["breed"], r["birth_date"],
             r["age"], r["group"], r["status_label"], r["alerts"], "да" if r["restricted"] else ""] for r in rows]
    audit(db, current, "registry.export", "animal", None, {"format": fmt, "rows": len(data)}, client_ip(request))
    db.commit()
    return tabular_response("lactocore-registry", headers, data, fmt)


def tabular_response(name: str, headers: list[str], data: list[list], fmt: str):
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(headers)
        w.writerows(data)
        return Response(("﻿" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Данные"
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="EEF2EC")
    for r in data:
        ws.append(r)
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(40, max(10, max(len(str(c.value or "")) for c in col[:200]) + 2))
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


class AnimalIn(BaseModel):
    inventory_number: str = Field(min_length=1, max_length=32)
    inzh: str | None = Field(None, max_length=64)
    name: str | None = Field(None, max_length=128)
    sex: Literal["F", "M"]
    breed_id: int | None = None
    birth_date: date
    mother_id: int | None = None
    father_bull_id: int | None = None
    origin_type: Literal["own", "purchase", "import"] = "own"
    origin_country: str | None = None
    foreign_id: str | None = None
    arrival_date: date | None = None
    group_id: int | None = None
    notes: str | None = None


@router.post("", status_code=201, summary="Зарегистрировать животное")
def create_animal(body: AnimalIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_WRITE))):
    if body.birth_date > farm_today():
        raise HTTPException(422, "Дата рождения в будущем")
    inzh = normalize_inzh(body.inzh, get_settings().inzh_pattern)
    if body.inzh and inzh.status == "malformed":
        raise HTTPException(422, f"ИНЖ «{body.inzh}»: {inzh.note}")
    if inzh.value and db.scalar(select(Animal.id).where(Animal.inzh == inzh.value)):
        raise HTTPException(409, f"ИНЖ {inzh.value} уже зарегистрирован в реестре")
    inv = body.inventory_number.strip()
    if db.scalar(select(Animal.id).where(Animal.inventory_number == inv, Animal.status == "active")):
        raise HTTPException(409, f"Инв. № {inv} уже занят животным со статусом «В стаде»")
    if body.mother_id and not db.get(Animal, body.mother_id):
        raise HTTPException(422, "Мать не найдена")
    if body.breed_id and not db.get(Breed, body.breed_id):
        raise HTTPException(422, "Порода не найдена")
    if body.group_id and not db.get(TechGroup, body.group_id):
        raise HTTPException(422, "Группа не найдена")
    if body.arrival_date and body.arrival_date < body.birth_date:
        raise HTTPException(422, "Дата поступления раньше даты рождения")
    a = Animal(inventory_number=inv, inzh=inzh.value, inzh_raw=body.inzh, inzh_status=inzh.status if body.inzh else "missing", name=body.name,
               sex=body.sex, breed_id=body.breed_id, birth_date=body.birth_date, mother_id=body.mother_id, father_bull_id=body.father_bull_id,
               origin_type=body.origin_type, origin_country=body.origin_country, foreign_id=body.foreign_id, arrival_date=body.arrival_date,
               current_group_id=body.group_id, status="active", notes=body.notes, created_by_id=current.id)
    db.add(a)
    db.flush()
    start = body.arrival_date if body.origin_type != "own" and body.arrival_date else body.birth_date
    db.add(AnimalIdentifier(animal_id=a.id, id_type="inventory", value=inv, value_raw=inv, valid_from=start, source="Ручной ввод"))
    if inzh.value:
        db.add(AnimalIdentifier(animal_id=a.id, id_type="inzh", value=inzh.value, value_raw=body.inzh, valid_from=start, source="Ручной ввод"))
    audit(db, current, "animal.create", "animal", a.id, {"inventory_number": inv, "inzh": inzh.value}, client_ip(request))
    db.commit()
    return S.animal_brief(a)


class AnimalPatch(BaseModel):
    name: str | None = None
    inzh: str | None = None
    inventory_number: str | None = None
    breed_id: int | None = None
    birth_date: date | None = None
    mother_id: int | None = None
    father_bull_id: int | None = None
    origin_country: str | None = None
    foreign_id: str | None = None
    notes: str | None = None
    needs_review: bool | None = None
    reason: str | None = Field(None, max_length=500, description="Основание изменения (для журнала аудита)")


@router.patch("/{animal_id}", summary="Изменить данные реестра (с сохранением истории идентификаторов)")
def update_animal(animal_id: int, body: AnimalPatch, request: Request, db: Session = Depends(get_db),
                  current: CurrentUser = Depends(require(P.ANIMALS_WRITE))):
    a = get_animal(db, animal_id)
    changes: dict = {}
    data = body.model_dump(exclude_unset=True)
    reason = data.pop("reason", None)
    today = farm_today()
    # validate references before touching anything (a bad id must be a 422, not a database error)
    if data.get("birth_date") and data["birth_date"] > today:
        raise HTTPException(422, "Дата рождения в будущем")
    if data.get("mother_id") is not None:
        if data["mother_id"] == a.id:
            raise HTTPException(422, "Животное не может быть собственной матерью")
        mother = db.get(Animal, data["mother_id"])
        if not mother:
            raise HTTPException(422, "Мать не найдена")
        if mother.sex == "M":
            raise HTTPException(422, "Указанное животное — самец и не может быть матерью")
        born = data.get("birth_date") or a.birth_date
        if born and mother.birth_date and mother.birth_date >= born:
            raise HTTPException(422, "Мать родилась позже животного")
    if data.get("breed_id") is not None and not db.get(Breed, data["breed_id"]):
        raise HTTPException(422, "Порода не найдена")
    if data.get("father_bull_id") is not None:
        from app.models import Bull

        if not db.get(Bull, data["father_bull_id"]):
            raise HTTPException(422, "Бык не найден в справочнике")
    if "inzh" in data and data["inzh"] != a.inzh:
        res = normalize_inzh(data.pop("inzh"), get_settings().inzh_pattern)
        if res.status == "malformed" or not res.value:
            raise HTTPException(422, f"ИНЖ: {res.note or 'не указан'}")
        other = db.scalar(select(Animal.id).where(Animal.inzh == res.value, Animal.id != a.id))
        if other:
            raise HTTPException(409, f"ИНЖ {res.value} уже принадлежит животному #{other}")
        for ident in a.identifiers:
            if ident.id_type == "inzh" and ident.is_current:
                ident.is_current, ident.valid_to = False, today
        db.add(AnimalIdentifier(animal_id=a.id, id_type="inzh", value=res.value, value_raw=res.raw, valid_from=today, source=f"Исправление: {current.user.username}"))
        changes["inzh"] = [a.inzh or a.inzh_raw, res.value]
        a.inzh, a.inzh_raw, a.inzh_status = res.value, res.raw, "valid"
    else:
        data.pop("inzh", None)
    if "inventory_number" in data and data["inventory_number"] and data["inventory_number"] != a.inventory_number:
        new = data.pop("inventory_number").strip()
        if db.scalar(select(Animal.id).where(Animal.inventory_number == new, Animal.status == "active", Animal.id != a.id)):
            raise HTTPException(409, f"Инв. № {new} занят другим животным в стаде")
        for ident in a.identifiers:
            if ident.id_type == "inventory" and ident.is_current:
                ident.is_current, ident.valid_to = False, today
        db.add(AnimalIdentifier(animal_id=a.id, id_type="inventory", value=new, value_raw=new, valid_from=today, source=f"Перенумерация: {current.user.username}"))
        changes["inventory_number"] = [a.inventory_number, new]
        a.inventory_number = new
    else:
        data.pop("inventory_number", None)
    for k, v in data.items():
        old = getattr(a, k)
        if old != v:
            changes[k] = [str(old) if old is not None else None, str(v) if v is not None else None]
            setattr(a, k, v)
    if changes:
        audit(db, current, "animal.update", "animal", a.id, {"changes": changes, "reason": reason}, client_ip(request))
    db.commit()
    return S.animal_full(a)


@router.get("/{animal_id}", summary="Паспорт: заголовок и обзор")
def passport(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_READ))):
    a = get_animal(db, animal_id)
    out = PS.overview(db, a, current)
    out["verify_url"] = verify_url(a.public_token)
    out["permissions"] = {"vet": current.has(P.VET_READ), "repro": current.has(P.REPRO_READ), "edit": current.has(P.ANIMALS_WRITE)}
    return out


@router.get("/{animal_id}/timeline", summary="Единая хронология событий")
def animal_timeline(animal_id: int, category: str | None = None, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_READ))):
    items = PS.timeline(db, get_animal(db, animal_id), current)
    if category and category != "all":
        items = [i for i in items if i["category"] == category]
    return {"items": items}


@router.get("/{animal_id}/reproduction")
def animal_reproduction(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.REPRO_READ))):
    a = get_animal(db, animal_id)
    data = PS.load(db, a.id)
    return {"state": PS.reproductive_state(a, data), "inseminations": [S.insemination(i) for i in reversed(data["ins"])]}


@router.get("/{animal_id}/calvings")
def animal_calvings(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.CALVING_READ))):
    data = PS.load(db, get_animal(db, animal_id).id)
    return {"items": [S.calving(c) for c in reversed(data["calv"])]}


@router.get("/{animal_id}/productivity")
def animal_productivity(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.MILK_READ))):
    return PS.productivity(db, get_animal(db, animal_id))


@router.get("/{animal_id}/health", summary="Здоровье. Полные записи — только при праве veterinary:read")
def animal_health(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_READ))):
    a = get_animal(db, animal_id)
    data = PS.load(db, a.id)
    full = current.has(P.VET_READ)
    events = data["vev"] + PS.group_vaccinations(db, a, data)
    return {
        "access": "full" if full else "limited",
        "records": [S.vet_record(v, full=True) for v in reversed(data["vet"])] if full else [],
        "records_count": len(data["vet"]),
        "events": [S.vet_event(e) for e in sorted(events, key=lambda e: e.event_date or date.min, reverse=True)],
        "restrictions": [S.restriction(r) for r in data["rst"]],
    }


@router.get("/{animal_id}/movements")
def animal_movements(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.MOVEMENTS_READ))):
    data = PS.load(db, get_animal(db, animal_id).id)
    return {"items": [S.movement(m) for m in reversed(data["mov"])], "departures": [S.departure(d) for d in data["dep"]]}


@router.get("/{animal_id}/pedigree")
def animal_pedigree(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.PEDIGREE_READ))):
    return PS.pedigree(db, get_animal(db, animal_id))


@router.get("/{animal_id}/genealogy", summary="Генеалогия: предки (до 4 поколений), потомки, полнота родословной")
def genealogy(animal_id: int, generations: int = Query(4, ge=1, le=6), db: Session = Depends(get_db),
              _: CurrentUser = Depends(require(P.PEDIGREE_READ))):
    from app.services import genealogy as G

    a = get_animal(db, animal_id)
    tree = G.ancestors(db, a, generations)
    return {"tree": tree, "descendants": G.descendants(db, a, 2), "completeness": G.completeness(tree, 3),
            "note": "Родословная быков не ведётся: ветви на быке заканчиваются."}


@router.get("/{animal_id}/relationship-check", summary="Проверка возможного родства с быком перед осеменением")
def relationship(animal_id: int, bull_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.REPRO_READ))):
    from app.models import Bull
    from app.services.genealogy import relationship_check

    a = get_animal(db, animal_id)
    b = db.get(Bull, bull_id)
    if not b:
        raise HTTPException(404, "Бык не найден")
    return relationship_check(db, a, b)


@router.get("/{animal_id}/documents")
def animal_documents(animal_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_READ))):
    a = get_animal(db, animal_id)
    out = PS.documents_summary(db, a)
    out.update({"verify_url": verify_url(a.public_token), "qr_url": f"/api/animals/{a.id}/qr.png", "pdf_url": f"/api/animals/{a.id}/passport.pdf",
                "can_view_vet": current.has(P.VET_READ)})
    return out


@router.get("/{animal_id}/qr.png", summary="QR-код со ссылкой на страницу проверки")
def animal_qr(animal_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_READ))):
    a = get_animal(db, animal_id)
    return Response(qr_png(verify_url(a.public_token)), media_type="image/png")


def passport_payload(db: Session, a: Animal, current: CurrentUser) -> dict:
    data = PS.load(db, a.id)
    mother = db.get(Animal, a.mother_id) if a.mother_id else None
    events = data["vev"] + PS.group_vaccinations(db, a, data)
    return {
        "animal": S.animal_full(a), "mother": S.animal_brief(mother), "farm": get_settings().farm_name, "verify_url": verify_url(a.public_token),
        "is_demo": dataset_state(db)["has_demo"],
        "reproductive_state": PS.reproductive_state(a, data),
        "inseminations": [S.insemination(i) for i in data["ins"]] if current.has(P.REPRO_READ) else None,
        "calvings": [S.calving(c) for c in data["calv"]] if current.has(P.CALVING_READ) else None,
        "productivity": PS.productivity(db, a) if current.has(P.MILK_READ) else None,
        "vet_records": [S.vet_record(v) for v in data["vet"]] if current.has(P.VET_READ) else None,
        "vet_summary": f"Ветеринарных записей: {len(data['vet'])}. Подробности доступны ветврачу, зоотехнику и руководителю." if not current.has(P.VET_READ) else None,
        "vet_events": [S.vet_event(e) for e in sorted(events, key=lambda e: e.event_date or date.min)],
        "restrictions": [S.restriction(r) for r in data["rst"] if r.status == "active" and (r.end_date is None or r.end_date >= farm_today())],
        "movements": [S.movement(m) for m in data["mov"]],
        "departures": [S.departure(d) for d in data["dep"]],
    }


@router.get("/{animal_id}/passport.pdf", summary="PDF-паспорт животного (содержимое зависит от роли)")
def animal_pdf(animal_id: int, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANIMALS_READ))):
    a = get_animal(db, animal_id)
    pdf = build_passport_pdf(passport_payload(db, a, current))
    audit(db, current, "passport.pdf", "animal", a.id, None, client_ip(request))
    db.commit()
    fname = f"passport-{a.inzh or a.inventory_number or a.id}.pdf"
    return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ---------------------------------------------------------------- dictionaries used by forms
dict_router = APIRouter(prefix="/api/dictionaries", tags=["dictionaries"])


@dict_router.get("", summary="Справочники: группы, породы, быки, статусы")
def dictionaries(db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    from app.models import Bull

    return {
        "groups": [{"id": g.id, "code": g.code, "name": g.name, "category": g.category} for g in db.scalars(select(TechGroup).order_by(TechGroup.sort_order))],
        "breeds": [{"id": b.id, "code": b.code, "name": b.name, "aliases": b.aliases} for b in db.scalars(select(Breed).order_by(Breed.name))],
        "bulls": [{"id": b.id, "code": b.code, "name": b.display_name, "country": b.country} for b in db.scalars(select(Bull).order_by(Bull.name))],
        "statuses": [{"code": k, "label": v} for k, v in STATUS_LABELS.items()],
    }


