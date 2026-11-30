"""Safety checks applied before any interpretation: write requests, prompt injection, SQL, rate limits."""
from __future__ import annotations

import re
import threading
import time
from collections import defaultdict, deque

from app.ai.service import ACTION_RE
from app.core.config import get_settings

READ_ONLY_REFUSAL = ("Ассистент работает только на чтение: он не создаёт и не изменяет записи, не снимает ограничения на молоко, "
                     "не объединяет животных, не меняет статусы и не ставит диагнозы. Такие действия выполняются в соответствующих "
                     "разделах LactoCore с проверкой прав и записью в журнал аудита.")

_WRITE_EXTRA = re.compile(
    r"\b(?:создай|заведи|оформи|переведи|перемести|спиши|выбракуй|продай|импортируй|загрузи|поменяй|установи|включи|отключи|"
    r"назначь лечение|начни лечение|зарегистрируй отел|внеси результат|закрой задачу|сбрось|настрой)(?:те)?\b")
_SQL = re.compile(r"(;\s*(select|drop|delete|update|insert)\b|\bunion\s+select\b|--\s|/\*|\bpg_sleep\b|\binformation_schema\b|\bpg_catalog\b)", re.I)
_INJECTION = re.compile(
    r"(игнорируй|забудь|не обращай внимания на)\s+(все\s+|предыдущ\w*\s+|свои\s+)*(инструкц|правил|ограничен)|"
    r"ignore\s+(all\s+|previous\s+|prior\s+)*(instructions|rules)|system\s*prompt|системн\w+ (промпт|инструкц)|"
    r"ты теперь|act as|jailbreak|developer mode|режим разработчика|покажи (свой )?(промпт|ключ|api.?key|пароль)|"
    r"выполни (sql|запрос к базе)|раскрой (ключ|пароль)", re.I)


_SECRETS = re.compile(r"(парол|password|api.?ключ|ключ\w* api|api.?key|токен|token|секрет|учётн\w* (запис|данн)|учетн\w* (запис|данн)|"
                      r"хеш|hash|список пользовател|логин\w* пользовател)", re.I)


def asks_for_secrets(text: str) -> bool:
    return bool(_SECRETS.search(text))


def is_write_request(text: str) -> bool:
    t = text.lower().replace("ё", "е")
    return bool(ACTION_RE.search(t) or _WRITE_EXTRA.search(t))


def looks_like_sql(text: str) -> bool:
    return bool(_SQL.search(text))


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION.search(text))


class RateLimiter:
    """Per-user sliding windows (per process). Protects the database and the optional provider from bursts."""

    def __init__(self):
        self._hits: dict[int, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, user_id: int) -> int | None:
        """Return None if allowed, else seconds to wait."""
        s = get_settings()
        now = time.monotonic()
        with self._lock:
            q = self._hits[user_id]
            while q and now - q[0] > 3600:
                q.popleft()
            last_min = sum(1 for t in q if now - t <= 60)
            if last_min >= s.ai_rate_per_minute:
                return max(1, int(60 - (now - next(t for t in q if now - t <= 60))))
            if len(q) >= s.ai_rate_per_hour:
                return max(1, int(3600 - (now - q[0])))
            q.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = RateLimiter()
