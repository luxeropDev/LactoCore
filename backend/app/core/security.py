from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from app.core.config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode())
    except ValueError:
        return False


def _encode(payload: dict[str, Any], ttl: timedelta) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    body = {**payload, "iat": now, "exp": now + ttl, "jti": secrets.token_hex(8)}
    return jwt.encode(body, s.jwt_secret, algorithm=s.jwt_algorithm)


def create_access_token(user_id: int, roles: list[str], token_version: int, demo: bool = False) -> str:
    s = get_settings()
    payload = {"sub": str(user_id), "roles": roles, "typ": "access", "ver": token_version}
    if demo:
        payload["demo"] = True  # issued by the password-less demo role selector (see DEMO_MODE)
    return _encode(payload, timedelta(minutes=s.access_token_minutes))


def create_refresh_token(user_id: int, token_version: int, demo: bool = False) -> str:
    s = get_settings()
    payload = {"sub": str(user_id), "typ": "refresh", "ver": token_version}
    if demo:
        payload["demo"] = True
    return _encode(payload, timedelta(days=s.refresh_token_days))


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    s = get_settings()
    data = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    if data.get("typ") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return data
