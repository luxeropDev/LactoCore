"""ML platform API: registry, training/inference jobs, predictions, explanations, feedback."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P
from app.db.session import get_db
from app.ml import dataset, registry, service
from app.models import Animal, Anomaly, BackgroundJob, MilkMeasurement, MLFeedback, MLModel, MLPrediction
from app.services import jobs
from app.services import serializers as S
from app.services.audit import audit

router = APIRouter(prefix="/api/ml", tags=["ml"])
jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _pred(p: MLPrediction, model: MLModel | None = None) -> dict:
    return {"id": p.id, "model_id": p.model_id, "model": p.model_name, "version": model.version if model else None,
            "animal_id": p.animal_id, "measurement_id": p.measurement_id, "as_of": S.d(p.as_of), "target_date": S.d(p.target_date),
            "value": p.value, "lower": p.lower, "upper": p.upper, "flagged": p.flagged, "features": p.features, "explanation": p.explanation,
            "anomaly_id": p.anomaly_id, "created_at": p.created_at.isoformat() if p.created_at else None,
            "data_origin": model.data_origin if model else None}


@router.get("/overview", summary="Состояние ML: модели, данные, находки, обратная связь")
def overview(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ML_READ))):
    models = db.scalars(select(MLModel).order_by(MLModel.name, MLModel.version.desc())).all()
    fb = service.feedback_stats(db, [m.id for m in models]) if models else {}
    counts = dict(db.execute(select(MLPrediction.model_id, func.count()).group_by(MLPrediction.model_id)).all())
    flagged = dict(db.execute(select(MLPrediction.model_id, func.count()).where(MLPrediction.flagged.is_(True)).group_by(MLPrediction.model_id)).all())
    last_pred = dict(db.execute(select(MLPrediction.model_id, func.max(MLPrediction.created_at)).group_by(MLPrediction.model_id)).all())
    open_findings = dict(db.execute(select(Anomaly.code, func.count()).where(Anomaly.category == "ml", Anomaly.status.in_(["open", "reviewed"]))
                                    .group_by(Anomaly.code)).all())
    by_name: dict[str, dict] = {}
    for name, title in registry.MODEL_NAMES.items():
        versions = [m for m in models if m.name == name]
        dep = next((m for m in versions if m.status == "deployed"), None)
        by_name[name] = {
            "name": name, "title": title, "deployed": registry.model_dict(dep, full=False) if dep else None,
            "latest": registry.model_dict(versions[0], full=False) if versions else None,
            "versions": [{**registry.model_dict(m, full=False), "predictions": counts.get(m.id, 0), "flagged": flagged.get(m.id, 0),
                          "feedback": fb.get(m.id, {}),
                          "last_inference": last_pred[m.id].isoformat() if last_pred.get(m.id) else None} for m in versions],
        }
    recent_jobs = db.scalars(select(BackgroundJob).where(BackgroundJob.kind.like("ml.%")).order_by(BackgroundJob.id.desc()).limit(10)).all()
    return {"models": by_name, "diagnostics": dataset.diagnostics(db), "open_findings": open_findings,
            "jobs": [jobs.job_dict(j) for j in recent_jobs], "external_services": False,
            "runtime": registry.dependencies()}


@router.get("/models/{model_id}", summary="Карточка модели: метрики, признаки, объяснение, ограничения")
def model_detail(model_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ML_READ))):
    m = db.get(MLModel, model_id)
    if not m:
        raise HTTPException(404, "Модель не найдена")
    out = registry.model_dict(m)
    out["feedback"] = service.feedback_stats(db, [m.id]).get(m.id, {})
    out["predictions"] = db.scalar(select(func.count(MLPrediction.id)).where(MLPrediction.model_id == m.id))
    return out


class TrainIn(BaseModel):
    models: list[Literal["yield_forecast", "udder_risk", "milk_anomaly"]] | None = None
    deploy_if_passed: bool = False


@router.post("/train", status_code=202, summary="Обучить модели (фоновая задача, локально на CPU)")
def train(body: TrainIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ML_MANAGE))):
    job = jobs.enqueue(db, "ml.train", body.model_dump(), current, dedupe_key="ml.train")
    audit(db, current, "ml.train_queued", "job", job.id, body.model_dump(), client_ip(request))
    db.commit()
    jobs.notify()
    return jobs.job_dict(job)


@router.post("/infer", status_code=202, summary="Пересчитать прогнозы и находки развёрнутых моделей")
def infer(request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ML_MANAGE))):
    job = jobs.enqueue(db, "ml.infer", {}, current, dedupe_key="ml.infer:all")
    audit(db, current, "ml.infer_queued", "job", job.id, None, client_ip(request))
    db.commit()
    jobs.notify()
    return jobs.job_dict(job)


class DeployIn(BaseModel):
    note: str = Field(min_length=3, max_length=500, description="Основание решения (что проверено)")


@router.post("/models/{model_id}/deploy", summary="Развернуть версию (только прошедшую проверку) — в т.ч. откат на прежнюю")
def deploy(model_id: int, body: DeployIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ML_MANAGE))):
    prev = None
    m0 = db.get(MLModel, model_id)
    if m0:
        prev = registry.deployed(db, m0.name)
    try:
        m = registry.deploy(db, model_id, current.name)
    except registry.RegistryError as e:
        raise HTTPException(422, str(e)) from None
    audit(db, current, "ml.deploy", "ml_model", m.id, {"name": m.name, "version": m.version, "previous": prev.version if prev else None,
                                                      "note": body.note}, client_ip(request))
    job = jobs.enqueue(db, "ml.infer", {}, current, dedupe_key="ml.infer:all")
    db.commit()
    jobs.notify()
    return {**registry.model_dict(m, full=False), "inference_job": job.id}


@router.post("/models/{model_id}/archive", summary="Снять модель с эксплуатации")
def archive(model_id: int, body: DeployIn, request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.ML_MANAGE))):
    try:
        m = registry.archive(db, model_id)
    except registry.RegistryError as e:
        raise HTTPException(422, str(e)) from None
    audit(db, current, "ml.archive", "ml_model", m.id, {"name": m.name, "version": m.version, "note": body.note}, client_ip(request))
    db.commit()
    return registry.model_dict(m, full=False)


@router.get("/predictions", summary="Прогнозы и находки")
def predictions(model: Literal["yield_forecast", "udder_risk", "milk_anomaly"], flagged: bool | None = None,
                page: int = Query(1, ge=1), page_size: int = Query(25, le=200), db: Session = Depends(get_db),
                _: CurrentUser = Depends(require(P.ML_READ))):
    m = registry.deployed(db, model)
    if not m:
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "model": None}
    stmt = select(MLPrediction).where(MLPrediction.model_id == m.id)
    if flagged is not None:
        stmt = stmt.where(MLPrediction.flagged.is_(flagged))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = MLPrediction.value.desc() if model != "yield_forecast" else MLPrediction.as_of.desc()
    rows = db.scalars(stmt.order_by(order, MLPrediction.id).offset((page - 1) * page_size).limit(page_size)).all()
    animals = {a.id: S.animal_brief(a) for a in db.scalars(select(Animal).where(Animal.id.in_({r.animal_id for r in rows})))} if rows else {}
    return {"items": [{**_pred(r, m), "animal": animals.get(r.animal_id)} for r in rows], "total": total, "page": page, "page_size": page_size,
            "model": registry.model_dict(m, full=False)}


@router.get("/animals/{animal_id}", summary="ML для паспорта: текущие прогнозы/находки, объяснения, история прогноз vs факт")
def animal_ml(animal_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.ML_READ))):
    a = db.get(Animal, animal_id)
    if not a:
        raise HTTPException(404, "Животное не найдено")
    out: dict = {"models": {}}
    for name, title in registry.MODEL_NAMES.items():
        m = registry.deployed(db, name)
        if not m:
            out["models"][name] = {"title": title, "deployed": False}
            continue
        latest = db.scalar(select(MLPrediction).where(MLPrediction.animal_id == animal_id, MLPrediction.model_id == m.id)
                           .order_by(MLPrediction.as_of.desc(), MLPrediction.id.desc()).limit(1))
        out["models"][name] = {"title": title, "deployed": True, "model": registry.model_dict(m, full=False),
                               "latest": _pred(latest, m) if latest else None}
    # forecast history: every stored forecast with the actual yield measured near the target date
    hist = db.scalars(select(MLPrediction).where(MLPrediction.animal_id == animal_id, MLPrediction.model_name == "yield_forecast")
                      .order_by(MLPrediction.as_of)).all()
    milk = db.execute(select(MilkMeasurement.event_date, MilkMeasurement.milk_kg).where(
        MilkMeasurement.animal_id == animal_id, MilkMeasurement.is_valid.is_(True)).order_by(MilkMeasurement.event_date)).all()
    series = []
    for p in hist:
        actual = next((kg for d, kg in milk if p.target_date and abs((d - p.target_date).days) <= 15 and d > p.as_of), None)
        series.append({"as_of": S.d(p.as_of), "target_date": S.d(p.target_date), "forecast": p.value, "lower": p.lower, "upper": p.upper,
                       "actual": actual, "model_id": p.model_id})
    out["forecast_history"] = series
    out["milk"] = [{"date": S.d(d), "milk_kg": kg} for d, kg in milk[-24:]]
    out["findings"] = [{"id": x.id, "code": x.code, "title": x.title, "description": x.description, "status": x.status, "severity": x.severity,
                        "detected_at": x.detected_at.isoformat() if x.detected_at else None, "details": x.details}
                       for x in db.scalars(select(Anomaly).where(Anomaly.animal_id == animal_id, Anomaly.category == "ml")
                                           .order_by(Anomaly.detected_at.desc()).limit(20))]
    return out


class FeedbackIn(BaseModel):
    verdict: Literal["confirmed", "false_positive", "data_error", "unsure"]
    comment: str | None = Field(None, max_length=2000)


@router.post("/predictions/{prediction_id}/feedback", status_code=201, summary="Оценка специалиста по результату модели")
def feedback(prediction_id: int, body: FeedbackIn, request: Request, db: Session = Depends(get_db),
             current: CurrentUser = Depends(require(P.ML_READ, P.QUALITY_RESOLVE))):
    p = db.get(MLPrediction, prediction_id)
    if not p:
        raise HTTPException(404, "Прогноз не найден")
    fb = service.add_feedback(db, p, body.verdict, body.comment, current.id, current.name)
    audit(db, current, "ml.feedback", "ml_prediction", p.id, body.model_dump(), client_ip(request))
    db.commit()
    return {"id": fb.id, "verdict": fb.verdict, "verdict_label": service.VERDICTS[fb.verdict]}


@router.get("/feedback", summary="Журнал обратной связи по моделям")
def feedback_list(model_id: int | None = None, limit: int = Query(50, le=500), db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require(P.ML_READ))):
    stmt = select(MLFeedback).order_by(MLFeedback.id.desc()).limit(limit)
    if model_id:
        stmt = stmt.where(MLFeedback.model_id == model_id)
    return [{"id": f.id, "prediction_id": f.prediction_id, "model_id": f.model_id, "verdict": f.verdict, "verdict_label": service.VERDICTS.get(f.verdict),
             "comment": f.comment, "user": f.user_name, "created_at": f.created_at.isoformat() if f.created_at else None} for f in db.scalars(stmt)]


@jobs_router.get("/{job_id}", summary="Статус фоновой задачи")
def job_status(job_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.DASHBOARD))):
    j = db.get(BackgroundJob, job_id)
    if not j:
        raise HTTPException(404, "Задача не найдена")
    return jobs.job_dict(j)


def schedule_animal_inference(db: Session, animal_id: int, actor=None) -> None:
    """After a new control milking: re-score only this animal (cheap), if any model is deployed."""
    if db.scalar(select(func.count(MLModel.id)).where(MLModel.status == "deployed")):
        jobs.enqueue(db, "ml.infer", {"animal_ids": [animal_id]}, actor, dedupe_key=f"ml.infer:{animal_id}")

