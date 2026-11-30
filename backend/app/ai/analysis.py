"""ML-backed skills and composite, evidence-based farm analyses.

Every claim added here carries an ``Evidence`` item (metric, value, period, sample size, basis,
source). Causal language is avoided on purpose: co-occurring changes are reported as such.
"""
from __future__ import annotations

from datetime import date, timedelta

from app.ai import ml_adapter
from app.ai.datasets import DATASETS, VET_CATEGORIES
from app.ai.query_plan import Filter, QueryPlan
from app.ai.response_composer import Evidence, Reply, change_pct, change_phrase, count_phrase, delta_phrase, metric_card, table
from app.ai.skills import Env, Forbidden, Frame, _d, catalog, need, period_or, pp, resolve_animal, run, scope_label, subject_of
from app.ai.temporal import rolling
from app.ai.text import fmt_num, fmt_pct
from app.core.permissions import P

ML_CAVEAT = "Результаты ML — оценки модели для приоритизации проверок, а не установленные факты и не диагнозы."


def _ids(f: Frame) -> list[int] | None:
    return f.subject["ids"] if f.subject and f.subject.get("ids") is not None else None


def _model_card(st: ml_adapter.ModelState) -> dict:
    return st.meta()


def _ml_unavailable(env: Env, r: Reply, st: ml_adapter.ModelState) -> None:
    r.plans.append({"ml_adapter": "model_states", "model": st.name, "state": st.state})
    r.status = "no_model"
    r.basis = "ml"
    r.headline = st.explain_state()
    r.models.append(_model_card(st))
    r.links.append({"label": "ML-платформа", "href": "/ml"})


# ------------------------------------------------------------------------------------------------ ML skills

def h_ml_risk(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ML_READ, "результаты ML-моделей")
    st = env.states()["udder_risk"]
    if not st.usable:
        _ml_unavailable(env, r, st)
        r.findings.append("Вместо модели могу показать проверенный показатель без ML: коров с повышенным СОМК в последней контрольной "
                          "дойке (это правило по данным, а не прогноз).")
        if env.user.has(P.MILK_READ):
            res = catalog(env, r, "high_scc", {"threshold": env.qctx.scc_threshold}, as_main=False)
            rows = res.get("rows") or []
            if res.get("status") == "ok":
                r.findings.append(f"По правилу «СОМК > {env.qctx.scc_threshold} тыс./мл в последнем контроле» таких коров — {len(rows)}.")
                r.tables.append(table("Повышенный СОМК (правило, не ML)", res.get("columns") or [], rows, len(rows), res.get("truncated"), "rule"))
                r.evidence.append(Evidence("Коров с СОМК выше порога", str(len(rows)), "rule", "последний контроль", source="milk_measurements"))
                r.subject = {"ids": [x["animal_id"] for x in rows if "animal_id" in x], "label": "коровы с высоким СОМК"}
        r.followups += ["Какие прогнозы доступны сейчас?", "Покажи коров с высоким СОМК"]
        return
    rows, total = ml_adapter.risk_rows(env.db, st, min(f.limit or 20, 100), _ids(f))
    r.plans.append({"ml_adapter": "risk_rows", "model": st.name, "version": st.deployed.version, "subject": len(_ids(f) or []) or None})
    r.basis = "ml"
    r.models.append(_model_card(st))
    scope = scope_label(f)
    r.headline = (f"Модель «{st.title}» (версия {st.deployed.version}) отметила для осмотра вымени **{count_phrase(total, 'корову', 'коровы', 'коров')}**"
                  + (f" ({scope})" if scope else "") + f"; прогнозы рассчитаны по контролю на {_d(st.predictions_as_of.isoformat() if st.predictions_as_of else None)}.")
    if rows:
        r.findings.append(f"Наибольший индекс — {fmt_num(rows[0]['score'], 3)} (инв. № {rows[0]['inventory_number']}).")
        r.tables.append(table("Сигналы модели риска (выше порога)", [{"key": "inventory_number", "label": "Инв. №"}, {"key": "name", "label": "Кличка"},
                                                                    {"key": "as_of", "label": "Контроль", "type": "date"},
                                                                    {"key": "score", "label": "Индекс риска"}], rows, total, total > len(rows), "ml"))
    r.caveats += [ML_CAVEAT, "Индекс ранжирует коров для осмотра; это не вероятность мастита."]
    if st.stale:
        r.caveats.append("Прогнозы устарели относительно последних данных — запустите пересчёт на ML-платформе.")
    r.evidence.append(Evidence("Коров выше порога модели риска", str(total), "ml", r.period_label, source=f"ml_predictions (v{st.deployed.version})"))
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "коровы с сигналом модели риска"} if rows else None
    r.methodology = f"Сохранённые результаты развёрнутой версии модели; {ml_adapter.MODEL_PURPOSE['udder_risk']}."
    r.links.append({"label": "ML-платформа", "href": "/ml"})
    r.tables_used.update(["ml_predictions", "ml_models", "animals"])
    r.followups += ["Почему модель считает эту корову рискованной?", "Сколько из них на лечении?"]


def h_ml_forecast(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ML_READ, "результаты ML-моделей")
    st = env.states()["yield_forecast"]
    if not st.usable:
        _ml_unavailable(env, r, st)
        r.findings.append("Без модели могу показать фактическую динамику удоя (это не прогноз).")
        r.followups += ["Покажи динамику удоя за полгода"]
        return
    s = ml_adapter.forecast_summary(env.db, st, _ids(f))
    r.plans.append({"ml_adapter": "forecast_summary+forecast_rows", "model": st.name, "version": st.deployed.version})
    rows = ml_adapter.forecast_rows(env.db, st, min(f.limit or 15, 100), _ids(f))
    r.basis = "ml"
    r.models.append(_model_card(st))
    if not s["animals"]:
        r.status = "no_data"
        r.headline = "Для выбранных животных нет сохранённых прогнозов текущей версии модели."
        return
    r.headline = (f"Модель «{st.title}» (v{st.deployed.version}) прогнозирует для {count_phrase(s['animals'], 'коровы', 'коров', 'коров')} "
                  f"средний удой на следующей контрольной дойке **{fmt_num(s['avg_forecast'])} кг** против {fmt_num(s['avg_last'])} кг "
                  f"в последнем контроле ({delta_phrase(s['avg_forecast'], s['avg_last'], 'кг')}).")
    r.findings.append(f"Даты следующего контроля в прогнозах: {_d(s['target_from'])} – {_d(s['target_to'])}. Снижение более чем на 10% ожидается у "
                      f"{count_phrase(s['expected_drop_10pct'], 'коровы', 'коров', 'коров')}.")
    if f.period and f.period.future:
        r.caveats.append(f"Вы спросили о периоде «{f.period.label}», но модель прогнозирует удой каждой коровы на её следующую контрольную дойку, "
                         "а не суммарный надой фермы за неделю или месяц. Пересчитывать прогноз на другой горизонт я не буду — модель этого не поддерживает.")
    if not s["with_interval"]:
        r.caveats.append("Интервал P10–P90 не показывается: он не прошёл проверку покрытия на тестовом периоде.")
    r.caveats.append(ML_CAVEAT)
    r.metrics += [metric_card("Прогноз (среднее)", s["avg_forecast"], "кг", 1, s["avg_last"], basis="ml", higher_is_better=True),
                  metric_card("Ожидаемое снижение > 10%", s["expected_drop_10pct"], "коров", 0, basis="ml")]
    met = (st.meta().get("metrics") or {})
    if met.get("mae") is not None:
        r.findings.append(f"Качество модели на тесте: MAE {fmt_num(met['mae'], 2)} кг" + (f", R² {fmt_num(met.get('r2'), 2)}" if met.get("r2") is not None else "") + ".")
    r.tables.append(table("Наибольшее ожидаемое снижение", [{"key": "inventory_number", "label": "Инв. №"}, {"key": "name", "label": "Кличка"},
                                                           {"key": "last_milk", "label": "Удой, кг"}, {"key": "forecast", "label": "Прогноз, кг"},
                                                           {"key": "change", "label": "Изменение, кг"}, {"key": "p10", "label": "P10"}, {"key": "p90", "label": "P90"},
                                                           {"key": "target_date", "label": "На дату", "type": "date"}], rows, s["animals"], True, "ml"))
    r.evidence.append(Evidence("Средний прогноз на следующий контроль", f"{fmt_num(s['avg_forecast'])} кг", "ml", None, s["animals"],
                               f"ml_predictions (v{st.deployed.version})", f"{fmt_num(s['avg_last'])} кг в последнем контроле"))
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "коровы с ожидаемым снижением удоя"}
    r.methodology = f"Сохранённые прогнозы развёрнутой версии; {ml_adapter.MODEL_PURPOSE['yield_forecast']}."
    r.links.append({"label": "ML-платформа", "href": "/ml"})
    r.tables_used.update(["ml_predictions", "ml_models", "animals"])
    r.followups += ["Почему модель так считает для первой коровы?"]


def h_ml_anomalies(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ML_READ, "результаты ML-моделей")
    st = env.states()["milk_anomaly"]
    if not st.usable:
        _ml_unavailable(env, r, st)
        r.findings.append("Без модели можно посмотреть правило «падение удоя к предыдущему контролю» — это не ML.")
        r.followups += ["Покажи коров с падением удоя"]
        return
    rows, total = ml_adapter.anomaly_rows(env.db, st, min(f.limit or 20, 100), _ids(f))
    r.plans.append({"ml_adapter": "anomaly_rows", "model": st.name, "version": st.deployed.version})
    r.basis = "ml"
    r.models.append(_model_card(st))
    if not total:
        r.headline = f"Открытых находок модели аномалий (v{st.deployed.version}) нет — необычных контрольных доек среди животных в стаде не отмечено."
    else:
        r.headline = (f"Модель аномалий (v{st.deployed.version}) отметила **{count_phrase(total, 'необычную контрольную дойку', 'необычные контрольные дойки', 'необычных контрольных доек')}**"
                      f", ожидающих проверки. Наиболее выраженная — инв. № {rows[0]['inventory_number']} (оценка {fmt_num(rows[0]['score'], 3)}).")
        r.tables.append(table("Находки модели аномалий", [{"key": "inventory_number", "label": "Инв. №"}, {"key": "name", "label": "Кличка"},
                                                         {"key": "detected", "label": "Обнаружено", "type": "date"}, {"key": "score", "label": "Оценка"},
                                                         {"key": "status", "label": "Статус"}, {"key": "description", "label": "Описание"}], rows, total,
                              total > len(rows), "ml"))
    r.caveats += [ML_CAVEAT, "Оценка аномальности — не вероятность; находка означает «стоит проверить запись и животное»."]
    r.evidence.append(Evidence("Открытых ML-находок", str(total), "ml", source=f"anomaly_records (модель v{st.deployed.version})"))
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "животные с ML-аномалиями"} if rows else None
    r.methodology = f"Открытые находки текущей версии модели; {ml_adapter.MODEL_PURPOSE['milk_anomaly']}."
    r.links += [{"label": "Центр качества (ML)", "href": "/quality?category=ml"}]
    r.tables_used.update(["anomaly_records", "ml_models", "animals"])
    r.followups += ["Объясни результат модели для первой коровы"]


def h_ml_explain(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ML_READ, "результаты ML-моделей")
    a_ref = resolve_animal(env, f, r)
    if r.status == "clarify":
        return
    if not a_ref and f.subject and f.subject.get("ids") and len(f.subject["ids"]) >= 1:
        from app.models import Animal

        a = env.db.get(Animal, f.subject["ids"][0])
        a_ref = {"id": a.id, "label": f"инв. № {a.inventory_number}" + (f", «{a.name}»" if a.name else "")}
        r.caveats.append(f"Взято первое животное из предыдущего ответа: {a_ref['label']}.")
    if not a_ref:
        r.status = "clarify"
        r.headline = "Для какого животного объяснить результат модели? Укажите инвентарный номер или ИНЖ."
        return
    preds = ml_adapter.explain_animal(env.db, env.states(), a_ref["id"])
    r.plans.append({"ml_adapter": "explain_animal", "animal_id": a_ref["id"]})
    r.animal = a_ref
    r.basis = "ml"
    states = env.states()
    r.models += [states[p["model"]].meta() for p in preds]
    if not preds:
        missing = [s.explain_state() for s in states.values() if not s.usable]
        r.status = "no_data"
        r.headline = (f"Для животного {a_ref['label']} нет сохранённых результатов развёрнутых моделей (например, нет контрольной дойки "
                      "за последние 60 дней данных или животное выбыло).")
        r.findings += [m for m in missing if m]
        return
    r.headline = f"Результаты моделей для животного {a_ref['label']}:"
    for p in preds:
        val = {"yield_forecast": f"прогноз удоя {fmt_num(p['value'])} кг на {_d(p['target_date'])}" + (f" (последний контроль {fmt_num(p['last_milk'])} кг)" if p.get('last_milk') is not None else ""),
               "udder_risk": f"индекс риска {fmt_num(p['value'], 3)}" + (" — выше порога" if p["flagged"] else " — ниже порога"),
               "milk_anomaly": f"оценка аномальности {fmt_num(p['value'], 3)}" + (" — выше порога" if p["flagged"] else " — в пределах нормы")}[p["model"]]
        r.findings.append(f"**{p['title']}** (v{p['version']}, контроль {_d(p['as_of'])}): {val}.")
        if p["contributions"]:
            parts = []
            for c in p["contributions"][:4]:
                arrow = "повышает" if c.get("direction") == "up" else "понижает"
                ref = f" при типичном {fmt_num(c['reference'])}" if c.get("reference") is not None else ""
                parts.append(f"{c['label']} = {fmt_num(c['value']) if isinstance(c.get('value'), (int, float)) else c.get('value') or 'нет данных'}{ref} — {arrow}")
            r.findings.append("Главные факторы: " + "; ".join(parts) + ".")
            r.tables.append(table(f"Вклад признаков: {p['title']}", [{"key": "label", "label": "Признак"}, {"key": "value", "label": "Значение"},
                                                                     {"key": "reference", "label": "Типичное"}, {"key": "contribution", "label": "Вклад"},
                                                                     {"key": "direction", "label": "Направление"}], p["contributions"], basis="ml"))
        else:
            r.findings.append("Сохранённого разложения вклада признаков для этого результата нет — объяснение не выдумываю.")
        if p.get("warning"):
            r.caveats.append(f"{p['title']}: {p['warning']}")
        r.evidence.append(Evidence(p["title"], fmt_num(p["value"], 3), "ml", _d(p["as_of"]), source=f"ml_predictions v{p['version']}"))
    for s in states.values():
        if not s.usable and s.state != "not_trained":
            r.findings.append(s.explain_state())
    r.caveats += ["Вклад признаков (TreeSHAP) показывает, как модель пришла к оценке, а не причины состояния животного.", ML_CAVEAT]
    r.methodology = "Последний сохранённый результат каждой развёрнутой модели и вклад признаков, рассчитанный при инференсе."
    r.links.append({"label": "Паспорт: вкладка ML", "href": f"/animals/{a_ref['id']}?tab=ml"})
    r.tables_used.update(["ml_predictions", "ml_models"])


def h_ml_status(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ML_READ, "результаты ML-моделей")
    states = env.states()
    r.plans.append({"ml_adapter": "model_states"})
    r.basis = "fact"
    usable = [s for s in states.values() if s.usable]
    r.headline = (f"Сейчас доступно {len(usable)} из {len(states)} моделей: " + (", ".join(f"«{s.title}» (v{s.deployed.version})" for s in usable) or "ни одной") + ".")
    for s in states.values():
        if s.usable:
            r.findings.append(f"«{s.title}» — {ml_adapter.MODEL_PURPOSE[s.name]}. Прогнозы на {_d(s.predictions_as_of.isoformat() if s.predictions_as_of else None)}"
                              + (" (устарели)" if s.stale else "") + (", обучена на демо-данных" if (s.deployed.data_origin or "") != "real" else "") + ".")
        else:
            r.findings.append(s.explain_state())
        r.models.append(s.meta())
    r.tables.append(table("Модели", [{"key": "title", "label": "Модель"}, {"key": "state", "label": "Состояние"}, {"key": "version", "label": "Версия"},
                                     {"key": "predictions_as_of", "label": "Прогнозы на", "type": "date"}, {"key": "predictions", "label": "Прогнозов"}],
                          [{"title": s.title, "state": {"deployed": "развёрнута", "failed_gate": "не прошла проверку качества", "not_trained": "не обучена",
                                                         "training": "обучается", "failed": "ошибка обучения", "not_deployed": "не развёрнута"}[s.state],
                            "version": (s.deployed or s.latest).version if (s.deployed or s.latest) else None,
                            "predictions_as_of": s.predictions_as_of.isoformat() if s.predictions_as_of else None, "predictions": s.predictions}
                           for s in states.values()], basis="fact"))
    r.links.append({"label": "ML-платформа", "href": "/ml"})
    r.tables_used.update(["ml_models", "ml_predictions"])
    r.followups += [q for q, s in (("Покажи прогноз удоя", "yield_forecast"), ("Есть ли аномалии в удое?", "milk_anomaly"),
                                    ("Какие коровы в зоне риска?", "udder_risk")) if states[s].usable]


# ------------------------------------------------------------------------------------------------ composite analyses

def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Forbidden:
        return None


def h_farm_overview(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.ANIMALS_READ, "реестр животных")
    per = period_or(env, f, 30)
    r.basis = "calc"
    r.period_label = per.label
    herd = run(env, r, QueryPlan(dataset="animals", metrics=["animals"], filters=[Filter(field="status", op="eq", value="active")]))
    n_herd = herd.rows[0]["animals"] if herd.rows else 0
    r.headline = f"Сводка по ферме на {env.ref_label} (период сравнения — {per.label}):"
    r.metrics.append(metric_card("Животных в стаде", n_herd, "", 0, basis="fact"))
    r.evidence.append(Evidence("Животных в стаде", fmt_num(n_herd, 0), "fact", source="animals"))
    attention: list[dict] = []
    if env.user.has(P.MILK_READ):
        m = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests", "animals", "avg_scc", "high_scc_share", "avg_fat", "avg_protein"],
                                  period=pp(per), comparison="previous_period"))
        cur, prev = (m.rows or [{}])[0], (m.previous or [{}])[0]
        if cur.get("tests"):
            r.findings.append(f"**Продуктивность:** средний удой {fmt_num(cur['avg_milk'])} кг по "
                              f"{count_phrase(cur['tests'], 'контрольной дойке', 'контрольным дойкам', 'контрольным дойкам')} "
                              f"({count_phrase(cur['animals'], 'корова', 'коровы', 'коров')})"
                              + (f"; к предыдущему периоду — {change_phrase(cur['avg_milk'], prev.get('avg_milk'), 'кг')}." if prev.get("tests") else "."))
            r.findings.append(f"**Качество молока:** жир {fmt_num(cur.get('avg_fat'), 2)}%, белок {fmt_num(cur.get('avg_protein'), 2)}%, СОМК "
                              f"{fmt_num(cur.get('avg_scc'), 0)} тыс./мл; проб выше порога {env.qctx.scc_threshold} — {fmt_pct(cur.get('high_scc_share'))}"
                              + (f" (было {fmt_pct(prev.get('high_scc_share'))})." if prev.get("tests") else "."))
            r.metrics += [metric_card("Средний удой", cur["avg_milk"], "кг", 1, prev.get("avg_milk"), higher_is_better=True),
                          metric_card("СОМК", cur.get("avg_scc"), "тыс./мл", 0, prev.get("avg_scc"), higher_is_better=False)]
            r.evidence.append(Evidence("Средний удой", f"{fmt_num(cur['avg_milk'])} кг", "calc", per.label, cur["tests"], "milk_measurements",
                                       f"{fmt_num(prev.get('avg_milk'))} кг в предыдущем периоде" if prev.get("tests") else None))
            pct = change_pct(cur["avg_milk"], prev.get("avg_milk"))
            if pct is not None and pct <= -3:
                attention.append({"text": "Разобрать снижение удоя по группам и стадиям лактации.",
                                  "because": f"средний удой {fmt_pct(pct, 1, True)} к предыдущему периоду", "query": "Почему снизился удой?"})
            hs, phs = cur.get("high_scc_share"), prev.get("high_scc_share")
            if hs is not None and phs is not None and hs - phs >= 3:
                attention.append({"text": "Проверить коров с высоким СОМК.", "because": f"доля проб выше порога выросла с {fmt_pct(phs)} до {fmt_pct(hs)}",
                                  "query": "Покажи коров с высоким СОМК"})
        else:
            r.findings.append(f"**Продуктивность:** за {per.label} контрольных доек нет — оценить удой нельзя.")
    if env.user.has(P.VET_READ):
        tr = run(env, r, QueryPlan(dataset="vet", metrics=["animals"], filters=[Filter(field="active_on", op="active_on", value=env.qctx.ref.isoformat()),
                                                                                  Filter(field="animal_status", op="eq", value="active")]))
        cases = run(env, r, QueryPlan(dataset="vet", metrics=["cases", "animals"], dimensions=["category"], period=pp(per), comparison="previous_period", limit=10))
        n_tr = tr.rows[0]["animals"] if tr.rows else 0
        tot = sum(x["cases"] for x in cases.rows)
        ptot = sum(x["cases"] for x in cases.previous or [])
        top = cases.rows[0] if cases.rows else None
        r.findings.append(f"**Ветеринария:** на лечении {count_phrase(n_tr, 'животное', 'животных', 'животных')}; за период {tot} ветзаписей "
                          f"(в предыдущем — {ptot})" + (f", чаще всего — {VET_CATEGORIES.get(top['category'], top['category']).lower()} ({top['cases']})." if top else "."))
        r.metrics.append(metric_card("На лечении", n_tr, "", 0, basis="fact"))
        r.evidence.append(Evidence("Ветзаписей за период", str(tot), "fact", per.label, source="veterinary_records", comparison=f"{ptot} в предыдущем"))
        if ptot and tot > ptot * 1.25 and tot - ptot >= 5:
            attention.append({"text": "Посмотреть рост ветеринарных случаев.", "because": f"{tot} записей против {ptot} в предыдущем периоде",
                              "query": "Какие животные на лечении?"})
    if env.user.has(P.REPRO_READ):
        from app.services import tasks as task_service

        gest = int(task_service.rules(env.db)["gestation_days"])
        ref = env.qctx.ref
        exp = [e for *_x, e in task_service.pregnant_expected(env.db, ref, gest)]
        soon = sum(1 for e in exp if ref <= e <= ref + timedelta(days=14))
        month = sum(1 for e in exp if ref <= e <= ref + timedelta(days=30))
        r.findings.append(f"**Воспроизводство:** ожидаемых отёлов в ближайшие 14 дн. — {soon}, в ближайшие 30 дн. — {month} (по подтверждённой стельности).")
        r.evidence.append(Evidence("Ожидаемых отёлов за 30 дн.", str(month), "rule", f"{ref:%d.%m.%Y}+30 дн.", source="inseminations, ultrasound_results"))
        if soon:
            attention.append({"text": "Подготовить отёлы ближайших двух недель.", "because": f"{soon} ожидаемых отёлов", "query": "Какие коровы скоро отелятся?"})
    if env.user.has(P.ML_READ):
        states = env.states()
        bits = []
        for name, st in states.items():
            if st.usable and name == "udder_risk":
                _rows, total = ml_adapter.risk_rows(env.db, st, 1)
                bits.append(f"сигналов риска вымени — {total}")
                if total:
                    attention.append({"text": "Осмотреть коров с сигналом модели риска.", "because": f"{total} коров выше порога модели (ML)",
                                      "query": "Какие коровы в зоне риска?"})
            elif st.usable and name == "milk_anomaly":
                _rows, total = ml_adapter.anomaly_rows(env.db, st, 1)
                bits.append(f"необычных контрольных доек — {total}")
                if total:
                    attention.append({"text": "Проверить находки модели аномалий.", "because": f"{total} открытых ML-находок",
                                      "query": "Есть ли аномалии в молочных показателях?"})
            elif st.usable and name == "yield_forecast":
                s = ml_adapter.forecast_summary(env.db, st)
                bits.append(f"прогноз снижения удоя > 10% — у {s['expected_drop_10pct']} коров")
            else:
                bits.append(f"{st.title.lower()} — недоступна ({'не прошла проверку качества' if st.state == 'failed_gate' else 'не развёрнута'})")
        r.findings.append("**ML-скрининг:** " + "; ".join(bits) + ".")
        r.models += [s.meta() for s in states.values()]
    if env.user.has(P.QUALITY_READ):
        from sqlalchemy import func, select

        from app.models import Anomaly
        n_dq = env.db.scalar(select(func.count(Anomaly.id)).where(Anomaly.status == "open", Anomaly.category != "ml")) or 0
        r.findings.append(f"**Качество данных:** открытых замечаний — {n_dq}.")
        r.evidence.append(Evidence("Открытых замечаний качества данных", str(n_dq), "fact", source="anomaly_records"))
        r.tables_used.add("anomaly_records")
    r.recommendations = [{"text": a["text"], "because": a["because"], "query": a.get("query")} for a in attention[:5]]
    if not attention:
        r.findings.append("Существенных ухудшений по доступным показателям не обнаружено.")
    r.caveats.append("Сводка собрана из записей учёта, расчётов и сохранённых результатов моделей; причинно-следственные связи не устанавливаются.")
    if env.demo:
        r.caveats.append("Данные демонстрационные (синтетические).")
    r.followups += ["Почему изменился удой?", "Какие животные требуют внимания?"]


def h_decline(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.MILK_READ, "продуктивность")
    per = period_or(env, f, 30)
    r.basis = "calc"
    r.period_label = per.label
    metrics = ["avg_milk", "avg_fat", "avg_protein", "avg_scc", "high_scc_share", "avg_dim", "animals", "tests"]
    m = run(env, r, QueryPlan(dataset="milk", metrics=metrics, period=pp(per), comparison="previous_period", subject=subject_of(f),
                              filters=[Filter(field="group", op="eq", value=f.group)] if f.group else []))
    cur, prev = (m.rows or [{}])[0], (m.previous or [{}])[0]
    if not cur.get("tests") or not prev.get("tests"):
        r.status = "no_data"
        r.headline = f"Для анализа нужны контрольные дойки в обоих периодах ({per.label} и предыдущем) — их недостаточно."
        return
    spec = DATASETS["milk"].metrics
    pct = change_pct(cur["avg_milk"], prev["avg_milk"])
    went_down = pct is not None and pct < -0.5
    r.headline = (f"Средний удой за {per.label}: {fmt_num(cur['avg_milk'])} кг против {fmt_num(prev['avg_milk'])} кг за {m.previous_period.label} — "
                  f"**{change_phrase(cur['avg_milk'], prev['avg_milk'], 'кг')}**.")
    if not went_down and "why" in f.concepts:
        r.findings.append("Снижения среднего удоя в этом сравнении нет, поэтому «причину падения» искать не в чем. Ниже — изменения остальных показателей.")
    worse = []
    for k in ("avg_fat", "avg_protein", "avg_scc", "high_scc_share"):
        c, p = cur.get(k), prev.get(k)
        cp = change_pct(c, p)
        if cp is None or abs(cp) < 2:
            continue
        if (c > p) != bool(spec[k].higher_is_better):
            worse.append(f"{spec[k].label}: {delta_phrase(c, p, spec[k].unit, spec[k].digits)}")
            r.evidence.append(Evidence(spec[k].label, f"{fmt_num(c, spec[k].digits)} {spec[k].unit}", "calc", per.label, cur["tests"], "milk_measurements",
                                       f"{fmt_num(p, spec[k].digits)} в предыдущем периоде"))
    if worse:
        r.findings.append("Ухудшились показатели: " + "; ".join(worse) + ".")
    g = run(env, r, QueryPlan(dataset="milk", metrics=["avg_milk", "tests"], dimensions=["group"], period=pp(per), comparison="previous_period",
                              subject=subject_of(f), limit=30))
    pmap = {x["group"]: x for x in g.previous or []}
    rows = []
    for x in g.rows:
        p = pmap.get(x["group"])
        if not p or (x.get("tests") or 0) < 5 or (p.get("tests") or 0) < 5:
            continue
        rows.append({"group": x["group"], "avg_milk": x["avg_milk"], "prev_avg_milk": p["avg_milk"], "change_pct": change_pct(x["avg_milk"], p["avg_milk"]),
                     "tests": x["tests"]})
    rows.sort(key=lambda x: x["change_pct"] if x["change_pct"] is not None else 0)
    down = [x for x in rows if (x["change_pct"] or 0) < 0]
    if rows:
        r.findings.append(f"Снижение наблюдается в {len(down)} из {len(rows)} групп с достаточной выборкой"
                          + (f"; сильнее всего — {down[0]['group']} ({fmt_pct(down[0]['change_pct'], 1, True)})." if down else "."))
        r.tables.append(table("Изменение удоя по группам", [{"key": "group", "label": "Группа"}, {"key": "prev_avg_milk", "label": "Было, кг"},
                                                           {"key": "avg_milk", "label": "Стало, кг"}, {"key": "change_pct", "label": "Изм., %"},
                                                           {"key": "tests", "label": "Контролей"}], rows))
    co = []
    if cur.get("avg_dim") and prev.get("avg_dim") and cur["avg_dim"] - prev["avg_dim"] >= 10:
        co.append(f"средние дни лактации выросли с {fmt_num(prev['avg_dim'], 0)} до {fmt_num(cur['avg_dim'], 0)} (больше коров во второй половине лактации, "
                  "где удой естественно ниже)")
    if cur.get("animals") and prev.get("animals") and abs(cur["animals"] - prev["animals"]) / prev["animals"] >= 0.1:
        co.append(f"число коров с контролем изменилось с {prev['animals']} до {cur['animals']} (состав выборки отличается)")
    if env.user.has(P.VET_READ):
        v = run(env, r, QueryPlan(dataset="vet", metrics=["cases"], period=pp(per), comparison="previous_period", subject=subject_of(f)))
        vc, vp = (v.rows or [{}])[0].get("cases") or 0, (v.previous or [{}])[0].get("cases") or 0
        if vp and vc >= vp * 1.2 and vc - vp >= 5:
            co.append(f"ветзаписей стало больше: {vc} против {vp}")
        r.evidence.append(Evidence("Ветзаписей за период", str(vc), "fact", per.label, source="veterinary_records", comparison=f"{vp} в предыдущем"))
    if env.user.has(P.CALVING_READ):
        c = run(env, r, QueryPlan(dataset="calvings", metrics=["calvings"], period=pp(per), comparison="previous_period"))
        cc, cpv = (c.rows or [{}])[0].get("calvings") or 0, (c.previous or [{}])[0].get("calvings") or 0
        if abs(cc - cpv) >= 5:
            co.append(f"отёлов {cc} против {cpv} в предыдущем периоде (меняется доля новотельных коров)")
    if co:
        r.findings.append("Одновременно в данных изменилось: " + "; ".join(co) + ". Эти изменения могут быть связаны с динамикой удоя, "
                          "но имеющихся данных недостаточно, чтобы установить причину.")
    elif went_down:
        r.findings.append("Сопутствующих изменений в стадии лактации, составе выборки, ветзаписях и отёлах не обнаружено. Данных о кормлении, "
                          "погоде и технологии доения в системе нет — их стоит проверить отдельно.")
    r.metrics += [metric_card("Средний удой", cur["avg_milk"], "кг", 1, prev["avg_milk"], higher_is_better=True),
                  metric_card("СОМК", cur.get("avg_scc"), "тыс./мл", 0, prev.get("avg_scc"), higher_is_better=False),
                  metric_card("Средние дни лактации", cur.get("avg_dim"), "дн.", 0, prev.get("avg_dim"))]
    r.evidence.insert(0, Evidence("Средний удой", f"{fmt_num(cur['avg_milk'])} кг", "calc", per.label, cur["tests"], "milk_measurements",
                                  f"{fmt_num(prev['avg_milk'])} кг за {m.previous_period.label}"))
    if went_down:
        r.recommendations.append({"text": "Посмотреть коров с наибольшим падением удоя к предыдущему контролю.", "because": "снижение среднего удоя",
                                  "query": "Покажи коров с падением удоя"})
    r.caveats.append("Сравниваются средние по контрольным дойкам двух периодов; корреляция и совпадение во времени не доказывают причину.")
    r.methodology = DATASETS["milk"].methodology
    r.followups += ["Покажи коров с падением удоя", "Есть ли аномалии в молочных показателях?"]


def h_vet_attention(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.VET_READ, "ветеринарные данные")
    ref = env.qctx.ref
    reasons: dict[int, dict] = {}

    def add(aid, inv, name, why, basis):
        x = reasons.setdefault(aid, {"animal_id": aid, "inventory_number": inv, "name": name, "reasons": [], "bases": set()})
        x["reasons"].append(why)
        x["bases"].add(basis)

    tr = run(env, r, QueryPlan(dataset="vet", metrics=["cases"], dimensions=["animal", "diagnosis"],
                               filters=[Filter(field="active_on", op="active_on", value=ref.isoformat()), Filter(field="animal_status", op="eq", value="active")],
                               subject=subject_of(f), limit=200))
    for x in tr.rows:
        add(x["animal_id"], x["inventory_number"], x["name"], f"на лечении: {x['diagnosis']}", "факт")
    n_scc = 0
    if env.user.has(P.MILK_READ):
        res = catalog(env, r, "high_scc", {"threshold": max(env.qctx.scc_threshold, 400)}, as_main=False)
        for x in res.get("rows") or []:
            n_scc += 1
            add(x["animal_id"], x["inventory_number"], x.get("name"), f"СОМК {fmt_num(x.get('scc'), 0)} тыс./мл", "правило")
    n_ml = 0
    ml_notes = []
    if env.user.has(P.ML_READ):
        st = env.states()["udder_risk"]
        if st.usable:
            rows, _t = ml_adapter.risk_rows(env.db, st, 50, _ids(f))
            for x in rows:
                n_ml += 1
                add(x["animal_id"], x["inventory_number"], x["name"], f"сигнал модели риска ({fmt_num(x['score'], 3)})", "ML")
            r.models.append(st.meta())
        else:
            ml_notes.append(st.explain_state())
        sa = env.states()["milk_anomaly"]
        if sa.usable:
            rows, _t = ml_adapter.anomaly_rows(env.db, sa, 50, _ids(f))
            for x in rows:
                add(x["animal_id"], x["inventory_number"], x["name"], "необычная контрольная дойка (ML)", "ML")
    items = sorted(reasons.values(), key=lambda x: -len(x["reasons"]))
    ids_scope = set(_ids(f) or []) or None
    if ids_scope:
        items = [x for x in items if x["animal_id"] in ids_scope]
    rows = [{"animal_id": x["animal_id"], "inventory_number": x["inventory_number"], "name": x["name"], "reasons": "; ".join(x["reasons"]),
             "basis": ", ".join(sorted(x["bases"]))} for x in items]
    r.basis = "calc"
    r.headline = (f"Внимания ветеринара на {env.ref_label} могут требовать **{count_phrase(len(rows), 'животное', 'животных', 'животных')}**: "
                  f"на лечении — {len({x['animal_id'] for x in tr.rows})}, с СОМК ≥ {max(env.qctx.scc_threshold, 400)} в последнем контроле — {n_scc}"
                  + (f", с сигналом ML-модели риска — {n_ml}" if n_ml else "") + ".")
    multi = [x for x in rows if ";" in x["reasons"]]
    if multi:
        r.findings.append(f"У {count_phrase(len(multi), 'животного', 'животных', 'животных')} сразу несколько оснований — их стоит посмотреть первыми.")
    r.findings += ml_notes
    r.tables.append(table("Кому нужен осмотр (по основаниям)", [{"key": "inventory_number", "label": "Инв. №"}, {"key": "name", "label": "Кличка"},
                                                               {"key": "reasons", "label": "Основания"}, {"key": "basis", "label": "Тип"}], rows[:100], len(rows)))
    r.caveats += ["Список — основания для осмотра по данным учёта, правилам и моделям, а не диагнозы. Я не провожу осмотров и не ставлю диагнозов."]
    r.subject = {"ids": [x["animal_id"] for x in rows], "label": "животные, требующие внимания ветеринара"} if rows else None
    r.links.append({"label": "Задачи на сегодня", "href": "/tasks"})
    r.followups += ["Объясни результат модели для первой коровы", "Какой удой у них?"]


def h_data_quality(env: Env, f: Frame, r: Reply) -> None:
    need(env, P.QUALITY_READ, "центр качества данных")
    intent = f.legacy[0] if f.legacy and f.legacy[0] in ("incomplete_history", "unresolved_identifiers", "reused_inventory") else "incomplete_history"
    res = catalog(env, r, intent, {})
    from sqlalchemy import func, select

    from app.models import Anomaly
    top = env.db.execute(select(Anomaly.title, func.count(Anomaly.id)).where(Anomaly.status == "open", Anomaly.category != "ml")
                         .group_by(Anomaly.title).order_by(func.count(Anomaly.id).desc()).limit(5)).all()
    if top:
        r.findings.append("Чаще всего открыты замечания: " + "; ".join(f"{t} — {n}" for t, n in top) + ".")
        r.evidence.append(Evidence("Открытых замечаний (топ-5 типов)", str(sum(n for _t, n in top)), "fact", source="anomaly_records"))
    rows = res.get("rows") or []
    if rows and any("animal_id" in x for x in rows[:1]):
        r.subject = {"ids": [x["animal_id"] for x in rows if isinstance(x.get("animal_id"), int)], "label": "животные с неполной историей"}
    r.links.append({"label": "Центр качества", "href": "/quality"})


def h_help(env: Env, f: Frame, r: Reply) -> None:
    from app.ai.nlu_data import SKILLS

    r.basis = "none"
    r.headline = ("Я — локальный ассистент LactoCore. Отвечаю на вопросы о данных учёта фермы на русском языке: считаю показатели, сравниваю "
                  "периоды и группы, ищу животных, показываю результаты развёрнутых ML-моделей и объясняю, на чём основан каждый ответ.")
    r.findings += ["Работаю без внешних сервисов: разбор вопроса, запросы к базе и формулировка ответа выполняются на сервере фермы.",
                   "Только читаю данные: не создаю и не изменяю записи, не ставлю диагнозов.",
                   "Понимаю уточняющие вопросы: «а у них?», «а в прошлом месяце?», «подробнее», «почему?»."]
    caps = [v["title"] for k, v in SKILLS.items() if k not in ("help", "greeting", "out_of_scope")]
    r.findings.append("Темы: " + ", ".join(caps) + ".")
    r.followups += ["Проанализируй состояние фермы", "Сравни продуктивность за последние 30 дней", "Какие прогнозы доступны сейчас?"]


def h_greeting(env: Env, f: Frame, r: Reply) -> None:
    r.basis = "none"
    t = env.question.lower()
    if any(w in t for w in ("спасибо", "благодар")):
        r.headline = "Пожалуйста! Если нужно — уточните период, группу или животное, и я пересчитаю."
    else:
        r.headline = "Здравствуйте! Спросите о стаде, продуктивности, качестве молока, ветеринарии, отёлах или результатах моделей."
    r.followups += ["Проанализируй состояние фермы", "Какие животные требуют внимания?"]


def h_method(env: Env, f: Frame, r: Reply, last_method: str | None, last_evidence: list[dict]) -> None:
    r.basis = "none"
    r.headline = "Предыдущий ответ основан на следующих данных и методике:"
    if last_method:
        r.findings.append(last_method)
    for e in last_evidence[:6]:
        r.findings.append(f"{e.get('claim')}: {e.get('value')} — {e.get('source') or 'данные учёта'}" + (f", {e['period']}" if e.get("period") else "")
                          + (f", n = {e['n']}" if e.get("n") else ""))
    if not last_method and not last_evidence:
        r.headline = "Уточните, что объяснить: например, «почему снизился удой?» или «почему модель считает корову 1027 рискованной?»."
        r.status = "clarify"
    r.followups += ["Почему снизился удой?", "Объясни результат модели для первой коровы"]


_ = (rolling, date, scope_label)
