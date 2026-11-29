"""Manual merge of duplicate animal records (preview → confirm → merge; undo)."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P
from app.db.session import get_db
from app.models import Animal, AnimalMerge
from app.services import merge as M
from app.services.audit import audit

router = APIRouter(prefix="/api/merges", tags=["identity"])


def _pair(db: Session, source_id: int, target_id: int) -> tuple[Animal, Animal]:
    s, t = db.get(Animal, source_id), db.get(Animal, target_id)
    if not s or not t:
        raise HTTPException(404, "Животное не найдено")
    return s, t


@router.get("/candidates", summary="Кандидаты на объединение (из замечаний идентификации)")
def candidates(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_MERGE))):
    return {"items": M.candidates(db)}


@router.get("/preview", summary="Сравнение двух записей: различия, конфликты, что будет перенесено")
def preview(source_id: int, target_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_MERGE))):
    s, t = _pair(db, source_id, target_id)
    try:
        return M.preview(db, s, t)
    except M.MergeError as e:
        raise HTTPException(422, str(e)) from None


class MergeIn(BaseModel):
    source_id: int = Field(description="Дубликат, который будет присоединён")
    target_id: int = Field(description="Каноническая запись, которая останется")
    field_choices: dict[str, str] = Field(default_factory=dict, description="поле → source|target")
    note: str = Field(min_length=5, max_length=2000, description="Основание: что проверено (бирка, документы)")
    acknowledge_conflicts: bool = False


@router.post("", status_code=201, summary="Объединить записи (все события сохраняются, можно отменить)")
def merge(body: MergeIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
          current: CurrentUser = Depends(require(P.ANIMALS_MERGE))):
    s, t = _pair(db, body.source_id, body.target_id)
    db.execute(select(Animal.id).where(Animal.id.in_([s.id, t.id])).with_for_update())
    try:
        rec = M.execute(db, s, t, body.field_choices, body.note, body.acknowledge_conflicts, current.id, current.name)
    except M.MergeError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from None
    audit(db, current, "animal.merge", "animal", t.id, {"merge_id": rec.id, "source_id": s.id, "moved": {k: len(v) for k, v in rec.moved.items()},
                                                       "choices": rec.field_choices, "note": body.note}, client_ip(request))
    db.commit()
    from app.api.routes.events import recheck_quality

    bg.add_task(recheck_quality, t.id)
    return M.merge_dict(rec)


class UndoIn(BaseModel):
    note: str = Field(min_length=5, max_length=2000)


@router.post("/{merge_id}/undo", summary="Отменить объединение (вернуть все перенесённые записи)")
def undo(merge_id: int, body: UndoIn, request: Request, bg: BackgroundTasks, db: Session = Depends(get_db),
         current: CurrentUser = Depends(require(P.ANIMALS_MERGE))):
    rec = db.get(AnimalMerge, merge_id)
    if not rec:
        raise HTTPException(404, "Объединение не найдено")
    try:
        M.undo(db, rec, current.name)
    except M.MergeError as e:
        raise HTTPException(422, str(e)) from None
    audit(db, current, "animal.merge_undo", "animal", rec.target_id, {"merge_id": rec.id, "note": body.note}, client_ip(request))
    db.commit()
    from app.api.routes.events import recheck_quality

    bg.add_task(recheck_quality, rec.target_id, rec.source_id)
    return M.merge_dict(rec)


@router.get("", summary="История объединений")
def history(animal_id: int | None = None, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ANIMALS_READ))):
    stmt = select(AnimalMerge).order_by(AnimalMerge.id.desc()).limit(200)
    if animal_id:
        stmt = stmt.where((AnimalMerge.source_id == animal_id) | (AnimalMerge.target_id == animal_id))
    return {"items": [M.merge_dict(m) for m in db.scalars(stmt)]}
