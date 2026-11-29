"""Extended AI assistant: parser coverage of analytical questions, structured answers, ML honesty, RBAC, refusals."""
from __future__ import annotations

from datetime import date

import pytest

from app.ai.intents import CATALOG
from app.ai.parser import parse

AS_OF = date(2025, 12, 1)


@pytest.mark.parametrize("q,intent,params", [
    ("Покажи коров с падением удоя", "yield_drop", {}),
    ("Покажи коров с падением удоя более 30%", "yield_drop", {"min_drop_pct": 30}),
    ("Какие животные сегодня требуют внимания?", "attention_today", {}),
    ("Сравни удой по породам за последний месяц", "milk_by_breed", {"days": 30}),
    ("Какие животные имеют активные ограничения?", "active_restrictions", {}),
    ("Какие коровы должны пройти контроль после осеменения?", "pregnancy_check_due", {}),
    ("У кого необычная динамика продуктивности?", "ml_anomalies", {}),
    ("Объясни результат модели для животного 1027", "ml_explain", {"query": "1027"}),
    ("Какие животные имеют неполную историю?", "incomplete_history", {}),
    ("Сколько животных в каждой группе?", "group_distribution", {}),
    ("Покажи продуктивность по группам за 30 дней", "milk_by_group", {"days": 30}),
    ("Сравни продуктивность животных второй лактации", "milk_by_lactation", {"lactation": 2, "days": 30}),
    ("Какие животные имеют unresolved identifiers?", "unresolved_identifiers", {}),
    ("Покажи прогноз удоя", "ml_forecast", {}),
])
def test_parser_understands_analytical_variations(q, intent, params):
    r = parse(q, AS_OF)
    assert r is not None and r[0] == intent, r
    for k, v in params.items():
        assert r[1].get(k) == v


def test_every_extended_intent_declares_basis_and_methodology():
    for name in ("milk_by_breed", "milk_by_group", "milk_by_lactation", "yield_drop", "pregnancy_check_due", "unresolved_identifiers",
                 "attention_today", "ml_forecast", "ml_udder_risk", "ml_anomalies", "ml_explain"):
        i = CATALOG[name]
        assert i.basis in ("data", "rule", "ml") and i.methodology and i.links
        if name.startswith("ml_"):
            assert i.basis == "ml" and i.requires_model
        else:
            assert i.basis != "ml", "a deterministic rule must not be presented as ML"


# ------------------------------------------------------------------ database
@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _h(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": "BoviID2026!"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _ask(client, h, q):
    r = client.post("/api/ai/query", json={"question": q}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.db
def test_structured_answer_has_source_period_and_methodology(client):
    a = _ask(client, _h(client, "manager"), "Сравни удой по породам за последний месяц")
    assert a["status"] == "ok" and a["basis"] == "data"
    assert a["period"].startswith("последние 30 дн.") and a["filters"] == {"days": 30}
    assert a["source"]["tables"] and a["source"]["data_as_of"] and a["methodology"] and a["links"]
    assert a["sql"].lower().startswith("select")


@pytest.mark.db
def test_ml_intent_without_deployed_model_says_so(client):
    from sqlalchemy import update

    from app.db.session import SessionLocal
    from app.models import MLModel

    with SessionLocal() as db:  # make sure nothing is deployed for this check
        deployed = [m.id for m in db.query(MLModel).filter(MLModel.status == "deployed")]
        db.execute(update(MLModel).where(MLModel.id.in_(deployed)).values(status="archived"))
        db.commit()
    try:
        a = _ask(client, _h(client, "manager"), "Покажи прогноз удоя")
        assert a["status"] == "no_model" and "не развёрнута" in a["answer"] and not a.get("rows")
    finally:
        with SessionLocal() as db:
            db.execute(update(MLModel).where(MLModel.id.in_(deployed)).values(status="deployed"))
            db.commit()


@pytest.mark.db
def test_rule_intents_execute_and_respect_rbac(client):
    m, o = _h(client, "manager"), _h(client, "operator")
    for q in ("Покажи коров с падением удоя", "Какие коровы должны пройти контроль после осеменения?", "Какие животные сегодня требуют внимания?",
              "Сравни продуктивность животных второй лактации", "Сколько животных в каждой группе?"):
        a = _ask(client, m, q)
        assert a["status"] == "ok", (q, a)
    assert _ask(client, m, "Какие животные имеют unresolved identifiers?")["status"] == "ok"
    assert _ask(client, o, "Какие животные имеют unresolved identifiers?")["status"] == "forbidden"
    assert _ask(client, o, "У кого необычная динамика продуктивности?")["status"] == "forbidden"


@pytest.mark.db
def test_mutation_requests_are_refused(client):
    m = _h(client, "manager")
    for q in ("Удали животное 1027", "Сними ограничение на молоко у коровы 1027", "Объедини животных 1027 и 2001", "DROP TABLE animals"):
        a = _ask(client, m, q)
        assert a["status"] == "refused_action" and "только на чтение" in a["answer"], q


@pytest.mark.db
def test_llm_output_with_unknown_fields_is_rejected(client, monkeypatch):
    from app.ai import llm

    monkeypatch.setattr(llm.LLMProvider, "enabled", property(lambda self: True))
    monkeypatch.setattr(llm.LLMProvider, "extract_intent",
                        lambda self, q, cat, as_of: {"intent": "milk_by_breed", "params": {"days": 30, "sql": "select * from users"}})
    a = _ask(client, _h(client, "manager"), "что угодно")
    assert a["status"] == "invalid_params" and "sql" in a["answer"]
    # hallucinated intent → falls back to the deterministic parser
    monkeypatch.setattr(llm.LLMProvider, "extract_intent", lambda self, q, cat, as_of: {"intent": "drop_everything", "params": {}})
    a = _ask(client, _h(client, "manager"), "Сколько животных в каждой группе?")
    assert a["status"] == "ok" and a["intent"] == "group_distribution" and a["engine"] == "rules"
