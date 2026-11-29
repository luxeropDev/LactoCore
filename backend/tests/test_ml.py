"""ML pipeline unit tests (no database): features, leakage, time split, training, gates, XAI, registry, reproducibility.

All data here is SYNTHETIC (app.ml.synthetic) and is used only to verify the algorithms.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml import explain, synthetic
from app.ml import features as F
from app.ml import training as T


@pytest.fixture(scope="module")
def synth():
    milk, animals, vet = synthetic.generate(400, seed=5)
    return milk, animals, vet, F.build_base(milk, animals, vet)


def test_feature_schema_and_missing_values(synth):
    *_, base = synth
    for f in set(F.FORECAST_FEATURES + F.RISK_FEATURES + F.ANOMALY_FEATURES) - {"stage_expected", "stage_ratio", "horizon_days"}:
        assert f in base.columns, f
        assert f in F.FEATURE_LABELS
    first = base.groupby(["animal_id", "lact_key"]).head(1)
    assert first["prev_milk"].isna().all() and (first["prev_missing"] == 1).all()
    # invalid / missing inputs never crash the builder
    milk, animals, vet, _ = synth
    broken = milk.head(50).copy()
    broken.loc[broken.index[:10], ["fat_pct", "protein_pct", "scc_thousand", "days_in_milk"]] = np.nan
    broken.loc[broken.index[10], "milk_kg"] = None
    out = F.build_base(broken, animals, vet)
    assert len(out) == 49 and out["fat_missing"].sum() == 10


def test_no_future_leakage_in_features(synth):
    """Changing anything after date t must not change any feature of rows at or before t."""
    milk, animals, vet, base = synth
    cut = pd.to_datetime(milk["event_date"]).median().normalize()
    m2 = milk.copy()
    later = pd.to_datetime(m2["event_date"]) > cut
    m2.loc[later, "milk_kg"] = m2.loc[later, "milk_kg"] * 3
    m2.loc[later, "scc_thousand"] = 9999
    extra = pd.DataFrame({"animal_id": animals["id"], "event_date": (cut + timedelta(days=1)).date(), "diagnosis_category": "mastitis"})
    v2 = pd.concat([vet, extra], ignore_index=True)
    b2 = F.build_base(m2, animals, v2)
    feats = sorted(set(F.FORECAST_FEATURES + F.RISK_FEATURES + F.ANOMALY_FEATURES) - {"stage_expected", "stage_ratio", "horizon_days"})
    a = base[base["event_date"] <= cut].set_index("id")[feats]
    b = b2[b2["event_date"] <= cut].set_index("id")[feats]
    pd.testing.assert_frame_equal(a.sort_index(), b.sort_index())
    # targets, by contrast, do look forward
    assert not base.set_index("id")["y_forecast"].equals(b2.set_index("id")["y_forecast"])


def test_time_split_is_chronological_with_embargo(synth):
    *_, base = synth
    d = base[base["y_forecast"].notna()]
    part, bounds = F.time_split(d["event_date"], d["target_date_forecast"])
    t1, t2 = pd.Timestamp(bounds["train_end"]), pd.Timestamp(bounds["valid_end"])
    tr, va, te = d[part == "train"], d[part == "valid"], d[part == "test"]
    assert tr["event_date"].max() < t1 <= va["event_date"].min() and va["event_date"].max() < t2 <= te["event_date"].min()
    assert (tr["target_date_forecast"] < t1).all(), "training targets must not reach into the validation period"
    assert (va["target_date_forecast"] < t2).all()
    assert (part == "embargo").any()


def test_forecast_beats_naive_baseline_and_is_reproducible(synth):
    *_, base = synth
    r1 = T.train_forecast(base, seed=3)
    assert r1.gate["passed"], r1.gate
    assert r1.metrics["test"]["mae"] < r1.metrics["baseline_naive_last"]["mae"]
    assert r1.metrics["interval"]["coverage_test"] > 0.5
    assert {s["segment"] for s in r1.metrics["segments"]["dim_stage"]} <= {"0–60", "61–150", "151–305", ">305"}
    r2 = T.train_forecast(base, seed=3)
    X = F.add_curve_features(base.tail(200), F.Curve.from_dict(r1.payload["curve"]), horizon_days=30)[r1.payload["features"]]
    assert np.allclose(r1.payload["model"].predict(X), r2.payload["model"].predict(X))
    assert r1.dataset["fingerprint"] == r2.dataset["fingerprint"]


def test_treeshap_contributions_add_up_to_prediction(synth):
    *_, base = synth
    r = T.train_forecast(base, seed=1)
    X = F.add_curve_features(base.tail(50), F.Curve.from_dict(r.payload["curve"]), horizon_days=30)[r.payload["features"]]
    contrib, b = explain.tree_shap(r.payload["model"], X)
    assert np.allclose(contrib.sum(axis=1) + b, r.payload["model"].predict(X), atol=1e-6)
    loc = explain.local(r.payload["features"], X.iloc[0], contrib[0], b[0])
    assert loc["contributions"] and abs(loc["sum_contributions"] - contrib[0].sum()) < 1e-3


def test_risk_model_learns_planted_signal_and_rejects_noise():
    milk, animals, vet = synthetic.generate(600, seed=11, mastitis_signal=True)
    good = T.train_risk(F.build_base(milk, animals, vet))
    assert good.gate["passed"] and good.metrics["test"]["roc_auc"] > 0.8
    assert good.metrics["test"]["roc_auc"] > good.metrics["baseline_stage_only"]["roc_auc"]
    # pure noise: same number of "mastitis" records on random animals and random dates, unrelated to anything
    rng = np.random.default_rng(0)
    d0, d1 = pd.to_datetime(milk["event_date"]).min(), pd.to_datetime(milk["event_date"]).max()
    noise_vet = pd.DataFrame({"animal_id": rng.choice(animals["id"], len(vet)),
                              "event_date": [(d0 + timedelta(days=int(x))).date() for x in rng.integers(0, (d1 - d0).days, len(vet))],
                              "diagnosis_category": "mastitis"})
    noise = T.train_risk(F.build_base(milk, animals, noise_vet))
    assert not noise.gate["passed"], "without a signal the gate must fail — no fake accuracy"


def test_risk_model_refuses_without_labels(synth):
    milk, animals, _vet, _ = synth
    empty_vet = pd.DataFrame(columns=["animal_id", "event_date", "diagnosis_category"])
    with pytest.raises(T.InsufficientData):
        T.train_risk(F.build_base(milk, animals, empty_vet))


def test_anomaly_model_flags_injected_anomalies(synth):
    *_, base = synth
    r = T.train_anomaly(base, seed=2)
    inj = r.metrics["synthetic_injection"]
    assert "SYNTHETIC" in inj["label"]
    assert r.metrics["holdout_flag_rate"] < 0.05
    assert inj["recall_by_type"]["yield_spike"] > 0.5
    assert r.metrics["surrogate_fidelity_r2"] > 0.7


def test_registry_artifact_roundtrip_and_tamper_detection(tmp_path, monkeypatch, synth):
    from app.core.config import get_settings
    from app.ml import registry
    from app.models import MLModel

    monkeypatch.setattr(get_settings(), "ml_artifact_dir", tmp_path)
    *_, base = synth
    r = T.train_anomaly(base)
    m = MLModel(id=987654, name="milk_anomaly", version=1, task="anomaly", algorithm=r.algorithm, status="ready")
    registry.save_artifact(m, r.payload)
    assert (tmp_path / "milk_anomaly" / "v1" / "manifest.json").exists()
    assert registry.load_artifact(m)["features"] == F.ANOMALY_FEATURES
    registry._cache.clear()
    with open(m.artifact_path, "ab") as f:
        f.write(b"tamper")
    with pytest.raises(registry.RegistryError):
        registry.load_artifact(m)


def test_curve_is_estimated_from_given_rows_only(synth):
    *_, base = synth
    c = F.Curve.fit(base.head(500))
    e = c.expected(pd.Series([1, 2, 5, None]), pd.Series([30, 30, 30, 30]))
    assert e.shape == (4,) and not np.isnan(e).any()
    assert F.Curve.from_dict(c.to_dict()).table == c.table


# ---------------------------------------------------------------------------------------------- phase 3 audit checks

def test_forecast_interval_is_evaluated_as_displayed(synth):
    *_, base = synth
    r = T.train_forecast(base, seed=4)
    iv = r.metrics["interval"]
    assert {"coverage_test_raw_quantiles", "quantile_crossing_share", "pinball_loss", "baseline_coverage_test"} <= set(iv)
    assert 0 <= iv["quantile_crossing_share"] <= 1
    assert iv["reliable"] == (0.72 <= iv["coverage_test"] <= 0.88 and iv["pinball_loss"]["model"] <= iv["pinball_loss"]["baseline_naive_residual_quantiles"])
    assert r.metrics["segments"]["horizon"], "horizon-specific errors must be reported"
    # displayed interval always contains the point forecast, even when quantile models cross
    point = np.array([10.0, 10.0, 10.0])
    lo, hi = T.display_interval(point, np.array([8.0, 11.0, 9.0]), np.array([12.0, 13.0, 9.5]))
    assert (lo <= point).all() and (hi >= point).all() and (lo <= hi).all()


def test_pinball_loss_matches_definition():
    y = np.array([1.0, 2.0, 3.0])
    q = np.array([2.0, 2.0, 2.0])
    # alpha=0.1: under-prediction (y>q) costs 0.1, over-prediction costs 0.9
    assert abs(T.pinball(y, q, 0.1) - (0.9 * 1 + 0 + 0.1 * 1) / 3) < 1e-12


def test_risk_model_without_milk_signal_fails_history_baseline_gate():
    """Labels unrelated to milk indicators: the model may still look 'good' from vet history alone — the gate must say no."""
    milk, animals, vet = synthetic.generate(600, seed=11, mastitis_signal=False)
    r = T.train_risk(F.build_base(milk, animals, vet))
    assert "baseline_vet_history" in r.metrics and "мастит" in r.metrics["label_source"]
    assert not r.gate["passed"]


def test_anomaly_surrogate_agreement_reported(synth):
    *_, base = synth
    r = T.train_anomaly(base, seed=2)
    ag = r.metrics["surrogate_agreement"]
    assert {"surrogate_recall_on_flagged", "surrogate_precision", "spearman"} <= set(ag)
    assert r.payload["explanation_reliable"] == r.metrics["explanation_reliable"]
    assert r.metrics["surrogate_training_rows"] > len(base) * 0.5


def test_classifier_shap_adds_up_to_logit_and_uses_own_row(synth):
    milk, animals, vet = synthetic.generate(600, seed=11, mastitis_signal=True)
    b = F.build_base(milk, animals, vet)
    r = T.train_risk(b)
    X = F.add_curve_features(b.tail(40), F.Curve.from_dict(r.payload["curve"]), horizon_days=0)
    feats = r.payload["features"]
    contrib, base_v = explain.tree_shap(r.payload["model"], X[feats])
    raw = r.payload["model"].predict(X[feats], raw_score=True)
    assert np.allclose(contrib.sum(axis=1) + base_v, raw, atol=1e-6)
    for i in (0, 17, 39):
        loc = explain.local(feats, X.iloc[i], contrib[i], base_v[i], top=len(feats))
        for c in loc["contributions"]:
            v = X.iloc[i][c["feature"]]
            assert (c["value"] is None and pd.isna(v)) or abs(c["value"] - float(v)) < 1e-3, "explanation must use this row's values"


def test_missing_artifact_raises_registry_error(tmp_path):
    from app.ml import registry
    from app.models import MLModel

    m = MLModel(id=987655, name="yield_forecast", version=9, artifact_path=str(tmp_path / "nope.joblib"), artifact_sha256="0" * 64)
    with pytest.raises(registry.RegistryError):
        registry.load_artifact(m)
    with pytest.raises(registry.RegistryError):
        registry.load_artifact(MLModel(id=987656, name="yield_forecast", version=1))
