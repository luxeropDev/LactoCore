"""Explainability.

* Gradient-boosted models: exact TreeSHAP values computed by LightGBM itself
  (``predict(..., pred_contrib=True)``) — no extra dependency, CPU-cheap, computed once at
  inference time and persisted with the prediction.
* Isolation Forest: TreeSHAP is not available for it without the heavy ``shap`` package, so a
  LightGBM *surrogate* is fitted to reproduce the anomaly score and explained with TreeSHAP.
  Its fidelity (R² between surrogate and real score on held-out data) is stored and shown;
  the explanation is only as trustworthy as that number.

SHAP values describe how features moved the *model output*; they are not causal statements.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.ml.features import FEATURE_LABELS


def tree_shap(booster_model, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Returns (contributions [n, f], base_value [n]) in the model's raw output space."""
    contrib = booster_model.predict(X, pred_contrib=True)
    contrib = np.asarray(contrib)
    return contrib[:, :-1], contrib[:, -1]


def local(features: list[str], row: pd.Series, contrib: np.ndarray, base: float, top: int = 8,
          reference: dict[str, float] | None = None, method: str = "TreeSHAP", output: str = "") -> dict:
    order = np.argsort(-np.abs(contrib))
    items = []
    for i in order[:top]:
        f = features[i]
        v = row.get(f)
        items.append({"feature": f, "label": FEATURE_LABELS.get(f, f), "value": None if pd.isna(v) else round(float(v), 4),
                      "reference": None if not reference or reference.get(f) is None else round(float(reference[f]), 4),
                      "contribution": round(float(contrib[i]), 5), "direction": "up" if contrib[i] > 0 else "down"})
    return {"method": method, "output": output, "base_value": round(float(base), 5),
            "sum_contributions": round(float(np.sum(contrib)), 5), "contributions": items}


def global_importance(features: list[str], contrib: np.ndarray, gain: np.ndarray | None = None) -> list[dict]:
    mean_abs = np.mean(np.abs(contrib), axis=0) if len(contrib) else np.zeros(len(features))
    mean_signed = np.mean(contrib, axis=0) if len(contrib) else np.zeros(len(features))
    total_gain = float(np.sum(gain)) if gain is not None and np.sum(gain) else None
    out = [{"feature": f, "label": FEATURE_LABELS.get(f, f), "mean_abs_shap": round(float(mean_abs[i]), 5),
            "mean_shap": round(float(mean_signed[i]), 5),
            "gain_share": round(float(gain[i]) / total_gain, 4) if total_gain else None} for i, f in enumerate(features)]
    return sorted(out, key=lambda x: -x["mean_abs_shap"])


def histogram(values: np.ndarray, bins: int = 20) -> dict:
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    if not len(v):
        return {"edges": [], "counts": []}
    counts, edges = np.histogram(v, bins=bins)
    return {"edges": [round(float(e), 4) for e in edges], "counts": [int(c) for c in counts]}
