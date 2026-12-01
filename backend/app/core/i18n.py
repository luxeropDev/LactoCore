"""Response localization (Russian → Kazakh).

Russian is the source language of every server-generated text: status labels, data-quality rule titles,
task explanations, error messages and assistant answers. The UI sends ``Accept-Language: kk`` when the
Kazakh interface is active; :class:`LocalizationMiddleware` then rewrites JSON responses through the
catalogue in ``app/core/locales/kk.json``.

Design rules
- Presentation only: stored values, identifiers, codes, SQL and calculations never change. Business logic
  always runs in Russian/neutral codes; translation happens at the HTTP edge.
- Exact entries translate whole strings (labels, fixed messages). Entries with ``{placeholders}`` are
  patterns: ``"В стаде {n} животных"`` translates ``"В стаде 42 животных"``; captured values are themselves
  translated when they are known labels.
- Unknown strings pass through unchanged — a missing translation is visible Russian text, never an error.
- Free-text and identifier fields (names, notes, numbers, SQL, raw source values) are never touched.
"""
from __future__ import annotations

import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any

SUPPORTED = ("ru", "kk")
DEFAULT_LANG = "ru"
_lang: ContextVar[str] = ContextVar("lactocore_lang", default=DEFAULT_LANG)
_CYR = re.compile(r"[А-Яа-яЁё]")
_PH = re.compile(r"\{(\w+)\}")

# Keys whose values are user data / identifiers / technical text: never translated.
SKIP_KEYS = frozenset({
    "name", "full_name", "username", "user", "user_name", "created_by", "created_by_name", "closed_by_name", "resolved_by_name",
    "updated_by", "trained_by", "deployed_by", "inventory_number", "inzh", "inzh_raw", "inventory", "foreign_id", "notes", "note",
    "comment", "resolution_note", "close_note", "raw", "sql", "question", "query", "filename", "sheet", "sheet_name", "source_sheet",
    "value_raw", "ref", "mother_ref_raw", "father_ref_raw", "basis", "medication", "dose", "treatment", "veterinarian", "technician",
    "responsible", "destination", "examiner", "conversation_id", "id", "code", "token", "public_token", "path", "href", "url",
    "base_url", "model", "provider_model", "key_hint", "fingerprint", "action", "entity", "entity_type", "ip", "header", "headers",
})
# Keys whose values are generated sentences (patterns are tried only here — they are the expensive part).
PATTERN_KEYS = frozenset({
    "title", "description", "suggested_action", "reason", "text", "message", "detail", "stage", "error", "label", "hint",
    "headline", "findings", "caveats", "followups", "recommendations", "because", "claim", "rule", "subtitle", "status_text",
    "summary_text", "period", "period_label", "methodology", "purpose", "limitations", "notes_text", "problems", "warning",
    "warnings", "content", "question_text", "options", "suggestions", "examples", "items", "category_label", "explanation",
})


def get_lang() -> str:
    return _lang.get()


def set_lang(lang: str):
    return _lang.set(lang if lang in SUPPORTED else DEFAULT_LANG)


def parse_accept_language(header: str | None) -> str:
    """``kk``, ``kk-KZ`` or ``kz`` first → Kazakh; anything else → Russian (the source language)."""
    if not header:
        return DEFAULT_LANG
    first = header.split(",")[0].strip().lower()
    return "kk" if first.startswith(("kk", "kz")) else DEFAULT_LANG


@lru_cache
def _catalog() -> tuple[dict[str, str], list[tuple[re.Pattern, str]], list[tuple[re.Pattern, str]], dict[str, str]]:
    """(exact, sentence patterns, value-only patterns, reverse kk→ru map for exact entries)."""
    path = Path(__file__).with_name("locales") / "kk.json"
    data: dict[str, str] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    exact: dict[str, str] = {}
    patterns: list[tuple[re.Pattern, str]] = []
    value_patterns: list[tuple[re.Pattern, str]] = []
    for ru, kk in data.items():
        if ru.startswith("_"):
            continue  # comments / metadata
        value_only = ru.startswith("@v:")
        ru = ru[3:] if value_only else ru
        if not _PH.search(ru):
            exact[ru] = kk
            continue
        parts = _PH.split(ru)  # literal, name, literal, name, …
        rx = "".join(re.escape(p) if i % 2 == 0 else f"(?P<{p}>.+?)" for i, p in enumerate(parts))
        (value_patterns if value_only else patterns).append((re.compile(rf"^{rx}$", re.S), kk))
    # longer (more specific) patterns first
    patterns.sort(key=lambda p: -len(p[0].pattern))
    value_patterns.sort(key=lambda p: -len(p[0].pattern))
    reverse = {kk.casefold().strip(" .?!"): ru for ru, kk in exact.items()}
    return exact, patterns, value_patterns, reverse


_misses: ContextVar[list[str] | None] = ContextVar("lactocore_i18n_misses", default=None)


def track_misses() -> list[str]:
    """Start collecting strings that stayed untranslated in this context (used to flag partial translations)."""
    lst: list[str] = []
    _misses.set(lst)
    return lst


def _value(v: str, exact: dict[str, str], value_patterns) -> str:
    if v in exact:
        return exact[v]
    for rx, kk in value_patterns:
        m = rx.match(v)
        if m:
            return kk.format(**{k: exact.get(x, x) for k, x in m.groupdict().items()})
    return v


def tr(text: str, lang: str | None = None, *, patterns: bool = True) -> str:
    """Translate one server-generated string into the request language (identity for Russian)."""
    lang = lang or get_lang()
    if lang == DEFAULT_LANG or not text or not _CYR.search(text):
        return text
    exact, pats, value_pats, _rev = _catalog()
    hit = exact.get(text)
    if hit is not None:
        return hit
    stripped = text.strip()
    if stripped != text and stripped in exact:
        return text.replace(stripped, exact[stripped])
    if patterns:
        for rx, kk in pats:
            m = rx.match(text)
            if m:
                return kk.format(**{k: _value(v, exact, value_pats) for k, v in m.groupdict().items()})
    misses = _misses.get()
    if misses is not None:
        misses.append(text)
    return text


def to_source_language(question: str) -> str:
    """Kazakh wording of a known question (suggestions, follow-ups) → its Russian source for the Russian-language NLU.

    Free-form Kazakh questions are returned unchanged (the local NLU understands Russian only).
    """
    if not _CYR.search(question or ""):
        return question
    return _catalog()[3].get(question.casefold().strip(" .?!"), question)


def localize(obj: Any, lang: str | None = None, key: str | None = None) -> Any:
    """Translate the strings of a JSON-like structure in place-safe fashion (returns a new structure)."""
    lang = lang or get_lang()
    if lang == DEFAULT_LANG:
        return obj
    if isinstance(obj, str):
        if key in SKIP_KEYS:
            return obj
        return tr(obj, lang, patterns=key in PATTERN_KEYS or key is None)
    if isinstance(obj, list):
        return [localize(x, lang, key) for x in obj]
    if isinstance(obj, dict):
        # skip-keys protect string values (names, identifiers); nested objects under such keys are still localized
        return {k: (v if k in SKIP_KEYS and isinstance(v, str) else localize(v, lang, k if isinstance(k, str) else key))
                for k, v in obj.items()}
    return obj


class LocalizationMiddleware:
    """ASGI middleware: sets the request language and localizes JSON responses for the Kazakh UI.

    Binary responses (PDF, XLSX, images) and Russian requests are passed through untouched.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        lang = parse_accept_language(headers.get(b"accept-language", b"").decode("latin-1"))
        token = set_lang(lang)
        try:
            if lang == DEFAULT_LANG:
                return await self.app(scope, receive, send)
            start: dict | None = None
            chunks: list[bytes] = []

            async def capture(message):
                nonlocal start
                if message["type"] == "http.response.start":
                    ctype = dict(message.get("headers") or []).get(b"content-type", b"")
                    if not ctype.startswith(b"application/json"):
                        start = None
                        await send(message)
                        return
                    start = message
                    return
                if message["type"] == "http.response.body" and start is not None:
                    chunks.append(message.get("body", b""))
                    if message.get("more_body"):
                        return
                    body = b"".join(chunks)
                    try:
                        body = json.dumps(localize(json.loads(body), lang), ensure_ascii=False).encode()
                    except ValueError:
                        pass
                    hdrs = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                    hdrs.append((b"content-length", str(len(body)).encode()))
                    hdrs.append((b"content-language", lang.encode()))
                    await send({**start, "headers": hdrs})
                    await send({"type": "http.response.body", "body": body})
                    return
                await send(message)

            return await self.app(scope, receive, capture)
        finally:
            _lang.reset(token)
