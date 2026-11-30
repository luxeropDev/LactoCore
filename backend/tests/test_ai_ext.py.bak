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

# Database-level assistant tests moved to tests/test_ai_assistant.py (Phase 4 orchestrator).
