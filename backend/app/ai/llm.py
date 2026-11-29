"""Optional LLM provider abstraction (OpenAI / OpenRouter / any OpenAI-compatible API).

The model receives ONLY the question and the catalogue of intents the user is allowed to
run — never the database schema, data rows or credentials — and must answer with JSON
``{"intent": "...", "params": {...}}``. Its output is validated by Pydantic before use.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import get_settings

log = logging.getLogger("boviid.ai")

DEFAULT_BASE = {"openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1"}

SYSTEM = """Ты — модуль разбора запросов системы учёта КРС LactoCore. Твоя единственная задача — сопоставить вопрос пользователя
с одним намерением (intent) из каталога и заполнить его параметры. Не придумывай намерения и параметры вне каталога.
Если вопрос не соответствует ни одному намерению, требует прогноза, диагноза или изменения данных — верни {"intent": "unknown"}.
Ответ строго в формате JSON без пояснений: {"intent": "<имя>", "params": {...}}."""


class LLMProvider:
    def __init__(self):
        s = get_settings()
        self.provider = s.ai_provider
        self.model = s.ai_model
        self.key = s.ai_api_key
        self.base = (s.ai_base_url or DEFAULT_BASE.get(s.ai_provider) or "").rstrip("/")
        self.timeout = s.ai_timeout_seconds

    @property
    def enabled(self) -> bool:
        return bool(self.key and self.base and self.provider != "none")

    def extract_intent(self, question: str, catalog: list[dict], as_of: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({"catalog": catalog, "data_as_of": as_of, "question": question}, ensure_ascii=False)},
        ]
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        if self.provider == "openrouter":
            headers["X-Title"] = "LactoCore"
        body = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": 200, "response_format": {"type": "json_object"}}
        try:
            r = httpx.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=self.timeout)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", content, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # network / provider errors fall back to rules
            log.warning("LLM intent extraction failed: %s", e)
            return None
