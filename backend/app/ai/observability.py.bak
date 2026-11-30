"""AI observability: one structured trace per question, persisted in ``ai_query_logs`` and logged as JSON.

Recorded: configured/used mode, NLU skill + confidence + decision + alternatives, entities (no free
text beyond what the NLU extracted), context use, validated query plans (subject sets as counts),
datasets/tables, ML models and versions, provider calls (latency, errors, fallbacks), status and
latency. Never recorded: API keys, passwords, result rows. The question itself is kept truncated
(300 characters) in the database for the user's own history; the stdout log has only its hash.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("lactocore.ai.trace")


@dataclass
class Trace:
    question: str
    t0: float = field(default_factory=time.monotonic)
    mode_configured: str = "local"
    mode_used: str = "local"
    nlu: dict | None = None
    context: dict = field(default_factory=dict)
    plans: list[dict] = field(default_factory=list)
    validation: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    models: list[dict] = field(default_factory=list)
    provider: list[dict] = field(default_factory=list)
    fallback: str | None = None
    status: str = "ok"
    error: str | None = None
    rows: int | None = None
    steps: dict[str, int] = field(default_factory=dict)
    _last: float = field(default_factory=time.monotonic)

    def step(self, name: str) -> None:
        now = time.monotonic()
        self.steps[name] = int((now - self._last) * 1000)
        self._last = now

    @property
    def duration_ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000)

    def to_dict(self) -> dict[str, Any]:
        return {"mode_configured": self.mode_configured, "mode_used": self.mode_used, "nlu": self.nlu, "context": self.context,
                "plans": self.plans[:6], "validation": self.validation[:10], "tables": sorted(set(self.tables)), "models": self.models,
                "provider": self.provider, "fallback": self.fallback, "status": self.status, "error": self.error, "rows": self.rows,
                "steps_ms": self.steps, "duration_ms": self.duration_ms}

    def emit(self) -> None:
        d = self.to_dict()
        d["question_sha"] = hashlib.sha256(self.question.encode()).hexdigest()[:12]
        d["question_len"] = len(self.question)
        if d.get("nlu"):
            d["nlu"] = {k: d["nlu"].get(k) for k in ("skill", "confidence", "decision")}
        d.pop("plans", None)
        log.info("ai.trace %s", json.dumps(d, ensure_ascii=False, default=str))
