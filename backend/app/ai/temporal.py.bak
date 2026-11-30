"""Date / period extraction from Russian questions.

Periods are resolved against a *reference date*: the operational "today" of the farm. For a demo
dataset that ends in the past this is the last data date (same convention as the «Задачи» screen),
and every label says which date was used, so the user is never misled about "today".
"""
from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta

MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма[йяе]": 5, "июн": 6, "июл": 7, "август": 8, "сентябр": 9,
          "октябр": 10, "ноябр": 11, "декабр": 12}
MONTH_NAMES = ["", "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]
MONTH_GEN = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
_NUM_WORDS = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "десять": 10,
              "четырнадцать": 14, "пятнадцать": 15, "двадцать": 20, "тридцать": 30, "шестьдесят": 60, "девяносто": 90}
MAX_SPAN_DAYS = 3 * 366


@dataclass
class Period:
    start: date
    end: date
    label: str
    unit: str = "days"          # day | days | week | month | year | range
    future: bool = False
    partial: bool = False       # the period is cut at the reference date (e.g. "this month")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def previous(self) -> Period:
        """The comparison period of equal kind immediately before this one."""
        if self.unit == "month":
            pe = self.start - timedelta(days=1)
            ps = pe.replace(day=1)
            return Period(ps, pe, f"{MONTH_NAMES[ps.month]} {ps.year}", "month")
        if self.unit == "year":
            y = self.start.year - 1
            return Period(date(y, 1, 1), date(y, 12, 31), f"{y} год", "year")
        n = self.days
        pe = self.start - timedelta(days=1)
        ps = pe - timedelta(days=n - 1)
        return Period(ps, pe, f"предыдущие {n} дн. ({ps:%d.%m.%Y}–{pe:%d.%m.%Y})", "days")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["start"], d["end"] = self.start.isoformat(), self.end.isoformat()
        return d

    @staticmethod
    def from_dict(d: dict | None) -> Period | None:
        if not d:
            return None
        return Period(date.fromisoformat(d["start"]), date.fromisoformat(d["end"]), d.get("label") or "", d.get("unit", "days"),
                      bool(d.get("future")), bool(d.get("partial")))


def rolling(ref: date, days: int, label: str | None = None, lagging: bool = False) -> Period:
    """Last ``days`` days ending at ``ref``. ``lagging``: ``ref`` is the last data date, which is before today."""
    days = max(1, min(days, MAX_SPAN_DAYS))
    start = ref - timedelta(days=days - 1)
    lab = label or f"последние {days} дн. ({start:%d.%m.%Y}–{ref:%d.%m.%Y})"
    if lagging:
        lab = f"последние {days} дн. данных ({start:%d.%m.%Y}–{ref:%d.%m.%Y})"
    return Period(start, ref, lab, "days")


def month_period(y: int, m: int, ref: date) -> Period:
    end = date(y, m, calendar.monthrange(y, m)[1])
    partial = end > ref
    return Period(date(y, m, 1), min(end, ref) if partial else end, f"{MONTH_NAMES[m]} {y}" + (f" (по {ref:%d.%m})" if partial else ""),
                  "month", partial=partial)


def _num(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    return _NUM_WORDS.get(s)


def _parse_date(s: str, ref: date) -> date | None:
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?", s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    year = (int(y) + 2000 if len(y) == 2 else int(y)) if y else ref.year
    try:
        return date(year, mo, d)
    except ValueError:
        return None


def _month_in(t: str) -> int | None:
    for pat, num in MONTHS.items():
        if re.search(rf"\b{pat}\w*", t):
            return num
    return None


class PeriodError(ValueError):
    pass


def extract(t: str, ref: date, anchor: date | None = None) -> Period | None:
    """Return a Period mentioned in normalised text ``t`` or None. Raises PeriodError for invalid dates.

    ``ref`` — operational today (calendar words: сегодня, этот месяц, ближайшие N дней). ``anchor`` — end of rolling
    windows («за последние 30 дней»): the last data date when imports lag behind today, so a window is never silently
    empty only because the latest workbook has not been loaded yet; the label then says so.
    """
    anchor = anchor or ref
    lag = anchor < ref
    # explicit range: "с 01.09.2026 по 30.09.2026" / "с 1 сентября по 15 октября"
    m = re.search(r"\bс\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)\s+(?:по|до)\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)", t)
    if m:
        a, b = _parse_date(m.group(1), ref), _parse_date(m.group(2), ref)
        if not a or not b:
            raise PeriodError("Не удалось разобрать даты периода")
        if b < a:
            raise PeriodError("Конец периода раньше начала")
        if (b - a).days > MAX_SPAN_DAYS:
            raise PeriodError("Период длиннее трёх лет — сузьте его")
        return Period(a, b, f"{a:%d.%m.%Y}–{b:%d.%m.%Y}", "range")
    m = re.search(r"\bс\s+(\d{1,2})\s+(\w+)\s+(?:по|до)\s+(\d{1,2})\s+(\w+)", t)
    if m and _month_in(m.group(2)) and _month_in(m.group(4)):
        try:
            a = date(ref.year, _month_in(m.group(2)), int(m.group(1)))
            b = date(ref.year, _month_in(m.group(4)), int(m.group(3)))
        except ValueError as e:
            raise PeriodError("Некорректная дата в периоде") from e
        if a > ref:
            a, b = a.replace(year=a.year - 1), b.replace(year=b.year - 1) if b > ref else b
        if b < a:
            raise PeriodError("Конец периода раньше начала")
        return Period(a, b, f"{a:%d.%m.%Y}–{b:%d.%m.%Y}", "range")
    m = re.search(r"\b(\d{1,2}[./]\d{1,2}[./]\d{2,4})\b", t)
    if m and re.search(r"\b(за|на)\s+" + re.escape(m.group(1)), t):
        d = _parse_date(m.group(1), ref)
        if not d:
            raise PeriodError("Некорректная дата")
        return Period(d, d, f"{d:%d.%m.%Y}", "day")

    # future windows (expected calvings, forecasts)
    m = re.search(r"(ближайш\w*|следующ\w*|в течени\w*|предстоящ\w*)\s+(\d+|\w+)\s+(дн|день|дня|недел|месяц|мес)", t)
    if m and _num(m.group(2)):
        n = _num(m.group(2)) * (7 if m.group(3).startswith("недел") else 30 if m.group(3).startswith("мес") else 1)
        n = min(n, 366)
        return Period(ref, ref + timedelta(days=n), f"ближайшие {n} дн. (до {ref + timedelta(days=n):%d.%m.%Y})", "days", future=True)
    if re.search(r"(на|в) следующ\w* недел|ближайш\w* недел", t):
        return Period(ref, ref + timedelta(days=7), f"ближайшие 7 дн. (до {ref + timedelta(days=7):%d.%m.%Y})", "week", future=True)
    if re.search(r"(в|на) следующ\w* месяц|ближайш\w* месяц", t):
        return Period(ref, ref + timedelta(days=30), f"ближайшие 30 дн. (до {ref + timedelta(days=30):%d.%m.%Y})", "days", future=True)

    if re.search(r"\bсегодня|на сегодня|за сегодня|сегодняшн", t):
        return Period(ref, ref, f"сегодня ({ref:%d.%m.%Y})", "day")
    if re.search(r"\bвчера|вчерашн", t):
        d = ref - timedelta(days=1)
        return Period(d, d, f"вчера ({d:%d.%m.%Y})", "day")

    # "за последние 14 дней", "за 2 недели", "за 3 месяца", "последние две недели"
    m = re.search(r"(?<!\d)(\d{1,3}|\b(?:" + "|".join(_NUM_WORDS) + r")\b)\s*(дн|день|дня|сут|недел|месяц|мес\b|мес\.|год|лет)", t)
    if m and _num(m.group(1)):
        n, u = _num(m.group(1)), m.group(2)
        days = n * (7 if u.startswith("недел") else 30 if u.startswith("мес") else 365 if u in ("год", "лет") else 1)
        if days > MAX_SPAN_DAYS:
            raise PeriodError("Период длиннее трёх лет — сузьте его")
        return rolling(anchor, days, lagging=lag)

    # calendar years
    m = re.search(r"\b(20\d{2})\b", t)
    if m:
        y = int(m.group(1))
        mo = _month_in(t)
        if mo:
            if date(y, mo, 1) > ref:
                raise PeriodError(f"{MONTH_NAMES[mo].capitalize()} {y} ещё не наступил")
            return month_period(y, mo, ref)
        if y > ref.year:
            raise PeriodError(f"{y} год ещё не наступил")
        if y < 2000:
            raise PeriodError("Слишком ранний год")
        end = min(date(y, 12, 31), ref)
        return Period(date(y, 1, 1), end, f"{y} год" + (f" (по {ref:%d.%m})" if end < date(y, 12, 31) else ""), "year",
                      partial=end < date(y, 12, 31))
    if re.search(r"(в )?(этом|текущем|нынешнем|сем) году|(эт|текущ|нынешн)\w* года?\b|с начала года|за этот год", t):
        return Period(date(ref.year, 1, 1), ref, f"{ref.year} год (по {ref:%d.%m})", "year", partial=True)
    if re.search(r"прошл\w* год|предыдущ\w* год|в прошлом году", t):
        y = ref.year - 1
        return Period(date(y, 1, 1), date(y, 12, 31), f"{y} год", "year")
    if re.search(r"(эт|текущ|нынешн)\w* месяц|с начала месяца", t):
        return month_period(ref.year, ref.month, ref)
    if re.search(r"прошл\w* месяц|предыдущ\w* месяц|в прошлом месяце|позапрошл", t):
        back = 2 if "позапрошл" in t else 1
        y, mo = ref.year, ref.month - back
        while mo <= 0:
            y, mo = y - 1, mo + 12
        return month_period(y, mo, ref)
    mo = _month_in(t)
    if mo and re.search(r"\b(в|за|на)\s+\w*(" + "|".join(MONTHS) + r")", t):
        y = ref.year if mo <= ref.month else ref.year - 1
        return month_period(y, mo, ref)
    if re.search(r"(эт\w*|текущ\w*) недел", t):
        start = ref - timedelta(days=ref.weekday())
        return Period(start, ref, f"текущая неделя ({start:%d.%m}–{ref:%d.%m.%Y})", "week", partial=True)
    if re.search(r"прошл\w* недел|предыдущ\w* недел", t):
        end = ref - timedelta(days=ref.weekday() + 1)
        start = end - timedelta(days=6)
        return Period(start, end, f"прошлая неделя ({start:%d.%m}–{end:%d.%m.%Y})", "week")
    if re.search(r"недел", t):
        return rolling(anchor, 7, None if lag else f"последние 7 дн. ({anchor - timedelta(days=6):%d.%m}–{anchor:%d.%m.%Y})", lagging=lag)
    if re.search(r"полгода|пол года|полугод", t):
        return rolling(anchor, 182, lagging=lag)
    if re.search(r"квартал", t):
        return rolling(anchor, 91, lagging=lag)
    if re.search(r"месяц", t):
        return rolling(anchor, 30, lagging=lag)
    if re.search(r"\bгод\b|за год|годов", t):
        return rolling(anchor, 365, lagging=lag)
    return None
