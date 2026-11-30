"""Bridge between the assistant and the existing LactoCore ML platform (``app.ml``).

The assistant does not train, load or run models. It reads:
  * the model registry (``ml_models``): which version is deployed, its quality gate, training data
    origin, limitations;
  * persisted predictions of the *deployed* version (``ml_predictions``) written by the platform's
    inference jobs, including TreeSHAP contributions stored at inference time.

If a model is not trained, failed its quality gate, or its predictions are older than the data,
the adapter reports exactly that — it never substitutes a heuristic and calls it ML.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.ml.registry import MODEL_NAMES
from app.models import Animal, Anomaly, MLModel, MLPrediction

STALE_DAYS = 45  # predictions older than the last data date by more than this are reported as outdated

MODEL_PURPOSE = {
    "yield_forecast": "прогноз суточного удоя коровы на СЛЕДУЮЩУЮ контрольную дойку (не на календарную неделю и не для фермы в целом)",
    "udder_risk": "ранжирование коров для осмотра вымени (индекс риска, не диагноз и не вероятность мастита)",
    "milk_anomaly": "поиск необычных контрольных доек для проверки специалистом (оценка аномальности, не вероятность)",
}


@dataclass
class ModelState:
    name: str
    title: str
    state: str                      # deployed | failed_gate | not_deployed | not_trained | training | failed
    deployed: MLModel | None = None
    latest: MLModel | None = None
    predictions_as_of: date | None = None
    predictions: int = 0
    stale: bool = False
    failed_checks: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.state == "deployed" and self.predictions > 0

    def meta(self) -> dict[str, Any]:
        m = self.deployed or self.latest
        return {
            "name": self.name, "title": self.title, "state": self.state, "purpose": MODEL_PURPOSE.get(self.name),
            "version": m.version if m else None, "status": m.status if m else None, "algorithm": m.algorithm if m else None,
            "data_origin": m.data_origin if m else None, "trained_at": m.trained_at.isoformat() if m and m.trained_at else None,
            "deployed_at": self.deployed.deployed_at.isoformat() if self.deployed and self.deployed.deployed_at else None,
            "gate_passed": bool((m.gate or {}).get("passed")) if m else None, "failed_checks": self.failed_checks,
            "predictions_as_of": self.predictions_as_of.isoformat() if self.predictions_as_of else None, "predictions": self.predictions,
            "stale": self.stale, "limitations": (m.limitations or [])[:3] if m else [],
            "metrics": _headline_metrics(m) if m else None,
        }

    def explain_state(self) -> str:
        t = f"«{self.title}»"
        if self.state == "not_trained":
            return f"Модель {t} ещё не обучена — результатов нет."
        if self.state == "failed_gate":
            v = self.latest.version if self.latest else "?"
            checks = "; ".join(self.failed_checks[:2]) or "см. ML-платформу"
            return (f"Модель {t} (версия {v}) обучена, но не прошла проверку качества ({checks}), поэтому не развёрнута и её "
                    "результаты не используются.")
        if self.state == "training":
            return f"Модель {t} сейчас обучается — результаты появятся после проверки качества и развёртывания."
        if self.state == "failed":
            return f"Последнее обучение модели {t} завершилось ошибкой; развёрнутой версии нет."
        if self.state == "not_deployed":
            return f"Модель {t} обучена, но не развёрнута руководителем — её результаты не используются."
        if self.state == "deployed" and not self.predictions:
            return f"Модель {t} развёрнута, но прогнозы ещё не рассчитаны (запустите расчёт на ML-платформе)."
        return ""


def _headline_metrics(m: MLModel) -> dict | None:
    met = m.metrics or {}
    test = met.get("test") or {}
    out = {k: test[k] for k in ("mae", "r2", "roc_auc", "pr_auc", "n") if k in test}
    if "improvement_vs_best_baseline" in met:
        out["improvement_vs_baseline"] = met["improvement_vs_best_baseline"]
    return out or None


def model_states(db: Session, data_as_of: date) -> dict[str, ModelState]:
    out: dict[str, ModelState] = {}
    for name, title in MODEL_NAMES.items():
        dep = db.scalar(select(MLModel).where(MLModel.name == name, MLModel.status == "deployed").order_by(MLModel.version.desc()).limit(1))
        latest = db.scalar(select(MLModel).where(MLModel.name == name).order_by(MLModel.version.desc()).limit(1))
        st = ModelState(name, title, "not_trained", dep, latest)
        if dep:
            st.state = "deployed"
            st.predictions_as_of, st.predictions = db.execute(
                select(func.max(MLPrediction.as_of), func.count(MLPrediction.id)).where(MLPrediction.model_id == dep.id)).one()
            st.stale = bool(st.predictions_as_of and st.predictions_as_of < data_as_of - timedelta(days=STALE_DAYS))
        elif latest:
            gate = latest.gate or {}
            st.failed_checks = [c.get("check", "") for c in gate.get("checks", []) if not c.get("passed")]
            if latest.status == "training":
                st.state = "training"
            elif latest.status == "failed":
                st.state = "failed"
            elif gate and not gate.get("passed"):
                st.state = "failed_gate"
            else:
                st.state = "not_deployed"
        out[name] = st
    return out


def _latest_preds_sq(model_id: int):
    rn = func.row_number().over(partition_by=MLPrediction.animal_id, order_by=(MLPrediction.as_of.desc(), MLPrediction.id.desc()))
    return select(MLPrediction, rn.label("rn")).where(MLPrediction.model_id == model_id).subquery()


def forecast_summary(db: Session, st: ModelState, animal_ids: list[int] | None = None) -> dict[str, Any]:
    """Herd-level aggregation of the latest per-animal forecasts of the deployed version (no new inference)."""
    sq = _latest_preds_sq(st.deployed.id)
    last = sq.c.features["milk_kg"].as_float()
    q = select(func.count(sq.c.id), func.round(func.avg(sq.c.value).cast(_num()), 1), func.round(func.avg(last).cast(_num()), 1),
               func.count().filter(sq.c.value < last * 0.9), func.min(sq.c.target_date), func.max(sq.c.target_date),
               func.count(sq.c.lower), func.max(sq.c.as_of)) \
        .select_from(sq).join(Animal, Animal.id == sq.c.animal_id).where(sq.c.rn == 1, Animal.status == "active")
    if animal_ids is not None:
        q = q.where(sq.c.animal_id.in_(animal_ids or [-1]))
    n, avg_fc, avg_last, n_drop, t_min, t_max, n_interval, as_of = db.execute(q).one()
    return {"animals": n or 0, "avg_forecast": float(avg_fc) if avg_fc is not None else None,
            "avg_last": float(avg_last) if avg_last is not None else None, "expected_drop_10pct": n_drop or 0,
            "target_from": t_min.isoformat() if t_min else None, "target_to": t_max.isoformat() if t_max else None,
            "with_interval": n_interval or 0, "as_of": as_of.isoformat() if as_of else None}


def _num():
    from sqlalchemy import Numeric

    return Numeric


def forecast_rows(db: Session, st: ModelState, limit: int = 20, animal_ids: list[int] | None = None, direction: str = "decline") -> list[dict]:
    sq = _latest_preds_sq(st.deployed.id)
    last = sq.c.features["milk_kg"].as_float()
    change = sq.c.value - last
    q = select(Animal.id, Animal.inventory_number, Animal.name, sq.c.as_of, last.label("last"), sq.c.value, sq.c.lower, sq.c.upper,
               sq.c.target_date).join(sq, and_(sq.c.animal_id == Animal.id, sq.c.rn == 1)).where(Animal.status == "active")
    if animal_ids is not None:
        q = q.where(Animal.id.in_(animal_ids or [-1]))
    q = q.order_by(change.asc() if direction == "decline" else change.desc()).limit(limit)
    return [{"animal_id": r[0], "inventory_number": r[1], "name": r[2], "as_of": r[3].isoformat() if r[3] else None,
             "last_milk": round(r[4], 1) if r[4] is not None else None, "forecast": round(r[5], 1) if r[5] is not None else None,
             "change": round(r[5] - r[4], 1) if r[4] is not None and r[5] is not None else None,
             "p10": round(r[6], 1) if r[6] is not None else None, "p90": round(r[7], 1) if r[7] is not None else None,
             "target_date": r[8].isoformat() if r[8] else None} for r in db.execute(q)]


def risk_rows(db: Session, st: ModelState, limit: int = 20, animal_ids: list[int] | None = None) -> tuple[list[dict], int]:
    sq = _latest_preds_sq(st.deployed.id)
    base = select(Animal.id, Animal.inventory_number, Animal.name, sq.c.as_of, sq.c.value) \
        .join(sq, and_(sq.c.animal_id == Animal.id, sq.c.rn == 1)).where(Animal.status == "active", sq.c.flagged.is_(True))
    if animal_ids is not None:
        base = base.where(Animal.id.in_(animal_ids or [-1]))
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = [{"animal_id": r[0], "inventory_number": r[1], "name": r[2], "as_of": r[3].isoformat() if r[3] else None,
             "score": round(r[4], 3) if r[4] is not None else None} for r in db.execute(base.order_by(sq.c.value.desc()).limit(limit))]
    return rows, total or 0


def anomaly_rows(db: Session, st: ModelState, limit: int = 20, animal_ids: list[int] | None = None, since: date | None = None) -> tuple[list[dict], int]:
    score = Anomaly.details["score"].as_float()
    base = select(Animal.id, Animal.inventory_number, Animal.name, func.date(Anomaly.detected_at), score, Anomaly.severity, Anomaly.status,
                  Anomaly.description, Anomaly.entity_id) \
        .join(Anomaly, Anomaly.animal_id == Animal.id) \
        .where(Anomaly.code == "ML_MILK_ANOMALY", Anomaly.status.in_(["open", "reviewed"]), Animal.status == "active",
               Anomaly.details["model_id"].as_integer() == st.deployed.id)
    if animal_ids is not None:
        base = base.where(Animal.id.in_(animal_ids or [-1]))
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = [{"animal_id": r[0], "inventory_number": r[1], "name": r[2], "detected": r[3].isoformat() if r[3] else None,
             "score": round(r[4], 3) if r[4] is not None else None, "severity": r[5],
             "status": "ждёт проверки" if r[6] == "open" else "просмотрено", "description": (r[7] or "")[:200]}
            for r in db.execute(base.order_by(score.desc()).limit(limit))]
    return rows, total or 0


def explain_animal(db: Session, states: dict[str, ModelState], animal_id: int) -> list[dict]:
    """Latest stored prediction of every deployed model for one animal, with its stored TreeSHAP contributions."""
    out = []
    for name, st in states.items():
        if not st.deployed:
            continue
        p = db.scalar(select(MLPrediction).where(MLPrediction.model_id == st.deployed.id, MLPrediction.animal_id == animal_id)
                      .order_by(MLPrediction.as_of.desc(), MLPrediction.id.desc()).limit(1))
        if not p:
            continue
        exp = p.explanation or {}
        contribs = [{"label": c.get("label") or c.get("feature"), "value": c.get("value"), "reference": c.get("reference"),
                     "contribution": round(c["contribution"], 4) if isinstance(c.get("contribution"), (int, float)) else None,
                     "direction": c.get("direction")} for c in (exp.get("contributions") or [])[:5]]
        out.append({"model": name, "title": st.title, "version": st.deployed.version, "as_of": p.as_of.isoformat(),
                    "target_date": p.target_date.isoformat() if p.target_date else None, "value": p.value, "lower": p.lower, "upper": p.upper,
                    "flagged": p.flagged, "method": exp.get("method"), "base_value": exp.get("base_value"), "contributions": contribs,
                    "warning": exp.get("warning"), "last_milk": (p.features or {}).get("milk_kg")})
    return out
