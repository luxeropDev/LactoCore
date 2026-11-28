from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, require
from app.core.permissions import P
from app.db.session import get_db
from app.services import analytics, screening

router = APIRouter(prefix="/api/herd", tags=["herd"])


@router.get("/dashboard", summary="Данные главного экрана (KPI, распределения, тренды, сигналы)")
def dashboard(months: int = Query(12, ge=1, le=120), db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.DASHBOARD))):
    data = analytics.dashboard(db, months)
    if not current.has(P.QUALITY_READ):
        data["alerts"] = [a for a in data["alerts"] if a["kind"] == "restriction"]
        data["data_quality"] = None
    if not current.has(P.MILK_READ):
        data["productivity"] = []
    if not current.has(P.AUDIT_READ):  # who-did-what comes from the audit log
        data["recent_actions"] = []
    return data


@router.get("/analytics", summary="Аналитика стада")
def herd_analytics(year: int | None = None, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ANALYTICS))):
    data = analytics.herd_analytics(db, year)
    if not current.has(P.VET_READ):
        data["veterinary"] = None
    return data


@router.get("/screening", summary="Объяснимый скрининг здоровья вымени и продуктивности (правила, не диагноз)")
def herd_screening(level: str = Query("medium", pattern="^(low|medium|high)$"), limit: int | None = Query(None, le=500),
                   db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.MILK_READ))):
    return screening.screen(db, level, limit)
