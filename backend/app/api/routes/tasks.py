"""«Задачи на сегодня»: role-aware operational task list computed from recorded facts."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P
from app.db.session import get_db
from app.models import AppSetting
from app.services import tasks as T
from app.services.audit import audit

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.get("/today", summary="Задачи на сегодня для текущей роли")
def today(kind: str | None = None, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.TASKS_READ))):
    out = T.compute(db, current.permissions, current.id)
    if kind:
        out["items"] = [t for t in out["items"] if t["kind"] == kind]
    return out


class MarkIn(BaseModel):
    key: str = Field(min_length=3, max_length=160)
    status: Literal["done", "dismissed"]
    note: str | None = Field(None, max_length=1000)


@router.post("/mark", status_code=201, summary="Отметить задачу выполненной или неактуальной")
def mark(body: MarkIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.TASKS_READ))):
    if body.key.startswith("restriction:"):
        raise HTTPException(422, "Задача по ограничению на молоко закрывается только снятием ограничения ветврачом")
    if body.status == "dismissed" and not (body.note and len(body.note.strip()) >= 3):
        raise HTTPException(422, "Укажите, почему задача неактуальна")
    m = T.mark(db, body.key, body.status, body.note, current.user)
    audit(db, current, f"task.{body.status}", "task", body.key, {"note": body.note}, client_ip(request))
    db.commit()
    return {"id": m.id, "key": m.task_key, "status": m.status}


class RulesIn(BaseModel):
    pregnancy_check_from_days: int = Field(ge=20, le=60)
    pregnancy_check_to_days: int = Field(ge=20, le=90)
    gestation_days: int = Field(ge=260, le=300)
    dry_off_before_calving_days: int = Field(ge=30, le=90)
    calving_soon_days: int = Field(ge=1, le=60)
    horizon_days: int = Field(ge=1, le=30)


@router.get("/rules", summary="Правила расчёта задач (регламент хозяйства)")
def get_rules(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.TASKS_READ))):
    return {"rules": T.rules(db), "labels": T.RULE_LABELS}


@router.put("/rules", summary="Утвердить правила расчёта задач (руководитель)")
def put_rules(body: RulesIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    if body.pregnancy_check_to_days < body.pregnancy_check_from_days:
        raise HTTPException(422, "Окончание окна УЗИ раньше начала")
    val = {**body.model_dump(), "confirmed": True, "confirmed_by": current.name}
    st = db.get(AppSetting, "task_rules")
    before = st.value if st else None
    if st:
        st.value = val
    else:
        db.add(AppSetting(key="task_rules", value=val))
    audit(db, current, "settings.task_rules", "settings", "task_rules", {"before": before, "after": val}, client_ip(request))
    db.commit()
    return {"rules": val}
