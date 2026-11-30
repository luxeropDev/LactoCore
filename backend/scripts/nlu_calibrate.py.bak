"""Choose the NLU decision thresholds by stratified k-fold cross-validation over the TRAINING phrases.

For each fold the classifier is retrained without the held-out phrases, which are then run through the
full ``understand()`` (classifier + rule fusion). Reports, for candidate ACCEPT thresholds, the share
of held-out phrases accepted and the precision of accepted decisions. The evaluation benchmark is not
used here. Usage: .venv/bin/python -m scripts.nlu_calibrate
"""
from __future__ import annotations

import random
from collections import defaultdict
from datetime import date

from app.ai import nlu


def main(k: int = 5, seed: int = 7) -> None:
    X, y = nlu.CLASSIFIER._training_set()
    by: dict[str, list[int]] = defaultdict(list)
    for i, lab in enumerate(y):
        by[lab].append(i)
    rnd = random.Random(seed)
    fold = {}
    for idx in by.values():
        rnd.shuffle(idx)
        for j, i in enumerate(idx):
            fold[i] = j % k
    rows = []
    ref = date(2026, 10, 15)
    for f in range(k):
        tr = [i for i in range(len(X)) if fold[i] != f]
        model = nlu.build_model([X[i] for i in tr], [y[i] for i in tr])
        nlu.CLASSIFIER.model, nlu.CLASSIFIER.labels = model, list(model.classes_)
        for i in (i for i in range(len(X)) if fold[i] == f):
            r = nlu.understand(X[i], ref)
            second = r.alternatives[0][1] if r.alternatives else 0.0
            rows.append((r.confidence, r.confidence - second, r.skill == y[i]))
    nlu.CLASSIFIER.model = None
    n = len(rows)
    print(f"held-out phrases: {n}; top-1 accuracy (no threshold): {sum(c for *_x, c in rows) / n:.3f}")
    print("ACCEPT  MARGIN  accepted  precision_of_accepted")
    for acc in (0.25, 0.3, 0.33, 0.36, 0.4, 0.42, 0.45, 0.5):
        for mg in (0.0, 0.05, 0.08):
            a = [c for conf, m, c in rows if conf >= acc and m >= mg]
            print(f"{acc:5.2f}  {mg:5.2f}  {len(a) / n:8.3f}  {sum(a) / max(1, len(a)):9.3f}")
    wrong_conf = sorted(conf for conf, _m, c in rows if not c)
    print("confidence of wrong top-1 predictions (sorted):", [round(x, 2) for x in wrong_conf])


if __name__ == "__main__":
    main()
