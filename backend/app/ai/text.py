"""Russian text utilities for the local NLU: normalisation, tokenisation, a Snowball stemmer, formatting.

Everything here is pure Python with no model downloads. The stemmer is an implementation of the
public Snowball (Porter) algorithm for Russian; it is "light" morphology — good enough to make
«коров», «коровы», «коровам» or «отёлов», «отёла» look alike to the classifier and the rules.
"""
from __future__ import annotations

import re
from functools import lru_cache

_WORD = re.compile(r"[a-zа-я0-9]+(?:[.,][0-9]+)?", re.I)
_VOWELS = "аеиоуыэюя"

_PERFECTIVE_GERUND_1 = ("вшись", "вши", "в")          # preceded by а / я
_PERFECTIVE_GERUND_2 = ("ывшись", "ившись", "ывши", "ивши", "ыв", "ив")
_ADJECTIVE = ("ими", "ыми", "его", "ого", "ему", "ому", "ее", "ие", "ые", "ое", "ей", "ий", "ый", "ой", "ем", "им", "ым", "ом",
              "их", "ых", "ую", "юю", "ая", "яя", "ою", "ею")
_PARTICIPLE_1 = ("ем", "нн", "вш", "ющ", "щ")             # preceded by а / я
_PARTICIPLE_2 = ("ивш", "ывш", "ующ")
_REFLEXIVE = ("ся", "сь")
_VERB_1 = ("ла", "на", "ете", "йте", "ли", "й", "л", "ем", "н", "ло", "но", "ет", "ют", "ны", "ть", "ешь", "нно")  # after а / я
_VERB_2 = ("ила", "ыла", "ена", "ейте", "уйте", "ите", "или", "ыли", "ей", "уй", "ил", "ыл", "им", "ым", "ен", "ило", "ыло", "ено",
           "ят", "ует", "уют", "ит", "ыт", "ены", "ить", "ыть", "ишь", "ую", "ю")
_NOUN = ("иями", "ями", "ами", "ией", "иям", "ием", "иях", "ев", "ов", "ие", "ье", "еи", "ии", "ей", "ой", "ий", "ям", "ем", "ам", "ом",
         "ах", "ях", "ию", "ью", "ия", "ья", "а", "е", "и", "й", "о", "у", "ы", "ь", "ю", "я")
_SUPERLATIVE = ("ейше", "ейш")
_DERIVATIONAL = ("ость", "ост")


def normalize(s: str) -> str:
    """Lower-case, ё→е, unify dashes/quotes, collapse spaces."""
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»“”\"']", " ", s)
    s = re.sub(r"[‐‑‒–—―]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str) -> list[str]:
    return _WORD.findall(normalize(s))


def _rv(word: str) -> int:
    for i, ch in enumerate(word):
        if ch in _VOWELS:
            return i + 1
    return len(word)


def _r2(word: str) -> int:
    def r1(start: int) -> int:
        for i in range(start + 1, len(word)):
            if word[i] not in _VOWELS and word[i - 1] in _VOWELS:
                return i + 1
        return len(word)

    return r1(r1(0) - 1) if r1(0) < len(word) else len(word)


def _strip(word: str, start: int, endings: tuple[str, ...], after_a: bool = False) -> tuple[str, bool]:
    region = word[start:]
    for e in sorted(endings, key=len, reverse=True):
        if region.endswith(e):
            if after_a:
                pre = word[: len(word) - len(e)]
                if len(pre) > start and pre[-1] in "ая":
                    return pre, True
                continue
            return word[: len(word) - len(e)], True
    return word, False


@lru_cache(maxsize=20000)
def stem(word: str) -> str:
    """Snowball Russian stemmer (Porter, 2002)."""
    w = word.lower().replace("ё", "е")
    if len(w) < 3 or not re.fullmatch(r"[а-я]+", w):
        return w
    rv = _rv(w)
    # step 1
    w2, ok = _strip(w, rv, _PERFECTIVE_GERUND_1, after_a=True)
    if not ok:
        w2, ok = _strip(w, rv, _PERFECTIVE_GERUND_2)
    if not ok:
        w2, _ = _strip(w, rv, _REFLEXIVE)
        w3, ok = _strip(w2, rv, _ADJECTIVE)
        if ok:
            w4, ok2 = _strip(w3, rv, _PARTICIPLE_1, after_a=True)
            if not ok2:
                w4, _ = _strip(w3, rv, _PARTICIPLE_2)
            w2 = w4
        else:
            w3, ok = _strip(w2, rv, _VERB_1, after_a=True)
            if not ok:
                w3, ok = _strip(w2, rv, _VERB_2)
            if not ok:
                w3, _ = _strip(w2, rv, _NOUN)
            w2 = w3
    w = w2
    # step 2
    if w[rv:].endswith("и"):
        w = w[:-1]
    # step 3
    r2 = _r2(w)
    w, _ = _strip(w, max(r2, rv), _DERIVATIONAL)
    # step 4
    if w[rv:].endswith("нн"):
        w = w[:-1]
    else:
        w2, ok = _strip(w, rv, _SUPERLATIVE)
        if ok:
            w = w2[:-1] if w2.endswith("нн") else w2
        elif w[rv:].endswith("ь"):
            w = w[:-1]
    return w


def stems(s: str) -> list[str]:
    return [stem(t) for t in tokens(s)]


def stem_text(s: str) -> str:
    return " ".join(stems(s))


# ----------------------------------------------------------------------------- formatting (Russian)

def plural(n: float | int, one: str, few: str, many: str) -> str:
    if not float(n).is_integer():
        return few  # «1,5 коровы»
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def fmt_num(v: float | int | None, digits: int = 1) -> str:
    if v is None:
        return "—"
    if isinstance(v, int) or (float(v).is_integer() and digits == 0):
        s = f"{int(round(v)):,}".replace(",", " ")
        return s
    s = f"{float(v):,.{digits}f}".replace(",", " ").replace(".", ",")
    return s


def fmt_auto(v: float | int | None) -> str:
    """Compact number for tables: integers as is, ≥ 100 without decimals, otherwise up to 2 decimals (trailing zeros dropped)."""
    if v is None:
        return "—"
    if float(v).is_integer():
        return fmt_num(int(v), 0)
    if abs(v) >= 100:
        return fmt_num(round(v), 0)
    s = fmt_num(v, 2 if abs(v) < 10 else 1)
    return s.rstrip("0").rstrip(",") if "," in s else s


def fmt_pct(v: float | None, digits: int = 1, signed: bool = False) -> str:
    if v is None:
        return "—"
    sign = "+" if signed and v > 0 else ("−" if v < 0 else "")
    return f"{sign}{fmt_num(abs(v), digits)}%"


def fmt_signed(v: float | None, digits: int = 1, unit: str = "") -> str:
    if v is None:
        return "—"
    sign = "+" if v > 0 else ("−" if v < 0 else "±")
    return f"{sign}{fmt_num(abs(v), digits)}{(' ' + unit) if unit else ''}"


def animals_word(n: int) -> str:
    return plural(n, "животное", "животных", "животных")


def cows_word(n: int) -> str:
    return plural(n, "корова", "коровы", "коров")


def heads_word(n: int) -> str:
    return plural(n, "голова", "головы", "голов")


def records_word(n: int) -> str:
    return plural(n, "запись", "записи", "записей")
