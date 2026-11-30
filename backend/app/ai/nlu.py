"""Local natural-language understanding (no external services, no model downloads).

Pipeline for one question:
  1. normalisation + Snowball stemming (``app.ai.text``);
  2. intent ("skill") classification — TF-IDF over character n-grams of the normalised text and
     word n-grams of the stems, multinomial logistic regression trained at start-up on the bundled
     phrases (``nlu_data.SKILLS``, ~350 phrases, trains in well under a second);
  3. rule fusion — the high-precision regex parser of the previous assistant version and domain
     concept detectors (``lexicon``) add evidence to the classifier probabilities;
  4. entity extraction — period, group, animal references, limits, thresholds, dimensions,
     metrics, comparison, brevity, follow-up markers;
  5. confidence — top fused score, margin to the runner-up and domain coverage decide between
     *accept*, *clarify* (offer the top alternatives) and *not understood*.

The classifier is a statistical text classifier, not a language model: it does not generate
text and cannot invent data — it only chooses which approved skill to run.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.ai import lexicon as L
from app.ai.nlu_data import LEGACY_TO_SKILL, SKILLS
from app.ai.temporal import Period, PeriodError, extract
from app.ai.text import normalize, stem_text

log = logging.getLogger("lactocore.ai.nlu")

ACCEPT = 0.30          # fused confidence needed to act without asking (chosen by scripts/nlu_calibrate.py)
CLARIFY = 0.18         # below this the question is "not understood"
MARGIN = 0.05          # top-2 closer than this (and both plausible) → ask which one
DOMAIN_SKILLS_WITHOUT_CONCEPTS = {"help", "greeting", "out_of_scope"}

INZH_RX = re.compile(r"\b(kz\s?t?\s?\d[\d\s]{7,10}|t\d{9}|kzt\d{6,9})\b", re.I)
NUM_RX = re.compile(r"(?<![\d/%-])(?<!\d[.,])(\d{3,6})(?!\d|[.,/]\d|\s*%)")
NAME_RX = re.compile(r"(?:кличк\w*|по имени|коров[ау]?|корову|тёлк\w*|телк\w*)\s+([А-ЯЁ][а-яё]{2,})")


@dataclass
class NLUResult:
    text: str
    skill: str | None
    confidence: float
    decision: str                      # accept | clarify | reject
    alternatives: list[tuple[str, float]] = field(default_factory=list)
    entities: dict[str, Any] = field(default_factory=dict)
    concepts: set[str] = field(default_factory=set)
    legacy: tuple[str, dict] | None = None
    followup: dict[str, bool] = field(default_factory=dict)
    signals: list[str] = field(default_factory=list)   # human-readable evidence for observability

    def to_dict(self) -> dict:
        ent = dict(self.entities)
        if isinstance(ent.get("period"), Period):
            ent["period"] = ent["period"].to_dict()
        return {"skill": self.skill, "confidence": round(self.confidence, 3), "decision": self.decision,
                "alternatives": [{"skill": s, "score": round(p, 3)} for s, p in self.alternatives],
                "entities": ent, "concepts": sorted(self.concepts), "legacy_rule": self.legacy[0] if self.legacy else None,
                "followup": {k: v for k, v in self.followup.items() if v}, "signals": self.signals}


# ----------------------------------------------------------------------------- classifier

def build_model(X: list[str], y: list[str]):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline
    from sklearn.preprocessing import FunctionTransformer

    feats = FeatureUnion([
        ("chars", Pipeline([("norm", FunctionTransformer(lambda xs: [normalize(x) for x in xs])),
                            ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=1))])),
        ("stems", Pipeline([("stem", FunctionTransformer(lambda xs: [stem_text(x) for x in xs])),
                            ("tfidf", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, token_pattern=r"\S+"))])),
    ])
    model = Pipeline([("feats", feats), ("clf", LogisticRegression(C=12.0, solver="saga", max_iter=400, tol=1e-3))])
    model.fit(X, y)
    return model


class _Classifier:
    def __init__(self):
        self.model = None
        self.labels: list[str] = []
        self.lock = threading.Lock()
        self.train_ms: int | None = None
        self.n_phrases = 0

    def _training_set(self) -> tuple[list[str], list[str]]:
        from app.ai.intents import CATALOG

        X, y = [], []
        for name, spec in SKILLS.items():
            for p in spec["phrases"]:
                X.append(p)
                y.append(name)
        for name, intent in CATALOG.items():  # examples of the legacy catalogue are valid phrasings of the mapped skill
            for ex in intent.examples:
                if name in LEGACY_TO_SKILL:
                    X.append(ex)
                    y.append(LEGACY_TO_SKILL[name])
        return X, y

    def ensure(self):
        if self.model is not None:
            return
        with self.lock:
            if self.model is not None:
                return
            t0 = time.monotonic()
            X, y = self._training_set()
            model = build_model(X, y)
            self.labels = list(model.classes_)
            self.n_phrases = len(X)
            self.model = model
            self.train_ms = int((time.monotonic() - t0) * 1000)
            log.info("local NLU classifier trained: %s phrases, %s skills, %s ms", len(X), len(self.labels), self.train_ms)

    def proba(self, text: str) -> dict[str, float]:
        self.ensure()
        p = self.model.predict_proba([text])[0]
        return dict(zip(self.labels, (float(v) for v in p)))


CLASSIFIER = _Classifier()


def classifier_info() -> dict:
    return {"type": "tfidf(char 2-5 + stem word 1-2) + logistic regression", "trained": CLASSIFIER.model is not None,
            "phrases": CLASSIFIER.n_phrases, "skills": len(SKILLS), "train_ms": CLASSIFIER.train_ms}


# ----------------------------------------------------------------------------- entities

_LIMIT_WORDS = {"три": 3, "пять": 5, "пятерку": 5, "десять": 10, "десятку": 10, "двадцать": 20, "пятнадцать": 15}


def _limit(t: str) -> int | None:
    w = re.search(r"\b(" + "|".join(_LIMIT_WORDS) + r")\s+(?:сам\w+\s+|лучш\w+\s+|худш\w+\s+)?\w*\s*(коров|животн|голов|особ)", t) \
        or re.search(r"(?:топ|первы[ех]|покажи|назови)\W+(" + "|".join(_LIMIT_WORDS) + r")\b", t)
    if w:
        return _LIMIT_WORDS[w.group(1)]
    m = re.search(r"\bтоп.?(\d{1,3})\b", t) or re.search(r"\b(\d{1,3})\s+(?:сам\w+\s+|лучш\w+\s+|худш\w+\s+)?(коров|животн|голов|особ|запис|позиц)", t) \
        or re.search(r"(?:покажи|выведи|назови|первы[ех])\s+(\d{1,3})\b", t)
    if m:
        n = int(m.group(1))
        return n if 1 <= n <= 500 else None
    return None


def _dimension(t: str) -> str | None:
    if re.search(r"по (технологическ\w+ )?группам|в разрезе групп|по каждой групп|в каждой групп|сравни\w* групп|каждой групп|"
                 r"\bкак\w* групп\w*|групп\w* (наиболее|самая) продуктивн|"
                 r"между группами|групп\w* по (удою|продуктивности|надою)", t):
        return "group"
    if re.search(r"по пород|в разрезе пород|как\w* пород|разных пород|сравни\w* пород|между пород", t):
        return "breed"
    if re.search(r"по (номеру |номерам )?лактац|в разрезе лактац|по лактациям|перв\w+ и \w+ лактац|первотел", t):
        return "lactation"
    if re.search(r"по месяцам|помесячно|ежемесячн", t):
        return "month"
    if re.search(r"по неделям|понедельно|еженедельн", t):
        return "week"
    if re.search(r"по дням|ежедневн|подневн", t):
        return "day"
    return None


METRIC_PATTERNS = [("scc", L.CONCEPTS["scc"]), ("fat", L.CONCEPTS["fat"]), ("protein", L.CONCEPTS["protein"]),
                   ("lactation", r"лактац"), ("dim", r"дн\w* лактац|дней в доении"), ("milk", L.CONCEPTS["milk"])]


def _metrics(t: str) -> list[str]:
    found = []
    for name, rx in METRIC_PATTERNS:
        m = re.search(rx, t)
        if m:
            found.append((m.start(), name))
    found.sort()
    out = []
    for _, n in found:
        if n not in out and not (n == "lactation" and "dim" in out):
            out.append(n)
    return out


def _status(t: str) -> str | None:
    if re.search(r"выбывш|выбыл|списанн|ушедш", t):
        return "departed"
    if re.search(r"все[хм]? (животных|коров)? ?(включая|в том числе) выбыв|за всю историю|когда.?либо", t):
        return "all"
    return None


def extract_entities(question: str, t: str, ref: date, anchor: date | None = None) -> dict[str, Any]:
    from app.ai.parser import find_group, find_lactation

    e: dict[str, Any] = {}
    try:
        p = extract(t, ref, anchor)
        if p:
            e["period"] = p
    except PeriodError as ex:
        e["period_error"] = str(ex)
    g = find_group(t)
    if g:
        e["group"] = g
    refs: list[str] = []
    for m in INZH_RX.finditer(t):
        refs.append(re.sub(r"\s+", "", m.group(1)).upper())
    period_txt = INZH_RX.sub(" ", t)
    for m in NUM_RX.finditer(period_txt):
        n = m.group(1)
        if len(n) == 4 and n.startswith("20") and re.search(rf"{n}\s*(год|г\.|г\b)", t):
            continue  # a year
        if re.search(rf"{n}\s*(%|дн|день|дня|недел|месяц|мес|кг|тыс|лет|год)", t):
            continue
        if re.search(rf"(топ.?|сомк\w*|соматик\w*|выше|больше|более|ниже|меньше|менее|порог\w*)\s*{n}", t) and not re.search(rf"(номер\w*|инв\w*|№)\s*{n}", t):
            continue
        refs.append(n)
    for m in NAME_RX.finditer(question):
        name = m.group(1)
        if name.lower() not in ("сухостой", "раздой", "нетель", "госпиталь"):
            refs.append(name)
    if refs:
        e["animal_refs"] = list(dict.fromkeys(refs))[:5]
    lim = _limit(t)
    if lim:
        e["limit"] = lim
    m = re.search(r"(?:выше|больше|более|свыше|>|порог\w*)\s*(\d{2,4})", t)
    if m and (L.has(t, "scc") or "порог" in t):
        v = int(m.group(1))
        if 50 <= v <= 5000:
            e["threshold"] = v
    m = re.search(r"(\d{1,2})\s*%", t)
    if m:
        e["percent"] = int(m.group(1))
    d = _dimension(t)
    if d:
        e["dimension"] = d
    mets = _metrics(t)
    if mets:
        e["metrics"] = mets
    st = _status(t)
    if st:
        e["status"] = st
    lac = find_lactation(t)
    if lac:
        e["lactation"] = lac
    if L.has(t, "top"):
        e["direction"] = "top"
    if L.has(t, "bottom"):
        e["direction"] = "bottom"
    if re.search(r"ниже средн|меньше средн|ниже уровня ферм", t):
        e["relative"] = "below_avg"
    elif re.search(r"выше средн|больше средн", t):
        e["relative"] = "above_avg"
    if L.has(t, "compare") or L.COMPARE_PREV.search(t):
        e["compare"] = True
    if L.COMPARE_PREV.search(t) or re.search(r"с прошлым|с предыдущим|чем в прошлом|по сравнению с", t):
        e["compare_previous"] = True
    if L.has(t, "brief"):
        e["length"] = "short"
    elif L.has(t, "detail"):
        e["length"] = "long"
    if re.search(r"категори\w* мастит|мастит", t):
        e["diagnosis_category"] = "mastitis"
    return e


# ----------------------------------------------------------------------------- fusion

RULE_BOOSTS: list[tuple[str, callable]] = [
    ("decline_analysis", lambda c, t: "why" in c and ("milk" in c or "worse" in c) and "ml" not in c and "risk" not in c),
    ("decline_analysis", lambda c, t: bool(re.search(r"(как\w*|что) (показател\w*|метрик\w*)? ?ухудш|ухудшил\w* показател", t))),
    ("ml_explain", lambda c, t: ("why" in c or "объясн" in t or "фактор" in t) and ("ml" in c or "risk" in c or "forecast" in c)),
    ("under_treatment", lambda c, t: "treatment" in c and "vet" not in c and "attention" not in c),
    ("vet_attention", lambda c, t: "attention" in c and ("vet" in c or "осмотр" in t)),
    ("attention", lambda c, t: "attention" in c and "vet" not in c),
    ("ml_forecast", lambda c, t: "forecast" in c),
    ("ml_risk", lambda c, t: "risk" in c and "why" not in c),
    ("ml_risk", lambda c, t: bool(re.search(r"групп\w* риска|зон\w* риска", t))),
    ("milk_summary", lambda c, t: "milk" in c and bool(L.REF_SET.search(t)) and not ({"top", "bottom", "trend", "compare", "forecast"} & c)),
    ("ml_anomalies", lambda c, t: "anomaly" in c and "data_quality" not in c),
    ("ml_status", lambda c, t: ("forecast" in c or "ml" in c) and "available" in c),
    ("farm_overview", lambda c, t: "overview" in c),
    ("calving_expected", lambda c, t: "calving" in c and "expected" in c),
    ("correlation", lambda c, t: "correlation" in c and len(_metrics(t)) >= 2),
    ("milk_compare_periods", lambda c, t: "compare" in c and "milk" in c and _dimension(t) is None),
    ("milk_by_dimension", lambda c, t: _dimension(t) in ("group", "breed", "lactation") and ("milk" in c or "compare" in c)),
    ("milk_trend", lambda c, t: _dimension(t) in ("month", "week", "day") or ("trend" in c and "milk" in c and "why" not in c and "worse" not in c)),
    ("milk_rank_low", lambda c, t: "bottom" in c and ("milk" in c or "animals" in c) and _dimension(t) is None),
    ("milk_rank_top", lambda c, t: "top" in c and ("milk" in c or "animals" in c) and _dimension(t) is None),
    ("milk_compare_periods", lambda c, t: "milk" in c and bool(L.COMPARE_PREV.search(t)) and _dimension(t) is None),
    ("quality_summary", lambda c, t: "scc" in c and ("average" in c or "trend" in c) and "correlation" not in c),
    ("vet_attention", lambda c, t: "vet" in c and bool(re.search(r"нужно|надо|показать|осмотр|проверить|осмотреть", t))),
    ("quality_summary", lambda c, t: ("fat" in c or "protein" in c or "quality" in c) and "correlation" not in c),
    ("data_quality", lambda c, t: "data_quality" in c),
    ("pedigree", lambda c, t: "pedigree" in c and not re.search(r"без|неполн|отсутств|не указан|неизвест", t)),
    ("help", lambda c, t: "help" in c),
    ("greeting", lambda c, t: ("greeting" in c or "thanks" in c) and len(t.split()) <= 4),
]
# the previous version's regex parser is precise for its own phrasings but over-eager on some keywords
LEGACY_GUARDS = {
    "missing_pedigree": lambda c, t: not re.search(r"без|неполн|отсутств|не указан|не заполн|неизвест|нет (матер|отц|родител)", t),
    "calving_count": lambda c, t: "expected" in c,
    "recent_calvings": lambda c, t: "expected" in c,
    "high_scc": lambda c, t: bool({"average", "trend", "correlation"} & c),
    "top_milk": lambda c, t: _dimension(t) is not None or "лучше или хуже" in t,
    "departures": lambda c, t: "milk" in c,
    "find_animal": lambda c, t: bool({"pedigree", "ml", "why"} & c),
}
DOMAIN_CONCEPTS = set(L.CONCEPTS) - {"list", "count", "today", "detail", "brief", "average", "total", "available", "help", "greeting", "thanks",
                                     "compare", "expected"}


def understand(question: str, ref: date, anchor: date | None = None) -> NLUResult:
    from app.ai.parser import parse

    t = normalize(question)
    conc = L.concepts(t)
    ent = extract_entities(question, t, ref, anchor)
    followup = {
        "ref_set": bool(L.REF_SET.search(t)), "ref_one": bool(L.REF_ONE.search(t)), "ref_group": bool(L.REF_GROUP.search(t)),
        "ref_period": bool(L.REF_PERIOD.search(t)), "follow_start": bool(L.FOLLOW_START.search(t)), "more": bool(L.MORE.search(t)),
        "why_only": bool(L.WHY_ONLY.search(t)), "compare_prev": bool(L.COMPARE_PREV.search(t)),
    }
    signals: list[str] = []
    scores = CLASSIFIER.proba(t)
    top_clf = max(scores, key=scores.get)
    signals.append(f"classifier: {top_clf} {scores[top_clf]:.2f}")
    legacy = None
    try:
        legacy = parse(question, ref)
    except Exception:  # the legacy parser must never break the pipeline
        legacy = None
    if legacy and legacy[0] in LEGACY_TO_SKILL:
        guard = LEGACY_GUARDS.get(legacy[0])
        if guard and guard(conc, t):
            signals.append(f"rule parser: {legacy[0]} ignored (context words contradict it)")
        else:
            s = LEGACY_TO_SKILL[legacy[0]]
            scores[s] = scores.get(s, 0) + 0.45
            signals.append(f"rule parser: {legacy[0]} → {s}")
    for skill, cond in RULE_BOOSTS:
        try:
            if cond(conc, t):
                scores[skill] = scores.get(skill, 0) + 0.3
                signals.append(f"concept rule → {skill}")
        except Exception:
            continue
    total = sum(scores.values()) or 1.0
    fused = {k: v / total for k, v in scores.items()}
    ranked = sorted(fused.items(), key=lambda kv: -kv[1])
    top, conf = ranked[0]
    second = ranked[1] if len(ranked) > 1 else (None, 0.0)
    domain = conc & DOMAIN_CONCEPTS
    coverage = len(domain) + (1 if legacy else 0) + (1 if ent.get("animal_refs") or ent.get("group") else 0)
    if coverage == 0 and top not in DOMAIN_SKILLS_WITHOUT_CONCEPTS:
        conf *= 0.5
        signals.append("no domain vocabulary recognised: confidence halved")
    if top == "out_of_scope" and coverage > 0:
        # domain words present: the question is about the farm even if phrased unusually
        top, conf = second[0], second[1]
        ranked = ranked[1:]
        second = ranked[1] if len(ranked) > 1 else (None, 0.0)
    if conf >= ACCEPT and (conf - second[1] >= MARGIN or second[1] < CLARIFY):
        decision = "accept"
    elif conf >= CLARIFY:
        decision = "clarify"
    else:
        decision = "reject"
    if top == "out_of_scope":
        decision = "reject"
    return NLUResult(text=t, skill=top, confidence=conf, decision=decision, alternatives=ranked[1:4], entities=ent, concepts=conc,
                     legacy=legacy, followup=followup, signals=signals)


def skill_title(name: str) -> str:
    return SKILLS.get(name, {}).get("title", name)
