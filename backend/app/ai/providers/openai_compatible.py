"""Client for OpenAI-compatible ``/chat/completions`` endpoints (OpenAI, OpenRouter, vLLM, LM Studio, Ollama…)."""
from __future__ import annotations

import time

import httpx

from app.ai.providers.base import ProviderError, ProviderResult
from app.ai.providers.security import EndpointError, redact, validate_endpoint

MAX_RESPONSE_BYTES = 256 * 1024


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, base_url: str, model: str, api_key: str | None, timeout_s: float = 20.0, extra_headers: dict | None = None):
        self.base_url = base_url
        self.model = model
        self._key = api_key
        self.timeout_s = max(2.0, min(float(timeout_s), 60.0))
        self.extra_headers = extra_headers or {}

    def chat(self, messages: list[dict], max_tokens: int = 600, temperature: float = 0.0, json_mode: bool = False) -> ProviderResult:
        try:
            base = validate_endpoint(self.base_url)  # re-checked on every call (DNS may have changed since configuration)
        except EndpointError as e:
            raise ProviderError("ssrf", str(e)) from None
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        body: dict = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=self.timeout_s, follow_redirects=False, trust_env=False) as c:
                with c.stream("POST", f"{base}/chat/completions", headers=headers, json=body) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        raise ProviderError("http", "Провайдер вернул перенаправление — перенаправления запрещены")
                    data = b""
                    for chunk in r.iter_bytes():
                        data += chunk
                        if len(data) > MAX_RESPONSE_BYTES:
                            raise ProviderError("invalid_response", "Ответ провайдера слишком большой")
                    if r.status_code >= 400:
                        msg = {401: "ключ API отклонён", 403: "доступ запрещён", 404: "адрес или модель не найдены", 429: "превышен лимит провайдера"}
                        raise ProviderError("http", f"HTTP {r.status_code}: {msg.get(r.status_code, 'ошибка провайдера')}")
        except httpx.TimeoutException:
            raise ProviderError("timeout", f"Провайдер не ответил за {self.timeout_s:.0f} с") from None
        except httpx.HTTPError as e:
            raise ProviderError("network", redact(f"Сетевая ошибка: {type(e).__name__}", self._key)) from None
        try:
            import json

            payload = json.loads(data)
            text = payload["choices"][0]["message"]["content"] or ""
        except Exception:
            raise ProviderError("invalid_response", "Ответ провайдера не в формате chat/completions") from None
        return ProviderResult(text=text, latency_ms=int((time.monotonic() - t0) * 1000), model=self.model)
