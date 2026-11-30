"""Provider abstraction for an OPTIONAL external language model.

The external model is an assistant to the local pipeline, never its authority. It may
  * propose an interpretation (a skill name from the allowlist + typed entities) when the local NLU
    is unsure (hybrid) or for every question (external mode), and
  * rephrase an answer that the local composer already built from verified data.
Its output is validated: the interpretation goes through the same entity checks, query-plan
validation and RBAC as local results; a rephrased answer is rejected if it contains numbers
that are not in the verified facts. It never receives credentials, SQL or the database schema.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # disabled | config | ssrf | timeout | http | invalid_response | network


@dataclass
class ProviderResult:
    text: str
    latency_ms: int
    model: str


class ChatProvider(Protocol):
    name: str
    model: str

    def chat(self, messages: list[dict], max_tokens: int = 600, temperature: float = 0.0, json_mode: bool = False) -> ProviderResult: ...
