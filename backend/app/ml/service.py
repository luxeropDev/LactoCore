"""ML orchestration on the farm database: train → evaluate → register, and local batch inference.

Inference never trains and never calls an external service. Results are persisted
(``ml_predictions``) with their TreeSHAP explanation; findings above a model's threshold become
review items in the existing Quality Center (``anomaly_records`` category ``ml``) where a
specialist confirms or rejects them — that decision is stored as model feedback.
"""
from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ml import dataset, explain, registry
from app.ml import features as F
from app.ml import training as T
from app.models import Animal, Anomaly, MLFeedback, MLModel, MLPrediction

log = logging.getLogger("lactocore.ml")
Report = Callable[[int, str], None]
RECENT_DAYS_LATEST = 60      # forecast/risk: only animals with a control milking in the last 60 days of data
ANOMALY_WINDOW_DAYS = 90     # anomaly model scores the last 90 days of control milkings


def _noop(_p: int, _s: str) -> None:
    pass


# ---------------------------------------------------------------------------------------------- training

def train_and_register(db: Session, name: str, actor_name: str = "system", report: Report = _noop, seed: int | None = None) -> MLModel:
    if name not in T.TRAINERS:
        raise ValueError(f"unknown model {name}")
    seed = get_settings().ml_seed if seed is None else seed
    m = MLModel(name=name, version=registry.next_version(db, name), task={"yield_forecast": "regression", "udder_risk": "classification",
                                                                           "milk_anomaly": "anomaly"}[name],
                algorithm="—", status="training", trained_by=actor_name, dependencies=registry.dependencies(), params={"seed": seed})
    db.add(m)
    db.commit()
    try:
        report(10, f"{registry.MODEL_NAMES[name]}: загрузка данных")
        milk, animals, vet = dataset.load(db)
        m.data_origin = dataset.data_origin(db, milk)
        report(25, f"{registry.MODEL_NAMES[name]}: признаки")
        base = F.build_base(milk, animals, vet)
        report(45, f"{registry.MODEL_NAMES[name]}: обучение и оценка")
        r = T.TRAINERS[name](base, seed=seed)
        m.algorithm, m.metrics, m.threshold, m.gate = r.algorithm, r.metrics, r.threshold, r.gate
        m.global_explanation, m.feature_schema, m.params, m.dataset = r.global_explanation, r.feature_schema, {**r.params, "seed": seed}, r.dataset
        lim = list(r.limitations)
        if m.data_origin in ("synthetic_demo", "mixed"):
            lim.insert(0, "Модель обучена на ДЕМОНСТРАЦИОННЫХ (синтетических) данных: метрики не характеризуют работу на реальной ферме.")
            m.gate = {**r.gate, "note": "Обучено на синтетических демо-данных"}
        m.limitations = lim
        report(85, f"{registry.MODEL_NAMES[name]}: сохранение артефакта")
        registry.save_artifact(m, r.payload)
        m.status = "ready" if r.gate["passed"] else "evaluated"
        m.trained_at = datetime.now(UTC)
    except T.InsufficientData as e:
        m.status, m.error = "failed", str(e)
        m.dataset = {"diagnostics": e.diagnostics}
        m.limitations = ["Модель не обучена: в базе недостаточно данных. Результаты не выдаются."]
    except Exception as e:
        log.error("training %s failed: %s", name, traceback.format_exc())
        db.rollback()
        m = db.get(MLModel, m.id)
        m.status, m.error = "failed", f"{type(e).__name__}: {e}"
    db.commit()
    return m


# ---------------------------------------------------------------------------------------------- inference

def _ref(model: MLModel) -> dict[str, float]:
    return {f["name"]: f.get("median") for f in (model.feature_schema or []) if f.get("median") is not None}


def _upsert(db: Session, rows: list[dict]) -> dict[int, int]:
    """Insert or refresh predictions; returns measurement_id → prediction id."""
    ids: dict[int, int] = {}
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        stmt = pg_insert(MLPrediction).values(chunk)
        stmt = stmt.on_conflict_do_update(constraint="uq_ml_prediction_model_measurement", set_={
            k: getattr(stmt.excluded, k) for k in ("as_of", "target_date", "value", "lower", "upper", "flagged", "features", "explanation")
        } | {"created_at": datetime.now(UTC)}).returning(MLPrediction.id, MLPrediction.measurement_id)
        ids.update({mid: pid for pid, mid in db.execute(stmt).all()})
    return ids


def _feature_values(row: pd.Series, feats: list[str]) -> dict:
    return {f: (None if pd.isna(row.get(f)) else round(float(row.get(f)), 4)) for f in feats}


def _describe(exp: dict, k: int = 3) -> str:
    parts = []
    for c in [c for c in exp["contributions"] if c["direction"] == "up"][:k]:
        ref = f" (обычно ≈ {c['reference']})" if c.get("reference") is not None else ""
        parts.append(f"{c['label'].lower()}: {c['value']}{ref}")
    return "; ".join(parts)


def _ml_anomaly(db: Session, fp: str, code: str, title: str, description: str, action: str, animal_id: int, mid: int, model: MLModel,
                details: dict, severity: str = "medium") -> Anomaly:
    now = datetime.now(UTC)
    a = db.scalar(select(Anomaly).where(Anomaly.fingerprint == fp))
    if a is None:
        a = Anomaly(fingerprint=fp, code=code, category="ml", severity=severity, title=title, description=description, suggested_action=action,
                    animal_id=animal_id, entity_type="milk", entity_id=mid, details=details, status="open", detected_at=now, last_seen_at=now)
        db.add(a)
    else:
        a.description, a.details, a.last_seen_at, a.severity = description, details, now, severity
        if a.status == "obsolete":
            a.status = "open"
    db.flush()
    return a


def run_inference(db: Session, animal_ids: list[int] | None = None, report: Report = _noop) -> dict[str, Any]:
    out: dict[str, Any] = {}
    models = {n: registry.deployed(db, n) for n in registry.MODEL_NAMES}
    if not any(models.values()):
        return {"status": "no_deployed_models"}
    report(5, "Загрузка данных для инференса")
    milk, animals, vet = dataset.load(db, animal_ids)
    if milk.empty:
        return {"status": "no_data"}
    base = F.build_base(milk, animals, vet)
    data_end = base["event_date"].max()
    active = set(db.scalars(select(Animal.id).where(Animal.status == "active")))
    base = base[base["animal_id"].isin(active)]
    latest = base[base["event_date"] >= data_end - pd.Timedelta(days=RECENT_DAYS_LATEST)].groupby("animal_id").tail(1)
    latest = latest[latest["dim"].fillna(0) <= 400]
    window = base[base["event_date"] >= data_end - pd.Timedelta(days=ANOMALY_WINDOW_DAYS)]
    step = 10
    for name, m in models.items():
        step += 25
        if m is None:
            out[name] = {"status": "not_deployed"}
            continue
        report(step, f"{registry.MODEL_NAMES[name]}: расчёт")
        try:
            p = registry.load_artifact(m)
        except registry.RegistryError as e:
            # missing / tampered artifact: this model produces nothing (no stale or fake results), the others still run
            log.error("model %s v%s artifact unusable: %s", m.name, m.version, e)
            out[name] = {"status": "artifact_error", "error": str(e)}
            continue
        curve = F.Curve.from_dict(p["curve"])
        if name == "yield_forecast":
            out[name] = _infer_forecast(db, m, p, F.add_curve_features(latest, curve, horizon_days=p["horizon_days"]))
        elif name == "udder_risk":
            out[name] = _infer_risk(db, m, p, F.add_curve_features(latest, curve, horizon_days=0), full=animal_ids is None)
        else:
            out[name] = _infer_anomaly(db, m, p, F.add_curve_features(window, curve, horizon_days=0), full=animal_ids is None)
    db.flush()
    out["data_as_of"] = data_end.date().isoformat()
    return out


def _infer_forecast(db: Session, m: MLModel, p: dict, X: pd.DataFrame) -> dict:
    if X.empty:
        return {"scored": 0}
    feats = p["features"]
    pred = p["model"].predict(X[feats])
    dlo, dhi = T.display_interval(pred, p["q10"].predict(X[feats]), p["q90"].predict(X[feats]))
    contrib, basev = explain.tree_shap(p["model"], X[feats])
    ref = _ref(m)
    rows = []
    for i, (_, r) in enumerate(X.iterrows()):
        exp = explain.local(feats, r, contrib[i], basev[i], reference=ref, output="кг (вклад в прогноз)")
        rows.append({"model_id": m.id, "model_name": m.name, "animal_id": int(r["animal_id"]), "measurement_id": int(r["id"]),
                     "as_of": r["event_date"].date(), "target_date": (r["event_date"] + timedelta(days=int(p["horizon_days"]))).date(),
                     "value": round(float(pred[i]), 2), "lower": round(float(dlo[i]), 2) if p["interval_reliable"] else None,
                     "upper": round(float(dhi[i]), 2) if p["interval_reliable"] else None, "flagged": False,
                     "features": _feature_values(r, feats), "explanation": exp})
    _upsert(db, rows)
    return {"scored": len(rows)}


def _infer_risk(db: Session, m: MLModel, p: dict, X: pd.DataFrame, full: bool) -> dict:
    if X.empty:
        return {"scored": 0, "flagged": 0}
    feats = p["features"]
    s = p["model"].predict_proba(X[feats])[:, 1]
    contrib, basev = explain.tree_shap(p["model"], X[feats])
    thr = float((m.threshold or {}).get("score", 1.0))
    ref = _ref(m)
    rows, flagged_rows = [], []
    for i, (_, r) in enumerate(X.iterrows()):
        exp = explain.local(feats, r, contrib[i], basev[i], reference=ref, output="логит (вклад в индекс)")
        flag = bool(s[i] >= thr)
        rows.append({"model_id": m.id, "model_name": m.name, "animal_id": int(r["animal_id"]), "measurement_id": int(r["id"]),
                     "as_of": r["event_date"].date(), "target_date": (r["event_date"] + timedelta(days=F.RISK_WINDOW_DAYS)).date(),
                     "value": round(float(s[i]), 5), "lower": None, "upper": None, "flagged": flag, "features": _feature_values(r, feats),
                     "explanation": exp})
        if flag:
            flagged_rows.append((r, exp, float(s[i])))
    ids = _upsert(db, rows)
    keep = set()
    for r, exp, score in flagged_rows:
        mid = int(r["id"])
        fp = f"ML:udder_risk:{mid}"
        keep.add(fp)
        a = _ml_anomaly(db, fp, "ML_UDDER_RISK", "Ранний сигнал: рекомендуется осмотр (модель риска)",
                        f"Модель {m.name} v{m.version} отнесла контроль {r['event_date']:%d.%m.%Y} к верхним 5% по индексу риска "
                        f"(индекс {score:.3f}, порог {m.threshold['score']}). Основные факторы: {_describe(exp)}. Это не диагноз.",
                        "Ветврачу осмотреть животное (вымя, СОМК). Отметить результат: подтверждено / не подтверждено.",
                        int(r["animal_id"]), mid, m,
                        {"model_id": m.id, "model": m.name, "version": m.version, "score": score, "threshold": m.threshold,
                         "prediction_id": ids.get(mid), "explanation": exp, "measurement_id": mid, "data_origin": m.data_origin})
        db.execute(update(MLPrediction).where(MLPrediction.id == ids.get(mid)).values(anomaly_id=a.id))
    _obsolete(db, "ML_UDDER_RISK", keep, set(X["animal_id"].astype(int)))
    return {"scored": len(rows), "flagged": len(flagged_rows)}


def _infer_anomaly(db: Session, m: MLModel, p: dict, X: pd.DataFrame, full: bool) -> dict:
    if X.empty:
        return {"scored": 0, "flagged": 0}
    feats = p["features"]
    M = T._anom_matrix(X, p["medians"])
    score = -p["model"].score_samples(M)
    contrib, basev = explain.tree_shap(p["surrogate"], M)
    thr = float((m.threshold or {}).get("score", 1e9))
    ref = {**_ref(m), "robust_z": 0.0, "rel_delta_prev": 0.0, "stage_ratio": 1.0, "scc_delta": 0.0, "fat_delta": 0.0, "protein_delta": 0.0}
    rows, flagged_rows = [], []
    fid = (m.metrics or {}).get("surrogate_fidelity_r2")
    reliable = bool(p.get("explanation_reliable", True))  # artifacts trained before this flag existed passed the R² gate
    for i, (_, r) in enumerate(X.iterrows()):
        exp = explain.local(feats, r, contrib[i], basev[i], reference=ref, method="TreeSHAP (суррогатная модель)",
                            output=f"оценка аномальности; точность суррогата R²={fid}")
        if not reliable:
            exp["warning"] = "Суррогат плохо воспроизводит детектор на отмеченных строках — объяснение приблизительное."
        flag = bool(score[i] >= thr)
        rows.append({"model_id": m.id, "model_name": m.name, "animal_id": int(r["animal_id"]), "measurement_id": int(r["id"]),
                     "as_of": r["event_date"].date(), "target_date": None, "value": round(float(score[i]), 5), "lower": None, "upper": None,
                     "flagged": flag, "features": _feature_values(r, feats) | {"milk_kg": float(r["milk_kg"]),
                                                                            "prior_median": None if pd.isna(r["prior_median"]) else float(r["prior_median"])},
                     "explanation": exp})
        if flag:
            flagged_rows.append((r, exp, float(score[i])))
    ids = _upsert(db, rows)
    keep = set()
    for r, exp, sc in flagged_rows:
        mid = int(r["id"])
        fp = f"ML:milk_anomaly:{mid}"
        keep.add(fp)
        base_txt = f"удой {r['milk_kg']} кг" + (f" при индивидуальной медиане {r['prior_median']:.1f} кг" if not pd.isna(r["prior_median"]) else "")
        a = _ml_anomaly(db, fp, "ML_MILK_ANOMALY", "ML: необычная контрольная дойка",
                        f"Модель обнаружила отклонение {r['event_date']:%d.%m.%Y}: {base_txt}. Оценка {sc:.3f} при пороге {thr:.3f}. "
                        f"Сильнее всего на оценку повлияли: {_describe(exp)}.",
                        "Проверить запись (ошибка ввода?) и состояние животного. Решение фиксирует специалист.",
                        int(r["animal_id"]), mid, m,
                        {"model_id": m.id, "model": m.name, "version": m.version, "score": sc, "threshold": m.threshold,
                         "prediction_id": ids.get(mid), "explanation": exp, "measurement_id": mid, "data_origin": m.data_origin},
                        severity="high" if sc >= thr * 1.15 else "medium")
        db.execute(update(MLPrediction).where(MLPrediction.id == ids.get(mid)).values(anomaly_id=a.id))
    _obsolete(db, "ML_MILK_ANOMALY", keep, set(X["animal_id"].astype(int)), measurement_ids=set(X["id"].astype(int)))
    return {"scored": len(rows), "flagged": len(flagged_rows), "threshold": thr}


def _obsolete(db: Session, code: str, keep: set[str], animal_ids: set[int], measurement_ids: set[int] | None = None) -> None:
    q = select(Anomaly).where(Anomaly.code == code, Anomaly.status.in_(["open", "reviewed"]), Anomaly.animal_id.in_(animal_ids))
    for a in db.scalars(q):
        if a.fingerprint in keep:
            continue
        if measurement_ids is not None and a.entity_id not in measurement_ids:
            continue  # outside the scored window — leave untouched
        a.status = "obsolete"
        a.resolution_note = (a.resolution_note or "") + " [не подтверждается текущей версией модели]"


# ---------------------------------------------------------------------------------------------- feedback

VERDICTS = {"confirmed": "Подтверждено специалистом", "false_positive": "Ложное срабатывание", "data_error": "Ошибка данных",
            "unsure": "Не удалось определить"}


def add_feedback(db: Session, prediction: MLPrediction, verdict: str, comment: str | None, user_id: int | None, user_name: str) -> MLFeedback:
    fb = MLFeedback(prediction_id=prediction.id, model_id=prediction.model_id, verdict=verdict, comment=comment, user_id=user_id, user_name=user_name)
    db.add(fb)
    db.flush()
    return fb


def feedback_from_anomaly(db: Session, a: Anomaly, status: str, note: str | None, user_id: int | None, user_name: str) -> None:
    """A Quality Center decision on an ML finding is model feedback."""
    if a.category != "ml" or status not in ("resolved", "dismissed"):
        return
    pid = (a.details or {}).get("prediction_id")
    pred = db.get(MLPrediction, pid) if pid else None
    if pred is None:
        return
    add_feedback(db, pred, "confirmed" if status == "resolved" else "false_positive", note, user_id, user_name)


def feedback_stats(db: Session, model_ids: list[int]) -> dict[int, dict]:
    from sqlalchemy import func

    out: dict[int, dict] = {i: {} for i in model_ids}
    for mid, verdict, n in db.execute(select(MLFeedback.model_id, MLFeedback.verdict, func.count()).where(MLFeedback.model_id.in_(model_ids))
                                      .group_by(MLFeedback.model_id, MLFeedback.verdict)):
        out[mid][verdict] = n
    for mid, d in out.items():
        judged = d.get("confirmed", 0) + d.get("false_positive", 0) + d.get("data_error", 0)
        d["total"] = sum(v for k, v in d.items() if k != "total")
        # "data_error" is a correct catch of a data problem for the anomaly model
        d["precision_reviewed"] = round((d.get("confirmed", 0) + d.get("data_error", 0)) / judged, 3) if judged else None
    return out


def flagged_ids(values: np.ndarray, thr: float) -> np.ndarray:  # small helper used in tests
    return np.flatnonzero(values >= thr)
