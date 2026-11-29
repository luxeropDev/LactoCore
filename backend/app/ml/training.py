"""Training + offline evaluation for the three LactoCore models (pure functions over DataFrames).

All three use a chronological split with embargo (features.time_split): a model is always
evaluated on control milkings that happened *after* everything it was trained on.

1. ``yield_forecast`` — LightGBM regression of the next control-milking yield (15–50 days ahead),
   compared with two naive baselines; LightGBM quantile models give a P10–P90 range whose
   empirical coverage on the test period is measured before the range is shown to anyone.
2. ``udder_risk`` — LightGBM classifier for "a mastitis record appears in the next 30 days"
   (labels come from the veterinary journal). Compared with an SCC-only baseline. It ranks animals
   for examination; it is not a diagnosis and its score is not presented as a disease probability.
3. ``milk_anomaly`` — unsupervised Isolation Forest over deviation features; evaluated by synthetic
   anomaly injection (clearly labelled) and by false-positive rate on held-out real rows.

A model gets ``gate.passed = True`` only when its checks pass; only such models can be deployed.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, brier_score_loss, mean_absolute_error, mean_squared_error, r2_score, roc_auc_score

from app.ml import explain
from app.ml import features as F

MIN_ROWS = {"yield_forecast": 300, "udder_risk": 1000, "milk_anomaly": 300}
MIN_POSITIVES_TRAIN, MIN_POSITIVES_TEST = 30, 15


class InsufficientData(Exception):
    def __init__(self, message: str, diagnostics: dict):
        super().__init__(message)
        self.diagnostics = diagnostics


@dataclass
class TrainResult:
    name: str
    task: str
    algorithm: str
    payload: dict
    metrics: dict
    threshold: dict | None
    gate: dict
    global_explanation: dict
    feature_schema: list
    params: dict
    dataset: dict
    limitations: list = field(default_factory=list)


def _lgb_params(seed: int, objective: str, **kw) -> dict:
    p = dict(objective=objective, n_estimators=800, learning_rate=0.04, num_leaves=31, min_child_samples=40, subsample=0.8,
             subsample_freq=1, colsample_bytree=0.9, reg_lambda=1.0, random_state=seed, deterministic=True, force_row_wise=True,
             n_jobs=2, verbose=-1)
    p.update(kw)
    return p


def _schema(features: list[str], X: pd.DataFrame) -> list[dict]:
    return [{"name": f, "label": F.FEATURE_LABELS.get(f, f), "dtype": "float", "missing_share": round(float(X[f].isna().mean()), 4),
             "median": None if X[f].dropna().empty else round(float(X[f].median()), 4)} for f in features]


def _fingerprint(ids: pd.Series) -> str:
    import hashlib

    return hashlib.sha256(np.sort(ids.to_numpy(dtype="int64")).tobytes()).hexdigest()[:16]


def _reg_metrics(y: np.ndarray, p: np.ndarray) -> dict:
    if len(y) == 0:
        return {"n": 0}
    return {"n": int(len(y)), "mae": round(float(mean_absolute_error(y, p)), 3), "rmse": round(float(np.sqrt(mean_squared_error(y, p))), 3),
            "r2": round(float(r2_score(y, p)), 4) if len(y) > 1 else None, "bias": round(float(np.mean(p - y)), 3)}


def pinball(y: np.ndarray, q: np.ndarray, alpha: float) -> float:
    d = y - q
    return float(np.mean(np.maximum(alpha * d, (alpha - 1) * d)))


def display_interval(point: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The interval shown to users (also used for evaluation): always contains the point forecast."""
    return np.minimum(lo, point), np.maximum(hi, point)


def _dim_stage(dim: pd.Series) -> pd.Series:
    return pd.cut(dim, bins=[-1, 60, 150, 305, 10_000], labels=["0–60", "61–150", "151–305", ">305"]).astype(str)


def _parity(p: pd.Series) -> pd.Series:
    return np.where(p.fillna(1) <= 1, "1", np.where(p == 2, "2", "3+"))


def _segments(df: pd.DataFrame, y: np.ndarray, pred: np.ndarray, base: np.ndarray) -> dict:
    out: dict[str, list] = {}
    keys = {"dim_stage": _dim_stage(df["dim"]), "parity": pd.Series(_parity(df["lactation_number"]), index=df.index),
            "month": df["event_date"].dt.strftime("%Y-%m")}
    if "breed_id" in df:
        keys["breed_id"] = df["breed_id"].fillna(-1).astype(int).astype(str)
    for k, s in keys.items():
        rows = []
        for val in sorted(s.unique()):
            mask = (s == val).to_numpy()
            if mask.sum() < (100 if k == "breed_id" else 30):
                continue
            rows.append({"segment": val, "n": int(mask.sum()), "mae": round(float(mean_absolute_error(y[mask], pred[mask])), 3),
                         "baseline_mae": round(float(mean_absolute_error(y[mask], base[mask])), 3)})
        out[k] = rows
    return out


def _dataset_meta(df: pd.DataFrame, part: pd.Series, bounds: dict, label_col: str | None = None) -> dict:
    meta = {"rows": int(len(df)), "animals": int(df["animal_id"].nunique()), "period": bounds,
            "splits": {k: int(v) for k, v in part.value_counts().items()}, "fingerprint": _fingerprint(df["id"])}
    if label_col:
        lab = df[label_col]
        meta["labels"] = {"positive": int((lab == 1).sum()), "negative": int((lab == 0).sum()), "unlabelled": int(lab.isna().sum())}
    return meta


# ---------------------------------------------------------------------------------------------- 1. forecast

def train_forecast(base: pd.DataFrame, seed: int = 42) -> TrainResult:
    t0 = time.time()
    d = base[base["y_forecast"].notna()].copy()
    if len(d) < MIN_ROWS["yield_forecast"]:
        raise InsufficientData(f"Недостаточно пар последовательных контрольных доек: {len(d)} (нужно ≥ {MIN_ROWS['yield_forecast']})",
                               {"pairs": int(len(d))})
    part, bounds = F.time_split(d["event_date"], d["target_date_forecast"])
    curve = F.Curve.fit(d[part == "train"])
    d = F.add_curve_features(d, curve)
    feats = F.FORECAST_FEATURES
    tr, va, te = (d[part == k] for k in ("train", "valid", "test"))
    if min(len(tr), len(va), len(te)) < 50:
        raise InsufficientData("Слишком короткая история для временного разделения train/valid/test", {"splits": part.value_counts().to_dict()})

    params = _lgb_params(seed, "regression")
    model = lgb.LGBMRegressor(**params)
    model.fit(tr[feats], tr["y_forecast"], eval_X=(va[feats],), eval_y=(va["y_forecast"],), callbacks=[lgb.early_stopping(60, verbose=False)])
    best = int(model.best_iteration_ or params["n_estimators"])
    q = {}
    for alpha in (0.1, 0.9):
        qm = lgb.LGBMRegressor(**{**params, "objective": "quantile", "alpha": alpha, "n_estimators": best})
        qm.fit(tr[feats], tr["y_forecast"])
        q[alpha] = qm

    y = te["y_forecast"].to_numpy()
    pred = model.predict(te[feats])
    naive = te["milk_kg"].to_numpy()
    curve_naive = (te["milk_kg"] * te["stage_expected_next"] / te["stage_expected"].where(te["stage_expected"] > 0)).fillna(te["milk_kg"]).to_numpy()
    lo_raw, hi_raw = q[0.1].predict(te[feats]), q[0.9].predict(te[feats])
    # Separately fitted quantile models can cross each other or the point forecast. Inference shows
    # [min(P10, point), max(P90, point)] — coverage is measured on exactly that displayed interval.
    crossing = float(np.mean((lo_raw > pred) | (pred > hi_raw) | (lo_raw > hi_raw)))
    lo, hi = display_interval(pred, lo_raw, hi_raw)
    coverage = float(np.mean((y >= lo) & (y <= hi)))
    coverage_raw = float(np.mean((y >= lo_raw) & (y <= hi_raw)))
    # baseline interval: last control ± empirical residual quantiles of the naive forecast on the training period
    r_tr = (tr["y_forecast"] - tr["milk_kg"]).to_numpy()
    b_lo, b_hi = naive + np.quantile(r_tr, 0.1), naive + np.quantile(r_tr, 0.9)
    pin = {"model": round((pinball(y, lo, 0.1) + pinball(y, hi, 0.9)) / 2, 4),
           "baseline_naive_residual_quantiles": round((pinball(y, b_lo, 0.1) + pinball(y, b_hi, 0.9)) / 2, 4)}
    m_model, m_naive, m_curve = _reg_metrics(y, pred), _reg_metrics(y, naive), _reg_metrics(y, curve_naive)
    best_base = min(m_naive["mae"], m_curve["mae"])
    improvement = (best_base - m_model["mae"]) / best_base if best_base else 0.0
    interval_ok = 0.72 <= coverage <= 0.88 and pin["model"] <= pin["baseline_naive_residual_quantiles"]
    gap = te["next_gap"]
    horizon = []
    for lab_, a, b in (("15–25 дн.", 15, 25), ("26–35 дн.", 26, 35), ("36–50 дн.", 36, 50)):
        mk = gap.between(a, b).to_numpy()
        if mk.sum() >= 30:
            horizon.append({"segment": lab_, "n": int(mk.sum()), "mae": round(float(mean_absolute_error(y[mk], pred[mk])), 3),
                            "baseline_mae": round(float(mean_absolute_error(y[mk], naive[mk])), 3),
                            "coverage": round(float(np.mean((y[mk] >= lo[mk]) & (y[mk] <= hi[mk]))), 4)})
    checks = [
        {"check": "Тестовая выборка ≥ 200 пар", "passed": len(te) >= 200, "value": int(len(te))},
        {"check": "MAE модели ниже лучшего наивного прогноза минимум на 3%", "passed": improvement >= 0.03, "value": round(improvement, 4)},
        {"check": "R² на тесте > 0", "passed": (m_model.get("r2") or 0) > 0, "value": m_model.get("r2")},
    ]
    contrib, base_val = explain.tree_shap(model, te[feats].head(3000))
    metrics = {
        "test": m_model, "baseline_naive_last": m_naive, "baseline_curve_adjusted": m_curve, "improvement_vs_best_baseline": round(improvement, 4),
        "valid": _reg_metrics(va["y_forecast"].to_numpy(), model.predict(va[feats])),
        "interval": {"nominal": 0.8, "coverage_test": round(coverage, 4), "coverage_test_raw_quantiles": round(coverage_raw, 4),
                     "quantile_crossing_share": round(crossing, 4), "reliable": interval_ok, "mean_width_kg": round(float(np.mean(hi - lo)), 2),
                     "baseline_coverage_test": round(float(np.mean((y >= b_lo) & (y <= b_hi))), 4),
                     "baseline_mean_width_kg": round(float(np.mean(b_hi - b_lo)), 2), "pinball_loss": pin,
                     "rule": "показывается, если покрытие на тесте 72–88% и pinball loss не хуже базового интервала"},
        "point_forecast": "условное среднее (LightGBM L2), не медиана P50",
        "segments": {**_segments(te, y, pred, naive), "horizon": horizon}, "best_iteration": best, "train_seconds": round(time.time() - t0, 2),
        "evaluation_data": "held-out chronological test period",
    }
    return TrainResult(
        name="yield_forecast", task="regression", algorithm=f"LightGBM regression ({best} trees) + quantile P10/P90",
        payload={"model": model, "q10": q[0.1], "q90": q[0.9], "features": feats, "curve": curve.to_dict(), "interval_reliable": interval_ok,
                 "horizon_days": F.FORECAST_HORIZON_DAYS},
        metrics=metrics, threshold=None, gate={"passed": all(c["passed"] for c in checks), "checks": checks},
        global_explanation={"importance": explain.global_importance(feats, contrib, model.booster_.feature_importance("gain")),
                            "prediction_distribution": explain.histogram(pred), "residual_distribution": explain.histogram(pred - y),
                            "base_value": round(float(np.mean(base_val)), 3)},
        feature_schema=_schema(feats, tr), params={**params, "best_iteration": best, "split": bounds, "target": "next control-milking yield, 15–50 d"},
        dataset=_dataset_meta(d, part, bounds),
        limitations=["Прогноз — ожидаемое значение при сохранении текущих условий; не учитывает будущие болезни, смену рациона и запуск.",
                     "Диапазон P10–P90 эмпирический (покрытие измерено на тестовом периоде), а не статистически калиброванный интервал." if interval_ok else
                     "Диапазон P10–P90 не прошёл проверку покрытия на тесте и в интерфейсе не показывается.",
                     "Для первых контролей после отёла (нет предыдущего контроля) точность ниже — см. ошибки по стадиям лактации."],
    )


# ---------------------------------------------------------------------------------------------- 2. udder risk

def train_risk(base: pd.DataFrame, seed: int = 42) -> TrainResult:
    t0 = time.time()
    data_end = base["event_date"].max()
    d = base.copy()
    d["y_risk"] = F.risk_label(d, data_end)
    lab = d[d["y_risk"].notna()].copy()
    pos = int((lab["y_risk"] == 1).sum())
    diag = {"rows_labelled": int(len(lab)), "positives": pos, "negatives": int((lab["y_risk"] == 0).sum()),
            "mastitis_records_linked": int(base["days_since_mastitis"].notna().groupby(base["animal_id"]).any().sum())}
    if len(lab) < MIN_ROWS["udder_risk"] or pos < MIN_POSITIVES_TRAIN + MIN_POSITIVES_TEST:
        raise InsufficientData(f"Недостаточно размеченных случаев мастита после контрольной дойки: {pos} положительных из {len(lab)}", diag)
    part, bounds = F.time_split(lab["event_date"], lab["event_date"] + pd.Timedelta(days=F.RISK_WINDOW_DAYS))
    curve = F.Curve.fit(lab[part == "train"])
    lab = F.add_curve_features(lab, curve)
    feats = F.RISK_FEATURES
    tr, va, te = (lab[part == k] for k in ("train", "valid", "test"))
    ptr, pte = int(tr["y_risk"].sum()), int(te["y_risk"].sum())
    if ptr < MIN_POSITIVES_TRAIN or pte < MIN_POSITIVES_TEST or va["y_risk"].nunique() < 2:
        raise InsufficientData(f"После временного разделения слишком мало положительных: train={ptr}, test={pte}", {**diag, "train_pos": ptr, "test_pos": pte})

    params = _lgb_params(seed, "binary", num_leaves=15, min_child_samples=60, learning_rate=0.03)
    model = lgb.LGBMClassifier(**params)
    model.fit(tr[feats], tr["y_risk"].astype(int), eval_X=(va[feats],), eval_y=(va["y_risk"].astype(int),), eval_metric="auc",
              callbacks=[lgb.early_stopping(80, verbose=False)])
    best = int(model.best_iteration_ or params["n_estimators"])
    y = te["y_risk"].astype(int).to_numpy()
    s = model.predict_proba(te[feats])[:, 1]
    sv = model.predict_proba(va[feats])[:, 1]
    auc = float(roc_auc_score(y, s))
    ap = float(average_precision_score(y, s))
    scc_base = te["scc_log"].fillna(te["scc_log"].median()).to_numpy()
    auc_base = float(roc_auc_score(y, scc_base))
    # stage-only baseline: if lactation stage alone explains the labels, the model is not an early-warning signal
    stage_feats = ["dim", "lactation_number"]
    stage = lgb.LGBMClassifier(**{**params, "n_estimators": best})
    stage.fit(tr[stage_feats], tr["y_risk"].astype(int))
    auc_stage = float(roc_auc_score(y, stage.predict_proba(te[stage_feats])[:, 1]))
    # history-only baseline: stage + veterinary history, no milk-recording signals. If the model cannot beat it,
    # it is a recurrence counter, not an early warning from control-milking data.
    hist_feats = stage_feats + ["mastitis_365", "days_since_mastitis", "vet_any_30", "days_since_vet"]
    hist = lgb.LGBMClassifier(**{**params, "n_estimators": best})
    hist.fit(tr[hist_feats], tr["y_risk"].astype(int))
    auc_hist = float(roc_auc_score(y, hist.predict_proba(te[hist_feats])[:, 1]))
    thr = float(np.quantile(sv, 0.95))  # flag the top 5% of the validation distribution
    flagged = s >= thr
    prec = float(y[flagged].mean()) if flagged.any() else 0.0
    prevalence = float(y.mean())
    bins = pd.qcut(pd.Series(s), q=10, duplicates="drop")
    calib = [{"score_from": round(float(iv.left), 4), "score_to": round(float(iv.right), 4), "n": int(m.sum()),
              "observed_rate": round(float(y[m.to_numpy()].mean()), 4), "mean_score": round(float(s[m.to_numpy()].mean()), 4)}
             for iv, m in ((iv, bins == iv) for iv in bins.cat.categories)]
    checks = [
        {"check": f"Положительных случаев в тесте ≥ {MIN_POSITIVES_TEST}", "passed": pte >= MIN_POSITIVES_TEST, "value": pte},
        {"check": "ROC-AUC на тесте ≥ 0.65", "passed": auc >= 0.65, "value": round(auc, 4)},
        {"check": "ROC-AUC выше базового правила «только СОМК» минимум на 0.02", "passed": auc - auc_base >= 0.02, "value": round(auc - auc_base, 4)},
        {"check": "ROC-AUC выше модели «только стадия и номер лактации» минимум на 0.02", "passed": auc - auc_stage >= 0.02,
         "value": round(auc - auc_stage, 4)},
        {"check": "ROC-AUC выше модели «стадия + история ветзаписей» (без показателей молока) минимум на 0.02",
         "passed": auc - auc_hist >= 0.02, "value": round(auc - auc_hist, 4)},
    ]
    contrib, base_val = explain.tree_shap(model, te[feats].head(3000))
    metrics = {"test": {"n": int(len(y)), "positives": pte, "prevalence": round(prevalence, 4), "roc_auc": round(auc, 4), "pr_auc": round(ap, 4),
                        "brier": round(float(brier_score_loss(y, s)), 4), "precision_at_threshold": round(prec, 4),
                        "flagged_share": round(float(flagged.mean()), 4), "lift_at_threshold": round(prec / prevalence, 2) if prevalence else None},
               "baseline_scc_only": {"roc_auc": round(auc_base, 4)}, "baseline_stage_only": {"roc_auc": round(auc_stage, 4)},
               "baseline_vet_history": {"roc_auc": round(auc_hist, 4), "features": hist_feats},
               "label_source": "записи ветжурнала с категорией диагноза «мастит» (не правила по СОМК)",
               "calibration_bins": calib, "best_iteration": best,
               "train_seconds": round(time.time() - t0, 2), "evaluation_data": "held-out chronological test period"}
    return TrainResult(
        name="udder_risk", task="classification", algorithm=f"LightGBM binary classifier ({best} trees)",
        payload={"model": model, "features": feats, "curve": curve.to_dict()},
        metrics=metrics, threshold={"score": round(thr, 5), "rule": "верхние 5% распределения на валидации"},
        gate={"passed": all(c["passed"] for c in checks), "checks": checks},
        global_explanation={"importance": explain.global_importance(feats, contrib, model.booster_.feature_importance("gain")),
                            "prediction_distribution": explain.histogram(s), "base_value_logit": round(float(np.mean(base_val)), 4)},
        feature_schema=_schema(feats, tr), params={**params, "best_iteration": best, "split": bounds,
                                                   "target": f"запись «мастит» в ветжурнале в течение {F.RISK_WINDOW_DAYS} дн. после контроля"},
        dataset=_dataset_meta(lab, part, bounds, "y_risk"),
        limitations=["Индекс ранжирует животных для осмотра; это не диагноз и не вероятность заболевания.",
                     "Метки берутся из ветжурнала: незарегистрированные случаи мастита модель считает «здоровыми».",
                     "Калибровка показана по децилям; сравнивайте наблюдаемую долю, а не абсолютное значение индекса."],
    )


# ---------------------------------------------------------------------------------------------- 3. anomaly

def _anom_matrix(df: pd.DataFrame, medians: dict[str, float]) -> pd.DataFrame:
    X = df[F.ANOMALY_FEATURES].copy()
    X["stage_ratio"] = np.log(X["stage_ratio"].clip(lower=0.05))
    X["days_since_prev"] = np.log1p(X["days_since_prev"].clip(lower=0))
    return X.fillna(medians)


def inject(df: pd.DataFrame, kind: str, rng: np.random.Generator) -> pd.DataFrame:
    """Synthetic anomalies built from real rows (recomputing the affected features exactly)."""
    x = df.copy()
    if kind == "yield_drop":
        x["milk_kg"] = x["milk_kg"] * rng.uniform(0.45, 0.65, len(x))
    elif kind == "yield_spike":
        x["milk_kg"] = x["milk_kg"] * rng.uniform(1.6, 2.0, len(x))
    elif kind == "scc_spike":
        x["scc_log"] = np.log1p(np.expm1(x["scc_log"].fillna(np.log1p(150))) * rng.uniform(8, 15, len(x)))
        x["scc_delta"] = x["scc_log"] - x["scc_prev_log"]
    elif kind == "fat_protein_swap":
        x["fat_pct"], x["protein_pct"] = df["protein_pct"] * 0.8, df["fat_pct"] * 1.2
        x["fp_ratio"] = x["fat_pct"] / x["protein_pct"]
        x["fat_delta"] = x["fat_pct"] - (df["fat_pct"] - df["fat_delta"])
        x["protein_delta"] = x["protein_pct"] - (df["protein_pct"] - df["protein_delta"])
    if kind in ("yield_drop", "yield_spike"):
        x["delta_prev"] = x["milk_kg"] - x["prev_milk"]
        x["rel_delta_prev"] = x["delta_prev"] / x["prev_milk"].where(x["prev_milk"] > 0)
        x["robust_z"] = (x["milk_kg"] - x["prior_median"]) / x["robust_sigma"]
        x["stage_ratio"] = x["milk_kg"] / x["stage_expected"].where(x["stage_expected"] > 0)
    return x


def train_anomaly(base: pd.DataFrame, seed: int = 42) -> TrainResult:
    t0 = time.time()
    d = base.copy()
    if len(d) < MIN_ROWS["milk_anomaly"]:
        raise InsufficientData(f"Недостаточно контрольных доек: {len(d)}", {"rows": int(len(d))})
    part, bounds = F.time_split(d["event_date"], d["event_date"])
    curve = F.Curve.fit(d[part == "train"])
    d = F.add_curve_features(d, curve, horizon_days=0)
    tr = d[part == "train"]
    te = d[part.isin(["valid", "test"])]
    medians = {f: float(v) for f, v in _anom_matrix(tr, {}).median().fillna(0).items()}
    Xtr = _anom_matrix(tr, medians)
    params = {"n_estimators": 300, "max_samples": min(512, len(Xtr)), "contamination": "auto", "random_state": seed, "n_jobs": 2}
    iso = IsolationForest(**params).fit(Xtr)
    s_tr = -iso.score_samples(Xtr)
    thr = float(np.quantile(s_tr, 0.99))
    Xte = _anom_matrix(te, medians)
    s_te = -iso.score_samples(Xte)
    fpr = float(np.mean(s_te >= thr))

    rng = np.random.default_rng(seed)
    sample = te[te["prev_milk"].notna() & te["prior_median"].notna()]
    sample = sample.sample(min(2000, len(sample)), random_state=seed) if len(sample) else sample
    inj = {}
    for kind in ("yield_drop", "yield_spike", "scc_spike", "fat_protein_swap"):
        if not len(sample):
            break
        xs = _anom_matrix(inject(sample, kind, rng), medians)
        inj[kind] = round(float(np.mean(-iso.score_samples(xs) >= thr)), 4)
    mean_recall = float(np.mean(list(inj.values()))) if inj else 0.0

    # surrogate explainer
    # Surrogate explainer. Real rows are dense in the "normal" region, so a surrogate fitted on them alone
    # under-fits the tail — exactly where explanations are shown. The surrogate's training inputs are therefore
    # augmented with tail points built from TRAINING rows only (typical deviations + feature-wise noise); their
    # targets are the Isolation Forest's own scores, so no information beyond the detector is added. Fidelity
    # is measured on the real held-out rows.
    srng = np.random.default_rng(seed + 1)
    tr_inj = tr[tr["prev_milk"].notna() & tr["prior_median"].notna()]
    aug = [Xtr]
    if len(tr_inj):
        smp = tr_inj.sample(min(3000, len(tr_inj)), random_state=seed)
        aug += [_anom_matrix(inject(smp, k, srng), medians) for k in ("yield_drop", "yield_spike", "scc_spike", "fat_protein_swap")]
    noisy = Xtr.sample(min(4000, len(Xtr)), random_state=seed)
    aug.append(noisy + srng.normal(0, 1, noisy.shape) * Xtr.std().fillna(0).to_numpy() * 1.5)
    Xsur = pd.concat(aug, ignore_index=True)
    sur = lgb.LGBMRegressor(**_lgb_params(seed, "regression", n_estimators=400, num_leaves=31, min_child_samples=20))
    sur.fit(Xsur, -iso.score_samples(Xsur))
    sur_te = sur.predict(Xte)
    fidelity = float(r2_score(s_te, sur_te)) if len(Xte) > 1 else 0.0
    # fidelity where it matters: on the rows the detector flags (explanations are only shown for those)
    flag_if, flag_sur = s_te >= thr, sur_te >= thr
    agree = {"flagged_by_detector": int(flag_if.sum()),
             "surrogate_recall_on_flagged": round(float(flag_sur[flag_if].mean()), 4) if flag_if.any() else None,
             "surrogate_precision": round(float(flag_if[flag_sur].mean()), 4) if flag_sur.any() else None,
             "mae_on_flagged": round(float(np.mean(np.abs(s_te[flag_if] - sur_te[flag_if]))), 5) if flag_if.any() else None,
             "spearman": round(float(pd.Series(s_te).corr(pd.Series(sur_te), method="spearman")), 4) if len(Xte) > 1 else None}
    explanation_reliable = fidelity >= 0.7 and (agree["surrogate_recall_on_flagged"] or 0) >= 0.6
    contrib, base_val = explain.tree_shap(sur, Xte.head(3000))
    checks = [
        {"check": "Доля срабатываний на отложенных реальных строках ≤ 3%", "passed": fpr <= 0.03, "value": round(fpr, 4)},
        {"check": "Средняя доля найденных синтетических аномалий ≥ 50% (SYNTHETIC)", "passed": mean_recall >= 0.5, "value": round(mean_recall, 4)},
        {"check": "Точность суррогатного объяснения R² ≥ 0.7", "passed": fidelity >= 0.7, "value": round(fidelity, 4)},
    ]
    metrics = {"holdout_flag_rate": round(fpr, 4), "train_flag_rate": 0.01, "holdout_rows": int(len(te)),
               "synthetic_injection": {"label": "SYNTHETIC — искусственно внесённые отклонения в реальные строки, не реальные случаи",
                                       "recall_by_type": inj, "mean_recall": round(mean_recall, 4), "rows_per_type": int(len(sample))},
               "surrogate_fidelity_r2": round(fidelity, 4), "surrogate_agreement": agree,
               "explanation_reliable": explanation_reliable, "surrogate_training_rows": int(len(Xsur)), "train_seconds": round(time.time() - t0, 2)}
    return TrainResult(
        name="milk_anomaly", task="anomaly", algorithm="Isolation Forest (300 trees) + LightGBM surrogate for TreeSHAP",
        payload={"model": iso, "surrogate": sur, "explanation_reliable": explanation_reliable, "features": F.ANOMALY_FEATURES, "medians": medians, "curve": curve.to_dict()},
        metrics=metrics, threshold={"score": round(thr, 5), "rule": "99-й перцентиль оценки на обучающем периоде"},
        gate={"passed": all(c["passed"] for c in checks), "checks": checks},
        global_explanation={"importance": explain.global_importance(F.ANOMALY_FEATURES, contrib, sur.booster_.feature_importance("gain")),
                            "score_distribution": explain.histogram(s_te), "threshold": round(thr, 5),
                            "explanation_method": "TreeSHAP суррогатной модели (R² указан)"},
        feature_schema=_schema(F.ANOMALY_FEATURES, tr), params={**params, "split": bounds, "threshold_quantile": 0.99},
        dataset=_dataset_meta(d, part, bounds),
        limitations=["Без учителя: модель находит необычные сочетания показателей, но не знает, ошибка это данных или состояние животного.",
                     "Качество на реальных случаях оценивается только по решениям специалистов в Центре качества (обратная связь).",
                     "Синтетическая проверка показывает чувствительность к типовым отклонениям и не является метрикой на реальных данных.",
                     "Объяснение — TreeSHAP суррогатной LightGBM, аппроксимирующей оценку Isolation Forest, а не прямое объяснение детектора."],
    )


TRAINERS: dict[str, Any] = {"yield_forecast": train_forecast, "udder_risk": train_risk, "milk_anomaly": train_anomaly}
