"""Generator of a clearly-labelled DEMO workbook.

The real case workbook («Кейс 1. Набор данных.xlsx») is not bundled with the repository.
To exercise the full ETL pipeline end-to-end, this module simulates a dairy herd's life
from March 2022 to October 2026 and writes it with the same sheet layout as the case
(Реестр, Осеменения, Отёлы, Контрольные дойки, Ветжурнал, Ветмероприятия, Перемещения,
Выбытие, Быки + Легенда). It deliberately injects the data-quality problems described in
the case brief (reused inventory numbers, malformed INZh, alias spellings, mixed date
formats, contradictory statuses, duplicates…) so the anomaly center has real work to do.

The data is synthetic. It must never be presented as real farm data.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

START = date(2022, 3, 1)
END = date(2026, 10, 31)
REUSED = ["1027", "1042", "1064", "1178", "2985"]

COW_NAMES = [
    "Зорька", "Ромашка", "Майка", "Ласточка", "Звёздочка", "Марта", "Белка", "Вишня", "Дымка", "Ночка",
    "Пеструшка", "Рябина", "Снежана", "Липа", "Галка", "Малинка", "Фиалка", "Ветка", "Нива", "Аружан",
    "Айгерим", "Жулдыз", "Сауле", "Мадина", "Лаура", "Дана", "Камила", "Гера", "Луна", "Ива", "Ассоль",
    "Буренка", "Ягодка", "Тучка", "Капля", "Нота", "Береза", "Мила", "Злата", "Весна", "Осень", "Роза",
]
BULLS = [
    ("KZ-HO-0418", "Арлан", "голштинская", "Казахстан"),
    ("KZ-HO-0522", "Қыран", "голштинская", "Казахстан"),
    ("KZ-HO-0377", "Батыр", "голштинская", "Казахстан"),
    ("KZ-BW-0114", "Тұлпар", "черно-пестрая", "Казахстан"),
    ("DE-HO-7731", "Мандарин", "голштинская", "Германия"),
    ("NL-HO-5520", "Деловой", "голштинская", "Нидерланды"),
    ("CA-HO-3318", "Атлант", "голштинская", "Канада"),
    ("RU-BW-2241", "Гранит", "черно-пестрая", "Россия"),
    ("KZ-SI-0091", "Самурай", "симментальская", "Казахстан"),
    ("US-HO-9045", "Джексон", "голштинская", "США"),
    ("KZ-HO-0603", "Ерке", "голштинская", "Казахстан"),
    ("DE-HO-8120", "Барон", "голштинская", "Германия"),
]
BREED_VARIANTS = {
    "HOL": ["голштинская", "Голштинская", "голшт.", "Голшт", "ГОЛШТИНСКАЯ"],
    "BW": ["Чёрно-пёстрая", "Черно-пестрая", "черно-пестр.", "ч/п", "Ч/П"],
    "SIM": ["Симментальская", "симм."],
}
GROUP_VARIANTS = {
    "Раздой": ["Раздой", "раздой", "Раздой "],
    "Новотельные": ["Новотельные", "новотел.", "Новотельная"],
    "Дойное 1": ["Дойное 1", "Дойн.1", "Дойная гр. 1", "дойное 1"],
    "Дойное 2": ["Дойное 2", "Дойн.2", "Дойная гр. 2"],
    "Сухостой": ["Сухостой", "Сухостойные", "сухост."],
    "Госпиталь": ["Госпиталь", "госпиталь", "Больничная"],
    "Профилакторий": ["Профилакторий", "профилакт."],
    "Телята до 3 мес.": ["Телята до 3 мес.", "Телята 0-3", "телята до 3 мес"],
    "Тёлки 3–6 мес.": ["Тёлки 3–6 мес.", "Телки 3-6 мес", "тёлки 3-6"],
    "Тёлки 6–12 мес.": ["Тёлки 6–12 мес.", "Телки 6-12 мес", "тёлки 6-12"],
    "Тёлки случного возраста": ["Тёлки случного возраста", "Телки случн. возраста", "Случной возраст"],
    "Нетели": ["Нетели", "нетели", "Нетель"],
}
TECHS = ["Ахметов Б.", "Иванова Н.", "Сейткали А."]
VETS = ["Жумабаев Е.К.", "Петренко О.В."]
STAFF = ["Кенжебаева Г.", "Смирнов Д.", "Ахметов Б."]
DISEASES = [
    # diagnosis, treatment, medication, dose, course, weight
    ("Клинический мастит", "Интрацистернально, 2 р/сут", "Мастиет форте", "1 шприц", 3, 30),
    ("Субклинический мастит", "Интрацистернально", "Нафпензал DC", "1 шприц", 3, 12),
    ("Эндометрит", "Внутриматочно", "Метрикюр", "19 г", 1, 14),
    ("Задержание последа", "Ручное отделение, антибиотикотерапия", "Окситетрациклин 20%", "1 мл/10 кг", 5, 8),
    ("Кетоз", "Пропиленгликоль per os, глюкоза в/в", "Пропиленгликоль", "300 мл", 5, 8),
    ("Хромота (пододерматит)", "Расчистка, обработка копыта", "Кобактан 2,5%", "2 мл/50 кг", 3, 14),
    ("Язва подошвы", "Расчистка, повязка", "Террамицин спрей", "наружно", 5, 6),
    ("Послеродовой парез", "Кальция борглюконат в/в", "Кальция борглюконат", "400 мл", 1, 4),
    ("Диспепсия", "Регидратация, пробиотик", "Энрофлон 5%", "1 мл/20 кг", 3, 6),
    ("Бронхопневмония", "Антибиотикотерапия", "Драксин", "1 мл/40 кг", 1, 5),
]


def _fmt_date(rng: random.Random, d: date | None):
    """Mixed-format date cells, as found in real farm spreadsheets."""
    if d is None:
        return None
    r = rng.random()
    if r < 0.62:
        return datetime(d.year, d.month, d.day)
    if r < 0.78:
        return d.strftime("%d.%m.%Y")
    if r < 0.88:
        return d.strftime("%d.%m.%y")
    if r < 0.95:
        return d.strftime("%d/%m/%Y")
    return (d - date(1899, 12, 30)).days  # Excel serial number stored as plain number


@dataclass
class Cow:
    inv: str
    inzh: str
    name: str
    sex: str
    breed: str
    birth: date
    mother_inv: str | None = None
    father: tuple | None = None
    origin: str = "собственное"
    country: str | None = None
    foreign_id: str | None = None
    arrival: date | None = None
    group: str = "Профилакторий"
    status: str = "В стаде"
    departed: date | None = None
    note: str | None = None
    parity: int = 0
    exit_by: date | None = None
    events: list = field(default_factory=list)


class HerdSim:
    def __init__(self, seed: int = 42):
        self.rng = random.Random(seed)
        self.animals: list[Cow] = []
        self.ins, self.calv, self.milk, self.vet, self.vev, self.mov, self.dep = [], [], [], [], [], [], []
        self.next_inv = 3001
        self.inzh_used: set[str] = set()
        self.reuse_free: dict[str, date] = {}  # reused inventory number -> date it became free

    # ------------------------------------------------------------ helpers
    def new_inzh(self) -> str:
        while True:
            v = f"KZT{self.rng.randint(100000000, 999999999)}"
            if v not in self.inzh_used:
                self.inzh_used.add(v)
                return v

    def new_inv(self, on: date) -> str:
        free = [n for n, f in self.reuse_free.items() if f + timedelta(days=30) < on]
        if free and self.rng.random() < 0.8:
            n = free[0]
            del self.reuse_free[n]
            return n
        v = str(self.next_inv)
        self.next_inv += 1
        return v

    def move(self, a: Cow, d: date, to: str, reason: str | None = None):
        if a.group == to or d > END or (a.departed and d >= a.departed) or (a.exit_by and d >= a.exit_by):
            return
        self.mov.append({"date": d, "inv": a.inv, "from": a.group, "to": to, "who": self.rng.choice(STAFF), "reason": reason})
        a.group = to

    def depart(self, a: Cow, d: date, kind: str, reason: str, dest: str | None = None, weight: float | None = None):
        if d > END or a.departed:
            return
        a.departed = d
        a.status = {"продажа": "Продана", "выбраковка": "Выбракована", "падёж": "Погибла"}[kind]
        self.dep.append({"date": d, "inv": a.inv, "inzh": a.inzh, "kind": kind, "reason": reason, "dest": dest, "weight": weight})
        if a.inv in REUSED:
            self.reuse_free[a.inv] = d

    # ------------------------------------------------------------ initial herd
    def initial_herd(self):
        rng = self.rng
        invs = [str(i) for i in range(1001, 1431)]
        for inv in REUSED[:4]:
            assert inv in invs
        for idx, inv in enumerate(invs):
            age_days = rng.randint(800, 2900) if idx < 300 else rng.randint(20, 760)
            birth = START - timedelta(days=age_days)
            breed = rng.choices(["HOL", "BW", "SIM"], [0.72, 0.24, 0.04])[0]
            purchased = rng.random() < 0.18
            a = Cow(inv=inv, inzh=self.new_inzh(), name=rng.choice(COW_NAMES), sex="Ж", breed=breed, birth=birth,
                    father=rng.choice(BULLS))
            if purchased:
                a.origin = rng.choice(["покупка", "импорт"])
                if a.origin == "импорт":
                    a.country = rng.choice(["Германия", "Нидерланды", "Канада"])
                    a.foreign_id = {"Германия": "DE", "Нидерланды": "NL", "Канада": "CA"}[a.country] + str(rng.randint(10**9, 10**10 - 1))
                else:
                    a.country = rng.choice(["Казахстан", "Россия"])
                a.arrival = birth + timedelta(days=rng.randint(300, max(301, age_days - 30)))
                if a.arrival >= START:
                    a.arrival = START - timedelta(days=rng.randint(10, 200))
                a.father = rng.choice(BULLS) if rng.random() < 0.6 else None
            else:
                a.country = "Казахстан"
            if idx < 300:
                a.parity = max(1, min(6, int((age_days - 700) / 380) + 1))
            self.animals.append(a)
        # inventory 2985: purchased heifer that will leave early; later reused by a newborn
        b = Cow(inv="2985", inzh=self.new_inzh(), name="Аружан", sex="Ж", breed="HOL", birth=START - timedelta(days=420),
                origin="покупка", country="Россия", arrival=START - timedelta(days=40), father=None)
        self.animals.append(b)
        # make sure the four reused numbers leave the herd early so they can be reassigned
        for a in self.animals:
            if a.inv in REUSED:
                a.events.append(("forced_exit", START + timedelta(days=rng.randint(60, 420))))
                a.exit_by = a.events[-1][1]

    # ------------------------------------------------------------ lifecycle simulation
    def lactation_curve(self, dim: int, parity: int) -> float:
        a, b, c = (17.0 if parity == 1 else 20.5), 0.22, 0.0032
        t = max(dim, 4)
        return a * t**b * math.exp(-c * t) * (0.94 if parity == 1 else 1.0)

    def simulate_female(self, a: Cow, cursor: date):
        rng = self.rng
        forced = next((d for (k, d) in a.events if k == "forced_exit"), None)

        def alive_until() -> date:
            return min(x for x in [forced, END + timedelta(days=1)] if x)

        # --- rearing phase
        if a.parity == 0:
            plan = [(20, "Телята до 3 мес."), (90, "Тёлки 3–6 мес."), (180, "Тёлки 6–12 мес."), (365, "Тёлки случного возраста")]
            a.group = "Профилакторий"
            for days, grp in plan:
                d = a.birth + timedelta(days=days)
                if d < cursor:
                    a.group = grp
                    continue
                if d >= alive_until():
                    break
                if days <= 90 and rng.random() < 0.015:
                    self.depart(a, d - timedelta(days=rng.randint(1, 15)), "падёж", rng.choice(["Диспепсия", "Бронхопневмония"]), None, None)
                    return
                self.move(a, d, grp, "Перевод по возрасту")
            # first service at ~14-16 months
            first = a.birth + timedelta(days=rng.randint(420, 500))
            cursor = max(cursor, first)
            if cursor >= alive_until():
                return self._finish(a, forced)
        # --- reproductive cycles
        last_calving = None
        if a.parity > 0:
            # cows already in milk on START: pick a recent calving date in the past
            last_calving = START - timedelta(days=rng.randint(5, 330))
            dim = (START - last_calving).days
            a.group = "Новотельные" if dim < 20 else "Раздой" if dim < 100 else "Дойное 1" if dim < 200 else "Дойное 2"
            if dim > 300:
                a.group = "Сухостой"
            cursor = last_calving + timedelta(days=rng.randint(55, 75))
            if cursor < START:
                cursor = START + timedelta(days=rng.randint(0, 40))
        while cursor < alive_until() and cursor <= END:
            # insemination attempts
            attempts, pregnant_on = 0, None
            while attempts < 6 and cursor < alive_until():
                attempts += 1
                bull = rng.choice(BULLS)
                sexed = a.parity == 0 and rng.random() < 0.5
                conceived = rng.random() < (0.55 if a.parity == 0 else 0.38)
                us_date = cursor + timedelta(days=rng.randint(30, 40))
                us = None
                if us_date <= END:
                    us = "стельная" if conceived else "яловая"
                self.ins.append({"date": cursor, "inv": a.inv, "bull": bull, "sexed": sexed, "tech": rng.choice(TECHS),
                                 "heat": rng.choice(["визуально", "педометр", "синхронизация", "визуально", "педометр"]),
                                 "us_date": us_date if us else None, "us": us, "attempt": attempts})
                if conceived:
                    pregnant_on = cursor
                    break
                cursor += timedelta(days=rng.choice([21, 21, 22, 42, 19, 23]))
            if a.parity == 0 and pregnant_on:
                self.move(a, pregnant_on + timedelta(days=rng.randint(35, 50)), "Нетели", "Подтверждена стельность")
            if not pregnant_on:
                # infertility -> culling
                d = cursor + timedelta(days=rng.randint(5, 30))
                if d < alive_until():
                    self.depart(a, d, "выбраковка", "Бесплодие", "Мясокомбинат «Петропавловск»", round(rng.uniform(420, 620)))
                return self._finish(a, forced)
            calving = pregnant_on + timedelta(days=rng.randint(272, 288))
            dry_off = calving - timedelta(days=rng.randint(50, 65))
            # milk tests during the current lactation (until dry-off)
            if last_calving:
                self._milk_tests(a, last_calving, min(dry_off, alive_until() - timedelta(days=1)))
            if dry_off < alive_until():
                self.move(a, dry_off, "Сухостой", "Запуск")
            if calving >= alive_until() or calving > END:
                return self._finish(a, forced)
            # calving
            a.parity += 1
            self._calving(a, calving, pregnant_on)
            last_calving = calving
            plan = [(calving, "Новотельные", "Отёл"),
                    (calving + timedelta(days=rng.randint(14, 21)), "Раздой", "Плановый перевод"),
                    (calving + timedelta(days=rng.randint(95, 110)), "Дойное 1", "Плановый перевод"),
                    (calving + timedelta(days=rng.randint(195, 215)), "Дойное 2", "Плановый перевод")]
            # decide on exit after this lactation before generating treatments
            exit_plan = None
            r = rng.random()
            if r < 0.07 * a.parity:
                d = calving + timedelta(days=rng.randint(120, 300))
                exit_plan = (d, rng.choice(["выбраковка", "выбраковка", "продажа"]),
                             rng.choice(["Низкая продуктивность", "Хронический мастит", "Болезни конечностей", "Возраст", "Продажа на племя"]),
                             rng.choice(["Мясокомбинат «Петропавловск»", "ТОО «Агро-Есиль»", "КХ «Береке»"]), round(rng.uniform(450, 680)))
            elif r < 0.07 * a.parity + 0.018:
                d = calving + timedelta(days=rng.randint(1, 200))
                exit_plan = (d, "падёж", rng.choice(["Послеродовой парез", "Травма", "Острая тимпания"]), None, None)
            if exit_plan:
                a.exit_by = min(x for x in [a.exit_by, exit_plan[0]] if x)
            limit = min(x for x in [exit_plan[0] if exit_plan else None, calving + timedelta(days=250), alive_until() - timedelta(days=1)] if x)
            episodes = self._vet_lactation(a, calving, limit)
            self._apply_moves(a, plan, episodes)
            if exit_plan and exit_plan[0] < alive_until():
                self._milk_tests(a, calving, exit_plan[0])
                self.depart(a, *exit_plan)
                return
            cursor = calving + timedelta(days=rng.randint(50, 80))
        if last_calving:
            self._milk_tests(a, last_calving, min(END, alive_until() - timedelta(days=1), last_calving + timedelta(days=330)))
        return self._finish(a, forced)

    def _finish(self, a: Cow, forced: date | None):
        if forced and not a.departed and forced <= END:
            self.depart(a, forced, self.rng.choice(["продажа", "выбраковка"]), "Реализация", "ТОО «Агро-Есиль»", round(self.rng.uniform(380, 600)))

    def _milk_tests(self, a: Cow, calving: date, until: date):
        rng = self.rng
        d = date(calving.year, calving.month, 1)
        mastitis_bias = rng.random() < 0.12
        while d <= until and d <= END:
            test_day = d + timedelta(days=rng.randint(8, 14))
            if calving + timedelta(days=5) <= test_day <= until and test_day >= START:
                dim = (test_day - calving).days
                milk = self.lactation_curve(dim, a.parity) * rng.uniform(0.85, 1.15)
                fat = rng.gauss(3.75 + dim / 1500, 0.22)
                prot = rng.gauss(3.15 + dim / 2500, 0.12)
                scc = rng.lognormvariate(math.log(140 if not mastitis_bias else 320), 0.65)
                rec = {"date": test_day, "inv": a.inv, "milk": round(milk, 1), "fat": round(fat, 2), "prot": round(prot, 2),
                       "scc": int(scc), "lact": a.parity}
                if rng.random() < 0.0012:
                    rec["milk"] = round(milk * 10, 1)  # misplaced decimal separator
                if rng.random() < 0.0008:
                    rec["fat"] = round(fat * 10, 1)
                if rng.random() < 0.01:
                    rec["prot"] = None
                if rng.random() < 0.002:
                    rec["lact"] = a.parity + 1  # inconsistent lactation reference
                self.milk.append(rec)
            m = d.month + 1
            d = date(d.year + (m > 12), (m - 1) % 12 + 1, 1)

    def _calving(self, a: Cow, d: date, conceived: date):
        rng = self.rng
        twins = rng.random() < 0.03
        course = rng.choices(["лёгкий", "с помощью", "тяжёлый", "кесарево"], [0.78, 0.15, 0.06, 0.01])[0]
        compl = None
        if course in ("тяжёлый", "кесарево") or rng.random() < 0.05:
            compl = rng.choice(["Задержание последа", "Неправильное положение плода", "Крупный плод", "Разрыв промежности"])
        n = 2 if twins else 1
        for i in range(n):
            sex = rng.choice(["M", "F"])
            alive = rng.random() > (0.05 if not twins else 0.12)
            w = round(rng.uniform(32, 46) * (0.82 if twins else 1.0), 1)
            calf_inv = None
            if alive and sex == "F":
                calf = Cow(inv=self.new_inv(d), inzh=self.new_inzh(), name=rng.choice(COW_NAMES), sex="Ж", breed=a.breed if rng.random() < 0.8 else "HOL",
                           birth=d, mother_inv=a.inv, father=None)
                bull = next((x["bull"] for x in reversed(self.ins) if x["inv"] == a.inv and x["date"] == conceived), None)
                calf.father = bull
                calf_inv = calf.inv
                self.animals.append(calf)
                calf.events.append(("born", d))
            elif alive and sex == "M":
                calf_inv = self.new_inv(d) if rng.random() < 0.6 else None
                if calf_inv:
                    bull = Cow(inv=calf_inv, inzh=self.new_inzh(), name=rng.choice(["Буян", "Борька", "Гром", "Марс"]), sex="М",
                               breed=a.breed, birth=d, mother_inv=a.inv)
                    bull.father = next((x["bull"] for x in reversed(self.ins) if x["inv"] == a.inv and x["date"] == conceived), None)
                    self.animals.append(bull)
                    sell = d + timedelta(days=rng.randint(10, 35))
                    if sell <= END:
                        self.depart(bull, sell, "продажа", "Реализация бычков на доращивание", "КХ «Береке»", round(rng.uniform(45, 70)))
                    else:
                        bull.group = "Профилакторий"
            outcome = {"M": rng.choice(["б", "бычок", "Бычок"]), "F": rng.choice(["т", "тёлочка", "телочка", "Т"])}[sex]
            if not alive:
                outcome += " (мертв.)"
            self.calv.append({"date": d, "inv": a.inv, "lact": a.parity, "course": course, "calf": outcome,
                              "w": w if alive or rng.random() < 0.5 else None, "calf_inv": calf_inv,
                              "note": ("Двойня" if twins else None) if not compl else compl})

    def _vet_lactation(self, a: Cow, calving: date, limit: date) -> list[tuple[date, date, str]]:
        rng = self.rng
        episodes: list[tuple[date, date, str]] = []
        for dz in DISEASES[:8]:
            if rng.random() < dz[5] / 100 * 1.6:
                if dz[0] in ("Задержание последа", "Послеродовой парез"):
                    d = calving + timedelta(days=rng.randint(0, 2))
                elif dz[0] in ("Эндометрит", "Кетоз"):
                    d = calving + timedelta(days=rng.randint(7, 35))
                else:
                    d = calving + timedelta(days=rng.randint(10, 240))
                if d > END or d > limit:
                    continue
                med = dz[2]
                if med and rng.random() < 0.03:
                    med = ""  # missing medication info
                self.vet.append({"date": d, "inv": a.inv, "dx": dz[0] if rng.random() > 0.015 else None, "tx": dz[1], "med": med,
                                 "dose": dz[3], "course": dz[4] if rng.random() > 0.1 else None, "vet": rng.choice(VETS),
                                 "outcome": rng.choice(["Выздоровление", "Выздоровление", "Выздоровление", "Улучшение", "Хронический процесс"]),
                                 "note": None})
                if dz[0] in ("Клинический мастит", "Задержание последа", "Послеродовой парез", "Кетоз") and rng.random() < 0.7:
                    end = d + timedelta(days=(dz[4] or 3) + rng.randint(1, 4))
                    if end < limit and all(end < s0 or d > e0 for s0, e0, _ in episodes):
                        episodes.append((d, end, dz[0]))
        return sorted(episodes)

    def _apply_moves(self, a: Cow, plan, episodes):
        """Emit a chronologically consistent chain of planned transfers and hospital stays."""
        def base(d: date) -> str:
            g = plan[0][1]
            for when, grp, _ in plan:
                if when <= d:
                    g = grp
            return g

        items = []
        for when, grp, why in plan:
            if not any(s0 <= when <= e0 for s0, e0, _ in episodes):
                items.append((when, 1, grp, why))
        for s0, e0, dx in episodes:
            items.append((s0, 0, "Госпиталь", f"Лечение: {dx.lower()}"))
            items.append((e0, 2, base(e0), "Выздоровление"))
        for when, _, grp, why in sorted(items, key=lambda x: (x[0], x[1])):
            self.move(a, when, grp, why)

    def simulate(self):
        self.initial_herd()
        i = 0
        while i < len(self.animals):
            a = self.animals[i]
            i += 1
            if a.sex != "Ж":
                continue
            start = max(START, a.birth)
            self.simulate_female(a, start)
        self._herd_events()

    def _herd_events(self):
        rng = self.rng
        d = START
        while d <= END:
            for (title, kind, product, groups) in [
                ("Вакцинация против ящура", "вакцинация", "Вакцина ящурная инактивированная", ["Дойное 1", "Дойное 2", "Раздой", "Сухостой", "Нетели"]),
                ("Вакцинация против сибирской язвы", "вакцинация", "Вакцина штамм 55-ВНИИВВиМ", ["Тёлки 6–12 мес.", "Тёлки случного возраста"]),
                ("Туберкулинизация", "исследование", "ППД-туберкулин", ["Дойное 1", "Дойное 2"]),
                ("Исследование крови на лейкоз", "исследование", "", ["Дойное 1", "Дойное 2", "Нетели"]),
                ("Дегельминтизация", "обработка", "Альбендазол 10%", ["Тёлки 3–6 мес.", "Тёлки 6–12 мес."]),
                ("Плановая расчистка копыт", "обработка", "", ["Дойное 1", "Дойное 2"]),
                ("Вакцинация против лептоспироза", "вакцинация", "Вакцина поливалентная ВГНКИ", ["Нетели", "Сухостой"]),
            ]:
                if rng.random() < 0.5:
                    for g in groups:
                        ev = d + timedelta(days=rng.randint(0, 25))
                        if ev <= END:
                            self.vev.append({"date": ev, "title": title, "kind": kind, "product": product, "group": g, "inv": None,
                                             "count": rng.randint(25, 120), "who": rng.choice(VETS), "note": None})
            d = date(d.year + (d.month + 3 > 12), (d.month + 2) % 12 + 1, 1)
        # a few individual vaccinations
        for a in rng.sample(self.animals, 40):
            ev = max(a.birth, START) + timedelta(days=rng.randint(20, 400))
            if ev <= END and (not a.departed or ev < a.departed):
                self.vev.append({"date": ev, "title": "Вакцинация против пастереллёза", "kind": "вакцинация", "product": "Пастормин",
                                 "group": None, "inv": a.inv, "count": 1, "who": rng.choice(VETS), "note": "индивидуально"})

    # ------------------------------------------------------------ dirty-data injection + output
    def write(self, path: Path):
        rng = self.rng
        wb = Workbook()
        bold = Font(bold=True)
        head_fill = PatternFill("solid", fgColor="E8EFE6")

        def sheet(title, headers, rows):
            ws = wb.create_sheet(title)
            ws.append(headers)
            for c in ws[1]:
                c.font = bold
                c.fill = head_fill
            for r in rows:
                ws.append(r)
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = max(12, min(34, len(str(col[0].value)) + 6))
            return ws

        wb.remove(wb.active)
        # ---------- Реестр
        reg_rows = []
        dup_inzh_pairs = rng.sample([a for a in self.animals if a.sex == "Ж"], 4)
        for a in self.animals:
            if a.departed is None and a.status == "В стаде":
                pass
            inzh = a.inzh
            r = rng.random()
            if r < 0.03:
                inzh = f"{inzh[:2]} {inzh[2:4]} {inzh[4:]}"  # embedded spaces: "KZ T1 98581599"
            elif r < 0.05:
                inzh = inzh.lower()
            elif r < 0.07:
                inzh = inzh[2:]  # missing KZ prefix: "T126346630"
            elif r < 0.085:
                inzh = inzh[: rng.randint(7, 10)]  # truncated
            elif r < 0.10:
                inzh = None
            note = a.note
            if rng.random() < 0.02:
                note = "проверить ИНЖ"
            elif rng.random() < 0.01:
                note = "проверить дату рождения"
            status = a.status
            group = rng.choice(GROUP_VARIANTS[a.group]) if not a.departed else None
            reg_rows.append([
                a.inv if rng.random() > 0.15 else int(a.inv), inzh, a.name, rng.choice(["Ж", "ж", "корова"] if a.sex == "Ж" else ["М", "м", "бычок"]),
                rng.choice(BREED_VARIANTS[a.breed]), _fmt_date(rng, a.birth), a.mother_inv,
                self._bull_cell(a.father) if a.father else None,
                a.origin, a.country, a.foreign_id, _fmt_date(rng, a.arrival), group, status, note,
            ])
        # contradictory statuses (status says in herd, departure exists) and the reverse
        departed_idx = [i for i, a in enumerate(self.animals) if a.departed]
        for i in rng.sample(departed_idx, 6):
            reg_rows[i][13] = "В стаде"
            reg_rows[i][12] = "Дойное 2"
        active_idx = [i for i, a in enumerate(self.animals) if not a.departed and a.sex == "Ж" and a.parity > 0]
        for i in rng.sample(active_idx, 4):
            reg_rows[i][13] = rng.choice(["Продана", "выбыла"])
        # duplicate INZh between two different animals (typo copy) + exact duplicate rows
        for a, b in [(dup_inzh_pairs[0], dup_inzh_pairs[1]), (dup_inzh_pairs[2], dup_inzh_pairs[3])]:
            ib = self.animals.index(b)
            reg_rows[ib][1] = a.inzh
            reg_rows[ib][14] = "проверить: совпадает ИНЖ"
        for i in rng.sample(range(len(reg_rows)), 3):
            reg_rows.append(list(reg_rows[i]))
        # registry status variants
        for row in reg_rows:
            if row[13] == "В стаде" and rng.random() < 0.08:
                row[13] = rng.choice(["в стаде", "В СТАДЕ"])
            if row[13] == "Погибла" and rng.random() < 0.3:
                row[13] = "Пала"
        sheet("Реестр", ["Инв. №", "ИНЖ", "Кличка", "Пол", "Порода", "Дата рождения", "Мать (инв. №)", "Отец (бык)", "Происхождение",
                         "Страна происхождения", "Иностранный номер", "Дата поступления", "Технологическая группа", "Статус", "Примечание"], reg_rows)
        # ---------- Осеменения
        ins_rows = []
        for x in self.ins:
            res = x["us"]
            if res and rng.random() < 0.04:
                res = None  # missing ultrasound result
            ins_rows.append([_fmt_date(rng, x["date"]), x["inv"], self._bull_cell(x["bull"]),
                             "сексированное" if x["sexed"] else rng.choice(["обычное", "конвенц."]), x["tech"], x["heat"],
                             _fmt_date(rng, x["us_date"]), {"стельная": rng.choice(["стельная", "Стельная", "+"]), "яловая": rng.choice(["яловая", "не стельная", "-"])}.get(res, None) if res else None,
                             None])
        ins_rows += [[_fmt_date(rng, date(2024, 5, 14)), "9999", "Арлан", "обычное", TECHS[0], "визуально", None, None, "номер не найден"],
                     [_fmt_date(rng, date(2025, 2, 3)), "1500x", "Неизвестный", "обычное", TECHS[1], "визуально", None, None, None]]
        ins_rows += [list(r) for r in rng.sample(ins_rows, 5)]
        sheet("Осеменения", ["Дата осеменения", "Инв. №", "Бык", "Тип семени", "Осеменатор", "Выявление охоты", "Дата УЗИ", "Результат УЗИ", "Примечание"], ins_rows)
        # ---------- Отёлы
        calv_rows = [[_fmt_date(rng, x["date"]), x["inv"], x["lact"], x["course"], x["calf"], x["w"], x["calf_inv"], x["note"]] for x in self.calv]
        sheet("Отёлы", ["Дата отёла", "Инв. №", "№ лактации", "Ход отёла", "Приплод", "Вес телёнка, кг", "Инв. № телёнка", "Примечание"], calv_rows)
        # ---------- Контрольные дойки
        milk_rows = [[_fmt_date(rng, x["date"]) if rng.random() < 0.3 else datetime(x["date"].year, x["date"].month, x["date"].day), x["inv"],
                      x["milk"], x["fat"], x["prot"], x["scc"], x["lact"]] for x in self.milk]
        sheet("Контрольные дойки", ["Дата контроля", "Инв. №", "Удой, кг", "Жир, %", "Белок, %", "СОМК, тыс./мл", "Лактация"], milk_rows)
        # ---------- Ветжурнал
        vet_rows = [[_fmt_date(rng, x["date"]), x["inv"], x["dx"], x["tx"], x["med"] or None, x["dose"] or None, x["course"], x["vet"], x["outcome"], x["note"]] for x in self.vet]
        # treatment recorded after departure (lifecycle contradiction)
        for a in rng.sample([a for a in self.animals if a.departed and a.sex == "Ж"], 3):
            vet_rows.append([_fmt_date(rng, a.departed + timedelta(days=rng.randint(5, 40))), a.inv, "Хромота (пододерматит)", "Расчистка", "Кобактан 2,5%", "2 мл/50 кг", 3, VETS[0], "Выздоровление", None])
        sheet("Ветжурнал", ["Дата", "Инв. №", "Диагноз", "Лечение", "Препарат", "Доза", "Курс, дн.", "Ветврач", "Исход", "Примечание"], vet_rows)
        # ---------- Ветмероприятия
        vev_rows = [[_fmt_date(rng, x["date"]), x["title"], x["kind"], x["product"] or None, rng.choice(GROUP_VARIANTS[x["group"]]) if x["group"] else None,
                     x["inv"], x["count"], x["who"], x["note"]] for x in self.vev]
        sheet("Ветмероприятия", ["Дата", "Мероприятие", "Вид", "Препарат", "Группа", "Инв. №", "Кол-во голов", "Ответственный", "Примечание"], vev_rows)
        # ---------- Перемещения
        mov_rows = [[_fmt_date(rng, x["date"]), x["inv"], rng.choice(GROUP_VARIANTS.get(x["from"], [x["from"]])), rng.choice(GROUP_VARIANTS.get(x["to"], [x["to"]])), x["who"], x["reason"]] for x in self.mov]
        sheet("Перемещения", ["Дата", "Инв. №", "Из группы", "В группу", "Ответственный", "Причина"], mov_rows)
        # ---------- Выбытие
        dep_rows = [[_fmt_date(rng, x["date"]), x["inv"], x["inzh"] if rng.random() > 0.1 else None,
                     {"продажа": rng.choice(["продажа", "Продажа", "реализация"]), "выбраковка": rng.choice(["выбраковка", "Выбраковка", "брак"]), "падёж": rng.choice(["падёж", "Падеж", "гибель"])}[x["kind"]],
                     x["reason"], x["dest"], x["weight"]] for x in self.dep]
        sheet("Выбытие", ["Дата выбытия", "Инв. №", "ИНЖ", "Вид выбытия", "Причина", "Покупатель / место", "Живая масса, кг"], dep_rows)
        # ---------- Быки
        bull_rows = [[code, name, breed, country, None] for code, name, breed, country in BULLS]
        bull_rows.append(["KZ-HO-0418", "АРЛАН", "голшт.", "Казахстан", "дубль записи"])
        sheet("Быки", ["Код", "Кличка", "Порода", "Страна", "Примечание"], bull_rows)
        # ---------- Легенда
        ws = wb.create_sheet("Легенда", 0)
        ws.append(["ДЕМОНСТРАЦИОННЫЙ НАБОР ДАННЫХ LactoCore — синтетические данные, не являются реальными данными фермы"])
        ws["A1"].font = Font(bold=True, color="B42318")
        ws.append([])
        ws.append(["Лист", "Содержание"])
        for t, d in [("Реестр", "Реестр поголовья: идентификация, происхождение, группа, статус"),
                     ("Осеменения", "Осеменения и результаты УЗИ-диагностики стельности"),
                     ("Отёлы", "Отёлы и приплод (б — бычок, т — тёлочка). Двойня — две строки"),
                     ("Контрольные дойки", "Ежемесячный контроль продуктивности: удой, жир, белок, СОМК"),
                     ("Ветжурнал", "Заболевания и лечение"), ("Ветмероприятия", "Плановые и массовые ветеринарные мероприятия"),
                     ("Перемещения", "Переводы между технологическими группами"), ("Выбытие", "Продажа, выбраковка, падёж"),
                     ("Быки", "Справочник быков-производителей")]:
            ws.append([t, d])
        ws.column_dimensions["A"].width = 24
        ws.column_dimensions["B"].width = 90
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)

    def _bull_cell(self, bull: tuple) -> str:
        code, name, *_ = bull
        r = self.rng.random()
        if r < 0.35:
            return name
        if r < 0.6:
            return code
        if r < 0.9:
            return f"{name} ({code})"
        return name.upper()


def generate_demo_workbook(path: Path, seed: int = 42) -> Path:
    sim = HerdSim(seed)
    sim.simulate()
    sim.write(path)
    return path


if __name__ == "__main__":  # pragma: no cover
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/demo/Кейс 1. Набор данных (DEMO).xlsx")
    generate_demo_workbook(out)
    print(out)
