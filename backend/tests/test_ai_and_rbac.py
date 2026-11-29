"""AI query safety and RBAC matrix (no database required)."""
from datetime import date

import pytest
from pydantic import ValidationError

from app.ai.intents import CATALOG, Ctx, GroupParam, compile_sql
from app.ai.parser import parse
from app.ai.service import assert_read_only
from app.core.permissions import P, can_resolve_category, permissions_for

AS_OF = date(2026, 10, 31)


@pytest.mark.parametrize(
    "q,intent",
    [
        ("Сколько животных находится в группе Сухостой?", "count_by_group"),
        ("Покажи коров с осложнениями при последнем отёле.", "calving_complications"),
        ("Какие животные имеют неполную историю?", "incomplete_history"),
        ("Покажи животных, которые были перемещены в госпиталь за последний месяц.", "moved_to_group"),
        ("Какие коровы имеют высокий уровень соматических клеток в последних измерениях?", "high_scc"),
        ("Сколько осеменений было зарегистрировано в текущем году?", "insemination_count"),
        ("Покажи животных с отсутствующей родословной.", "missing_pedigree"),
        ("Сколько коров выбраковано в 2025 году?", "departures"),
        ("Какая оплодотворяемость в 2025 году?", "conception_rate"),
        ("Найди корову 1027", "find_animal"),
    ],
)
def test_parser_maps_example_questions(q, intent):
    r = parse(q, AS_OF)
    assert r is not None and r[0] == intent


def test_parser_extracts_parameters():
    name, p = parse("Покажи животных, которые были перемещены в госпиталь за последний месяц.", AS_OF)
    assert p == {"group": "Госпиталь", "days": 30}
    assert parse("Сколько осеменений было зарегистрировано в текущем году?", AS_OF)[1] == {"year": 2026, "days": None}


def test_parser_refuses_unrelated_questions():
    assert parse("Какая погода завтра?", AS_OF) is None


def test_group_param_rejects_unknown_group():
    with pytest.raises(ValidationError):
        GroupParam(group="Секретная таблица; DROP TABLE users")


@pytest.mark.parametrize("name", list(CATALOG))
def test_every_intent_compiles_to_read_only_select(name):
    from types import SimpleNamespace

    intent = CATALOG[name]
    if intent.service:  # read-only service call (no SQL of its own), covered by the DB tests
        return
    defaults = {"group": "Сухостой", "query": "1027"}
    fields = intent.params.model_fields
    params = intent.params(**{k: v for k, v in defaults.items() if k in fields})
    fake = {n: SimpleNamespace(id=i + 1, version=1) for i, n in enumerate(("yield_forecast", "udder_risk", "milk_anomaly"))}
    stmt, columns, title, notes = intent.build(params, Ctx(as_of=AS_OF, today=AS_OF, models=fake))
    sql = compile_sql(stmt)
    assert_read_only(sql)
    low = sql.lower()
    assert "users" not in low and "password" not in low and "audit_logs" not in low
    assert columns and title


@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM animals", "UPDATE animals SET status='x'", "DROP TABLE animals", "SELECT * FROM users", "SELECT 1; DROP TABLE animals",
     "SELECT password_hash FROM x", "TRUNCATE animals", "INSERT INTO animals VALUES (1)"],
)
def test_read_only_guard_rejects_dangerous_sql(sql):
    with pytest.raises(ValueError):
        assert_read_only(sql)


def test_find_animal_input_is_parameterised_not_injected():
    stmt, *_ = CATALOG["find_animal"].build(CATALOG["find_animal"].params(query="1' OR '1'='1"), Ctx(as_of=AS_OF))
    compiled = stmt.compile()
    assert "1' OR '1'='1" not in str(compiled)  # bound parameter, not concatenated


# ------------------------------------------------------------------ RBAC
def test_operator_cannot_touch_veterinary_records():
    perms = permissions_for(["operator"])
    assert P.VET_WRITE.value not in perms
    assert P.VET_READ.value not in perms
    assert P.RESTRICTIONS_WRITE.value not in perms
    assert P.CALVING_WRITE.value in perms and P.MILK_WRITE.value in perms


def test_vet_owns_veterinary_and_restrictions():
    perms = permissions_for(["vet"])
    assert {P.VET_WRITE.value, P.RESTRICTIONS_WRITE.value, P.VET_EVENTS_WRITE.value} <= perms
    assert P.ANIMALS_WRITE.value not in perms
    assert P.AUDIT_READ.value not in perms


def test_only_manager_reads_audit_and_settings():
    for role in ("zootech", "vet", "operator"):
        assert P.AUDIT_READ.value not in permissions_for([role])
    assert {P.AUDIT_READ.value, P.SETTINGS_WRITE.value} <= permissions_for(["manager"])


def test_quality_category_scope():
    assert can_resolve_category(["vet"], "veterinary")
    assert not can_resolve_category(["vet"], "identity")
    assert can_resolve_category(["zootech"], "identity")
    assert not can_resolve_category(["operator"], "veterinary")


def test_unknown_role_has_no_permissions():
    assert permissions_for(["hacker"]) == set()
