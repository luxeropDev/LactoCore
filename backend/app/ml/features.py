"""Feature engineering for control-milking time series.

Every feature of a row at date *t* is computed only from that row and from strictly earlier rows
of the same animal (``shift(1)`` before every rolling/expanding window, ``merge_asof`` with
``allow_exact_matches=False`` for veterinary history). Targets look forward and are kept in
separate ``y_*`` / ``target_*`` columns that are never part of a feature list.

Inputs are plain DataFrames so the same code runs on database extracts, on synthetic test data
and inside the inference path:

* ``milk``    — id, animal_id, event_date, milk_kg, fat_pct, protein_pct, scc_thousand, lactation_number, days_in_milk
* ``animals`` — id, birth_date, breed_id
* ``vet``     — animal_id, event_date, diagnosis_category
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

FORECAST_HORIZON_DAYS = 30      # inference horizon (next monthly control milking)
NEXT_GAP_RANGE = (15, 50)       # a "next control milking" target is used only within this gap
RISK_WINDOW_DAYS = 30           # udder-health label: mastitis record within (t, t+30]
RISK_EXCLUDE_RECENT_DAYS = 14   # rows right after a mastitis record are an ongoing episode, not an early signal

# Human-readable names for the UI / explanations.
FEATURE_LABELS: dict[str, str] = {
    "milk_kg": "Удой на дату контроля, кг",
    "dim": "Дни лактации",
    "lactation_number": "Номер лактации",
    "age_days": "Возраст, дней",
    "breed_id": "Порода",
    "month_sin": "Сезон (sin)",
    "month_cos": "Сезон (cos)",
    "horizon_days": "Горизонт прогноза, дней",
    "prev_milk": "Удой на прошлом контроле, кг",
    "delta_prev": "Изменение удоя к прошлому контролю, кг",
    "rel_delta_prev": "Относительное изменение удоя к прошлому контролю",
    "days_since_prev": "Дней с прошлого контроля",
    "roll3_mean": "Средний удой за 3 прошлых контроля, кг",
    "roll3_cv": "Нестабильность удоя (CV, 3 контроля)",
    "prior_median": "Индивидуальная медиана удоя (10 прошлых контролей)",
    "robust_z": "Отклонение от индивидуального базового уровня (робастный z)",
    "stage_expected": "Ожидаемый удой для стадии и номера лактации, кг",
    "stage_ratio": "Удой / ожидаемый для стадии лактации",
    "scc_log": "СОМК, log(1+тыс./мл)",
    "scc_prev_log": "СОМК на прошлом контроле, log",
    "scc_delta": "Изменение СОМК (log) к прошлому контролю",
    "scc_max3_log": "Максимум СОМК за 3 прошлых контроля, log",
    "fat_pct": "Жир, %",
    "protein_pct": "Белок, %",
    "fp_ratio": "Соотношение жир/белок",
    "fat_delta": "Изменение жира, п.п.",
    "protein_delta": "Изменение белка, п.п.",
    "mastitis_365": "Записей о мастите за прошлые 365 дней",
    "vet_any_30": "Ветеринарных записей за прошлые 30 дней",
    "days_since_vet": "Дней с последней ветеринарной записи",
    "days_since_mastitis": "Дней с последней записи о мастите",
    "fat_missing": "Нет данных о жире",
    "protein_missing": "Нет данных о белке",
    "scc_missing": "Нет данных о СОМК",
    "prev_missing": "Нет предыдущего контроля в лактации",
}

FORECAST_FEATURES = ["milk_kg", "dim", "lactation_number", "age_days", "month_sin", "month_cos", "horizon_days", "prev_milk",
                     "delta_prev", "rel_delta_prev", "days_since_prev", "roll3_mean", "roll3_cv", "prior_median", "stage_expected",
                     "stage_ratio", "scc_log", "scc_delta", "fat_pct", "protein_pct", "fp_ratio", "mastitis_365", "vet_any_30",
                     "days_since_vet", "prev_missing"]
RISK_FEATURES = ["milk_kg", "dim", "lactation_number", "age_days", "month_sin", "month_cos", "rel_delta_prev", "days_since_prev",
                 "roll3_cv", "robust_z", "stage_ratio", "scc_log", "scc_prev_log", "scc_delta", "scc_max3_log", "fat_pct", "protein_pct",
                 "fp_ratio", "fat_delta", "protein_delta", "mastitis_365", "vet_any_30", "days_since_vet", "days_since_mastitis",
                 "scc_missing", "prev_missing"]
ANOMALY_FEATURES = ["robust_z", "rel_delta_prev", "stage_ratio", "roll3_cv", "scc_log", "scc_delta", "fp_ratio", "fat_delta",
                    "protein_delta", "days_since_prev"]


@dataclass
class Curve:
    """Median yield by parity bucket × 15-day DIM bin, estimated on the training period only."""

    table: dict[str, float]
    overall: float

    @staticmethod
    def key(parity, dim) -> str:
        p = 1 if (parity is None or (isinstance(parity, float) and np.isnan(parity)) or parity <= 1) else (2 if parity == 2 else 3)
        b = int(min(max(dim if dim == dim and dim is not None else 0, 0), 449) // 15)
        return f"{p}:{b}"

    @classmethod
    def fit(cls, df: pd.DataFrame) -> Curve:
        d = df[["lactation_number", "dim", "milk_kg"]].dropna(subset=["dim", "milk_kg"])
        if d.empty:
            return cls({}, float("nan"))
        keys = [cls.key(p, x) for p, x in zip(d["lactation_number"], d["dim"])]
        med = d.assign(_k=keys).groupby("_k")["milk_kg"].agg(["median", "size"])
        table = {k: float(v) for k, v in med.loc[med["size"] >= 5, "median"].items()}
        return cls(table, float(d["milk_kg"].median()))

    def expected(self, parity: pd.Series, dim: pd.Series) -> np.ndarray:
        par = pd.to_numeric(pd.Series(parity), errors="coerce").to_numpy(dtype=float)
        dm = pd.to_numeric(pd.Series(dim), errors="coerce").fillna(0).to_numpy(dtype=float)
        p = np.where(np.isnan(par) | (par <= 1), 1, np.where(par == 2, 2, 3))
        b = (np.clip(dm, 0, 449) // 15).astype(int)
        keys = pd.Series(p.astype(str)) + ":" + pd.Series(b.astype(str))
        return keys.map(self.table).fillna(self.overall).to_numpy(dtype=float)

    def to_dict(self) -> dict:
        return {"table": self.table, "overall": self.overall}

    @classmethod
    def from_dict(cls, d: dict) -> Curve:
        return cls(dict(d.get("table") or {}), float(d.get("overall", float("nan"))))


def _dt(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).astype("datetime64[ns]")


def _prepare_milk(milk: pd.DataFrame) -> pd.DataFrame:
    m = milk.copy()
    m["event_date"] = _dt(m["event_date"])
    m = m.dropna(subset=["animal_id", "event_date", "milk_kg"])
    m["animal_id"] = m["animal_id"].astype("int64")
    for c in ("milk_kg", "fat_pct", "protein_pct", "scc_thousand", "lactation_number", "days_in_milk"):
        m[c] = pd.to_numeric(m.get(c), errors="coerce").astype(float)
    m = m.sort_values(["animal_id", "event_date", "id"], kind="mergesort").reset_index(drop=True)
    m["lact_key"] = m["lactation_number"].fillna(-1)
    return m


def _groll(series: pd.Series, keys: list[pd.Series], window: int, min_periods: int, fn: str, *args) -> pd.Series:
    """Rolling window inside each group (vectorised; rows must be sorted by the keys)."""
    r = getattr(series.groupby(keys, sort=False).rolling(window, min_periods=min_periods), fn)(*args)
    return r.reset_index(level=list(range(len(keys))), drop=True).reindex(series.index)


def build_base(milk: pd.DataFrame, animals: pd.DataFrame, vet: pd.DataFrame) -> pd.DataFrame:
    """Curve-independent features and forward-looking targets. One row per valid control milking."""
    m = _prepare_milk(milk)
    if m.empty:
        return m
    g_lact = m.groupby(["animal_id", "lact_key"], sort=False)
    g_an = m.groupby("animal_id", sort=False)

    m["dim"] = m["days_in_milk"]
    m["prev_milk"] = g_lact["milk_kg"].shift(1)
    m["prev_date"] = g_lact["event_date"].shift(1)
    m["days_since_prev"] = (m["event_date"] - m["prev_date"]).dt.days.astype(float)
    m["delta_prev"] = m["milk_kg"] - m["prev_milk"]
    m["rel_delta_prev"] = m["delta_prev"] / m["prev_milk"].where(m["prev_milk"] > 0)
    lact_keys = [m["animal_id"], m["lact_key"]]
    an_keys = [m["animal_id"]]
    s_lact = g_lact["milk_kg"].shift(1)
    s_an = g_an["milk_kg"].shift(1)
    prev3 = _groll(s_lact, lact_keys, 3, 1, "mean")
    std3 = _groll(s_lact, lact_keys, 3, 2, "std")
    m["roll3_mean"] = prev3
    m["roll3_cv"] = std3 / prev3.where(prev3 > 0)
    # individual baseline over the last 10 prior tests of the animal (across lactations), robust scale from IQR
    m["prior_median"] = _groll(s_an, an_keys, 10, 3, "median")
    q75 = _groll(s_an, an_keys, 10, 4, "quantile", 0.75)
    q25 = _groll(s_an, an_keys, 10, 4, "quantile", 0.25)
    m["robust_sigma"] = ((q75 - q25) / 1.349).clip(lower=1.0)
    m["robust_z"] = (m["milk_kg"] - m["prior_median"]) / m["robust_sigma"]

    m["scc_log"] = np.log1p(m["scc_thousand"])
    m["scc_prev_log"] = g_lact["scc_log"].shift(1)
    m["scc_delta"] = m["scc_log"] - m["scc_prev_log"]
    m["scc_max3_log"] = _groll(g_lact["scc_log"].shift(1), lact_keys, 3, 1, "max")
    m["fp_ratio"] = m["fat_pct"] / m["protein_pct"].where(m["protein_pct"] > 0)
    m["fat_delta"] = m["fat_pct"] - g_lact["fat_pct"].shift(1)
    m["protein_delta"] = m["protein_pct"] - g_lact["protein_pct"].shift(1)

    month = m["event_date"].dt.month
    m["month_sin"] = np.sin(2 * np.pi * month / 12)
    m["month_cos"] = np.cos(2 * np.pi * month / 12)

    a = animals[["id", "birth_date", "breed_id"]].rename(columns={"id": "animal_id"}).copy()
    a["birth_date"] = _dt(a["birth_date"])
    a["animal_id"] = a["animal_id"].astype("int64")
    m = m.merge(a, on="animal_id", how="left")
    m["age_days"] = (m["event_date"] - m["birth_date"]).dt.days.astype(float)

    m["fat_missing"] = m["fat_pct"].isna().astype(float)
    m["protein_missing"] = m["protein_pct"].isna().astype(float)
    m["scc_missing"] = m["scc_thousand"].isna().astype(float)
    m["prev_missing"] = m["prev_milk"].isna().astype(float)

    m = _vet_history(m, vet)

    # ---- forward-looking targets (never features)
    g_lact = m.groupby(["animal_id", "lact_key"], sort=False)
    m["next_milk"] = g_lact["milk_kg"].shift(-1)
    m["next_date"] = g_lact["event_date"].shift(-1)
    m["next_gap"] = (m["next_date"] - m["event_date"]).dt.days.astype(float)
    ok = m["next_gap"].between(*NEXT_GAP_RANGE)
    m["y_forecast"] = m["next_milk"].where(ok)
    m["target_date_forecast"] = m["next_date"].where(ok)
    m["next_dim"] = m["dim"] + m["next_gap"]
    return m


def _vet_history(m: pd.DataFrame, vet: pd.DataFrame) -> pd.DataFrame:
    v = vet.dropna(subset=["animal_id", "event_date"]).copy() if vet is not None and len(vet) else pd.DataFrame(
        columns=["animal_id", "event_date", "diagnosis_category"])
    v["event_date"] = _dt(v["event_date"])
    v["animal_id"] = v["animal_id"].astype("int64")
    v = v.sort_values(["event_date", "animal_id"], kind="mergesort")
    mast = v[v["diagnosis_category"] == "mastitis"].copy()

    left = m[["event_date", "animal_id"]].reset_index().sort_values(["event_date", "animal_id"], kind="mergesort")

    def asof(right: pd.DataFrame, on_shift_days: int = 0, direction: str = "backward") -> pd.DataFrame:
        lft = left.copy()
        lft["t"] = lft["event_date"] - pd.Timedelta(days=on_shift_days)
        r = right[["animal_id", "event_date", "cum"]].rename(columns={"event_date": "t_ev"}) if len(right) else pd.DataFrame(
            {"animal_id": pd.Series(dtype="int64"), "t_ev": pd.Series(dtype="datetime64[ns]"), "cum": pd.Series(dtype=float)})
        r = r.sort_values(["t_ev", "animal_id"], kind="mergesort")
        lft = lft.sort_values(["t", "animal_id"], kind="mergesort")
        out = pd.merge_asof(lft, r, left_on="t", right_on="t_ev", by="animal_id", direction=direction, allow_exact_matches=False)
        return out.set_index("index")

    for frame in (v, mast):
        frame["cum"] = frame.groupby("animal_id").cumcount() + 1.0

    now_v = asof(v)
    m["days_since_vet"] = (m["event_date"] - now_v["t_ev"].reindex(m.index)).dt.days.astype(float)
    cnt_now = now_v["cum"].reindex(m.index).fillna(0)
    cnt_30 = asof(v, 30)["cum"].reindex(m.index).fillna(0)
    m["vet_any_30"] = (cnt_now - cnt_30).clip(lower=0)

    now_m = asof(mast)
    m["days_since_mastitis"] = (m["event_date"] - now_m["t_ev"].reindex(m.index)).dt.days.astype(float)
    m["mastitis_365"] = (now_m["cum"].reindex(m.index).fillna(0) - asof(mast, 365)["cum"].reindex(m.index).fillna(0)).clip(lower=0)

    # label: first mastitis record strictly after t
    fwd = asof(mast, 0, "forward")
    m["next_mastitis_days"] = (fwd["t_ev"].reindex(m.index) - m["event_date"]).dt.days.astype(float)
    return m


def add_curve_features(df: pd.DataFrame, curve: Curve, horizon_days: float | None = None) -> pd.DataFrame:
    out = df.copy()
    out["stage_expected"] = curve.expected(out["lactation_number"], out["dim"])
    out["stage_ratio"] = out["milk_kg"] / np.where(out["stage_expected"] > 0, out["stage_expected"], np.nan)
    if horizon_days is not None:
        out["horizon_days"] = float(horizon_days)
    else:
        out["horizon_days"] = out["next_gap"]
    nd = out["dim"] + out["horizon_days"]
    out["stage_expected_next"] = curve.expected(out["lactation_number"], nd)
    return out


def risk_label(df: pd.DataFrame, data_end: pd.Timestamp) -> pd.Series:
    """1/0 label, NaN when the 30-day window is censored by the end of data or the row is inside an ongoing episode."""
    y = (df["next_mastitis_days"] <= RISK_WINDOW_DAYS).astype(float)
    censored = df["event_date"] + pd.Timedelta(days=RISK_WINDOW_DAYS) > data_end
    ongoing = df["days_since_mastitis"] <= RISK_EXCLUDE_RECENT_DAYS
    return y.where(~censored & ~ongoing)


def time_split(dates: pd.Series, target_end: pd.Series, fractions=(0.70, 0.85)) -> tuple[pd.Series, dict]:
    """Chronological split with an embargo: a training row whose target reaches into the next period is dropped.

    Returns a Series of ``train | valid | test | embargo`` and the boundary dates.
    """
    t1 = dates.quantile(fractions[0])
    t2 = dates.quantile(fractions[1])
    part = pd.Series(np.where(dates < t1, "train", np.where(dates < t2, "valid", "test")), index=dates.index)
    part[(part == "train") & (target_end >= t1)] = "embargo"
    part[(part == "valid") & (target_end >= t2)] = "embargo"
    return part, {"train_end": t1.date().isoformat(), "valid_end": t2.date().isoformat(),
                  "start": dates.min().date().isoformat(), "end": dates.max().date().isoformat()}
