"""LactoCore v3: Kazakh/Russian response localization and the demo role selector (DEMO_MODE)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.core import i18n
from app.core.config import Settings

PW = "LactoCore2026!"
CATALOG = Path(i18n.__file__).with_name("locales") / "kk.json"


# --------------------------------------------------------------------------------------------- localization (unit)

def test_accept_language_parsing():
    assert i18n.parse_accept_language("kk") == "kk"
    assert i18n.parse_accept_language("kk-KZ,ru;q=0.8") == "kk"
    assert i18n.parse_accept_language("ru-RU,ru;q=0.9") == "ru"
    assert i18n.parse_accept_language("en-US") == "ru"  # Russian is the source language and the fallback
    assert i18n.parse_accept_language(None) == "ru"


def test_catalog_placeholders_are_consistent():
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    for ru, kk in data.items():
        if ru.startswith("_"):
            continue
        assert kk.strip(), f"empty translation for {ru!r}"
        ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
        assert ph(ru.removeprefix("@v:")) == ph(kk), f"placeholder mismatch: {ru!r} → {kk!r}"


def test_translation_exact_pattern_and_fallback():
    token = i18n.set_lang("kk")
    try:
        assert i18n.tr("В стаде") == "Табында"
        assert i18n.tr("Неверный логин или пароль") == "Логин немесе құпиясөз қате"
        # pattern with a captured value that is itself translated through a value-only pattern
        assert i18n.tr("В стаде 42 животных в 7 группах.") == "Табында 7 топта 42 жануар."
        # unknown text is returned unchanged (never an error, never empty)
        assert i18n.tr("Совсем новая фраза без перевода") == "Совсем новая фраза без перевода"
        # numbers / identifiers are untouched
        assert i18n.tr("KZT123456789") == "KZT123456789"
    finally:
        i18n._lang.reset(token)
    assert i18n.tr("В стаде") == "В стаде"  # Russian request: identity


def test_localize_skips_user_data_and_identifiers():
    out = i18n.localize({"status_label": "В стаде", "name": "Сухостой", "inventory_number": "1027", "notes": "В стаде",
                         "group": "Сухостой", "items": [{"label": "Удой, кг"}]}, "kk")
    assert out["status_label"] == "Табында" and out["group"] == "Суалу кезеңі" and out["items"][0]["label"] == "Сауым, кг"
    assert out["name"] == "Сухостой" and out["notes"] == "В стаде" and out["inventory_number"] == "1027"
    # a skip-key protects strings only: the nested user object of /api/auth responses is still localized
    assert i18n.localize({"user": {"username": "vet", "role_labels": ["Ветврач"]}}, "kk")["user"] == {"username": "vet", "role_labels": ["Ветеринар дәрігер"]}


def test_kazakh_suggestion_maps_back_to_russian_source():
    assert i18n.to_source_language("Қазір фермада қанша сиыр бар?") == "Сколько коров сейчас на ферме?"
    assert i18n.to_source_language("Сколько коров?") == "Сколько коров?"


def test_untranslated_phrases_are_tracked():
    token = i18n.set_lang("kk")
    try:
        misses = i18n.track_misses()
        i18n.tr("В стаде")
        i18n.tr("Фраза без шаблона")
        assert misses == ["Фраза без шаблона"]
    finally:
        i18n._lang.reset(token)


# --------------------------------------------------------------------------------------------- demo mode (unit)

def test_demo_mode_is_off_by_default_and_refused_in_production():
    s = Settings(_env_file=None)
    assert s.demo_mode is False and s.demo_login_enabled is False
    prod = Settings(_env_file=None, environment="production", demo_mode=True, jwt_secret="x" * 40, cookie_secure=True, seed_demo_users=False)
    assert any("DEMO_MODE" in p for p in prod.validate_runtime())
    assert prod.demo_login_enabled is False  # never active in production, even if misconfigured
    dev = Settings(_env_file=None, demo_mode=True)
    assert dev.demo_login_enabled is True
    assert Settings(_env_file=None, demo_mode=True, seed_demo_users=False).demo_login_enabled is False  # needs demo accounts


# --------------------------------------------------------------------------------------------- integration

@pytest.fixture(scope="module")
def client(imported):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def demo_on(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_mode", True)
    yield
    # monkeypatch restores DEMO_MODE=false


@pytest.mark.db
def test_demo_login_unavailable_when_disabled(client):
    assert client.get("/api/auth/config").json()["demo_mode"] is False
    assert client.post("/api/auth/demo-login", json={"role": "manager"}).status_code == 404


@pytest.mark.db
def test_demo_login_issues_role_session_and_keeps_rbac(client, demo_on):
    cfg = client.get("/api/auth/config").json()
    assert cfg["demo_mode"] is True and set(cfg["demo_roles"]) == {"zootech", "vet", "operator", "manager"}
    r = client.post("/api/auth/demo-login", json={"role": "operator"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["username"] == "operator" and body["user"]["roles"] == ["operator"] and body["user"]["demo_session"] is True
    h = {"Authorization": f"Bearer {body['access_token']}"}
    # backend permissions still apply: an operator cannot read diagnoses or the audit log
    assert client.get("/api/veterinary", headers=h).status_code == 403
    assert client.get("/api/audit", headers=h).status_code == 403
    assert client.get("/api/animals", headers=h).status_code == 200
    # only known roles; a username cannot be passed
    assert client.post("/api/auth/demo-login", json={"role": "admin"}).status_code == 422
    assert client.post("/api/auth/demo-login", json={"username": "manager"}).status_code == 422
    client.cookies.clear()


@pytest.mark.db
def test_demo_tokens_stop_working_when_demo_mode_is_switched_off(client, monkeypatch):
    from app.core.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "demo_mode", True)
    r = client.post("/api/auth/demo-login", json={"role": "manager"})
    access, refresh = r.json()["access_token"], r.cookies.get("lactocore_refresh")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 200
    monkeypatch.setattr(s, "demo_mode", False)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/refresh", cookies={"lactocore_refresh": refresh}).status_code == 401
    # an ordinary password session of the same account is unaffected
    r = client.post("/api/auth/login", json={"username": "manager", "password": PW})
    assert r.status_code == 200 and r.json()["user"]["demo_session"] is False
    assert client.get("/api/audit", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    client.cookies.clear()


@pytest.mark.db
def test_kazakh_responses_translate_labels_and_errors(client):
    r = client.post("/api/auth/login", json={"username": "manager", "password": "wrong-password"}, headers={"Accept-Language": "kk"})
    assert r.status_code == 401 and r.json()["detail"] == "Логин немесе құпиясөз қате"
    assert r.headers.get("content-language") == "kk"
    r = client.post("/api/auth/login", json={"username": "manager", "password": "wrong-password"})
    assert r.json()["detail"] == "Неверный логин или пароль"
    tok = client.post("/api/auth/login", json={"username": "manager", "password": PW}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    ru = client.get("/api/animals", headers=h, params={"page_size": 5}).json()
    kk = client.get("/api/animals", headers={**h, "Accept-Language": "kk"}, params={"page_size": 5}).json()
    assert [a["id"] for a in ru["items"]] == [a["id"] for a in kk["items"]]  # same data, same order
    assert [a["inventory_number"] for a in ru["items"]] == [a["inventory_number"] for a in kk["items"]]
    labels_kk = {a["status_label"] for a in kk["items"]}
    assert "В стаде" not in labels_kk and labels_kk & {"Табында", "Шықты", "Сатылды", "Іріктеп шығарылды", "Өлді"}
    client.cookies.clear()


@pytest.mark.db
def test_assistant_answers_in_kazakh_with_same_numbers(client):
    tok = client.post("/api/auth/login", json={"username": "manager", "password": PW}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    ru = client.post("/api/ai/query", headers=h, json={"question": "Сколько коров сейчас на ферме?"}).json()
    kk = client.post("/api/ai/query", headers={**h, "Accept-Language": "kk"}, json={"question": "Қазір фермада қанша сиыр бар?"}).json()
    assert ru["status"] == kk["status"] == "ok"
    assert ru["nlu"]["skill"] == kk["nlu"]["skill"]  # the Kazakh suggestion was mapped to its Russian source wording
    nums = lambda s: re.findall(r"\d[\d\s]*", s)  # noqa: E731
    assert nums(ru["text"].split("\n")[0]) == nums(kk["text"].split("\n")[0])  # calculations do not depend on language
    assert kk["language"]["requested"] == "kk" and isinstance(kk["language"]["complete"], bool)
    assert "language" not in ru
    client.cookies.clear()


# --------------------------------------------------------------------------------------------- documentation drift

def test_database_erd_matches_orm_models():
    """docs/database.md must mention every table and draw every foreign-key relationship of the SQLAlchemy models."""
    import app.models  # noqa: F401  (registers all tables)
    from app.db.session import Base

    doc = (Path(__file__).resolve().parents[2] / "docs" / "database.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", doc, re.S)
    er = "\n".join(b for b in blocks if b.lstrip().startswith("erDiagram"))
    entities = set(re.findall(r"^\s{4}(\w+) \{", er, re.M))
    rels = {frozenset((a, b)) for a, b in re.findall(r"^\s{4}(\w+) [|}o{][|o]--[o|][|{o] (\w+) :", er, re.M)}
    tables = set(Base.metadata.tables) - {"user_roles"}  # the association table is drawn as users }o--o{ roles
    assert tables - entities == set(), "tables missing from the ERD"
    assert entities - tables == set(), "ERD entities that are not ORM tables"
    missing = set()
    for t in Base.metadata.sorted_tables:
        for fk in t.foreign_keys:
            a, b = t.name, fk.column.table.name
            if fk.parent.name == "source_job_id" and "`source_job_id` → `import_jobs.id`" in doc:
                continue  # provenance link of every journal table: documented once in prose instead of 12 edges
            if t.name == "user_roles":
                a, b = "users", "roles"
            if frozenset((a, b)) not in rels and not (a == b and frozenset((a,)) in rels):
                missing.add((a, b))
    assert not missing, f"foreign keys not drawn in docs/database.md: {sorted(missing)}"
