"""SYNTHETIC data for testing and benchmarking the ML pipeline only.

Nothing produced here is ever written to the farm database or used for a model that is
registered for production; metrics obtained on it are labelled ``synthetic`` everywhere.
The generator plants known patterns (lactation curve, SCC rise and yield drop before a
mastitis record) so tests can verify that the pipeline *can* learn a signal when one exists.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd


def generate(n_animals: int = 300, start: date = date(2022, 1, 1), months: int = 36, seed: int = 7,
             mastitis_signal: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    milk_rows, vet_rows, animal_rows = [], [], []
    mid = 0
    for aid in range(1, n_animals + 1):
        birth = start - timedelta(days=int(rng.integers(700, 2500)))
        animal_rows.append({"id": aid, "birth_date": birth, "breed_id": int(rng.integers(1, 3))})
        calving = start + timedelta(days=int(rng.integers(-200, 120)))
        parity = int(rng.integers(1, 5))
        level = rng.normal(1.0, 0.12)
        end = start + timedelta(days=30 * months)
        while calving < end:
            # one optional mastitis episode per lactation
            ep = calving + timedelta(days=int(rng.integers(30, 250))) if rng.random() < 0.25 else None
            if ep and ep < end:
                vet_rows.append({"animal_id": aid, "event_date": ep, "diagnosis_category": "mastitis"})
            d = calving + timedelta(days=int(rng.integers(8, 20)))
            while d < min(calving + timedelta(days=320), end):
                dim = (d - calving).days
                a, b, c = (17.0 if parity == 1 else 20.5), 0.22, 0.0032
                milk = level * a * max(dim, 4) ** b * math.exp(-c * dim) * rng.uniform(0.93, 1.07)
                scc = rng.lognormal(math.log(130), 0.5)
                if mastitis_signal and ep is not None and 0 <= (ep - d).days <= 25:
                    scc *= rng.uniform(4, 9)
                    milk *= rng.uniform(0.75, 0.9)
                if d >= start and d < end:
                    mid += 1
                    milk_rows.append({"id": mid, "animal_id": aid, "event_date": d, "milk_kg": round(milk, 1),
                                      "fat_pct": round(rng.normal(3.8, 0.2), 2), "protein_pct": round(rng.normal(3.2, 0.1), 2),
                                      "scc_thousand": round(scc), "lactation_number": parity, "days_in_milk": dim})
                d += timedelta(days=int(rng.integers(26, 35)))
            calving += timedelta(days=int(rng.integers(370, 430)))
            parity += 1
    return pd.DataFrame(milk_rows), pd.DataFrame(animal_rows), pd.DataFrame(vet_rows, columns=["animal_id", "event_date", "diagnosis_category"])
