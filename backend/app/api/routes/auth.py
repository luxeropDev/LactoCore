from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import CurrentUser, bearer, client_ip, get_current_user
from app.core.permissions import ROLE_LABELS, Role, permissions_for
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.db.session import get_db
from app.models import AuditLog, User
from app.services.audit import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])
REFRESH_COOKIE = "lactocore_refresh"
LEGACY_REFRESH_COOKIE = "boviid_refresh"  # pre-rename name: still accepted so existing sessions survive the upgrade

# Brute-force throttle. Failed logins are already written to the audit log, so the counter lives in PostgreSQL
# and is shared by every API process/replica (an in-memory dict would only protect one worker).
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 8


def _recent_failures(db: Session, username: str, ip: str | None) -> int:
    since = datetime.now(UTC) - timedelta(seconds=LOGIN_WINDOW_SECONDS)
    stmt = select(func.count(AuditLog.id)).where(AuditLog.action == "auth.login_failed", AuditLog.created_at >= since,
                                                 AuditLog.meta["username"].as_string() == username[:64])
    stmt = stmt.where(AuditLog.ip == ip) if ip else stmt.where(AuditLog.ip.is_(None))
    return db.scalar(stmt) or 0


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


def user_payload(user: User, demo: bool = False) -> dict:
    roles = user.role_codes
    return {
        "id": user.id, "username": user.username, "full_name": user.full_name, "position": user.position,
        "roles": roles, "role_labels": [ROLE_LABELS[Role(r)] for r in roles if r in Role._value2member_map_],
        "permissions": sorted(permissions_for(roles)), "demo_session": demo,
    }


def _set_refresh(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(REFRESH_COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="strict", path="/api/auth",
                    max_age=s.refresh_token_days * 86400)


@router.post("/login", summary="Вход по логину и паролю")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    uname = body.username.strip().lower()
    ip = client_ip(request)
    if _recent_failures(db, uname, ip) >= LOGIN_MAX_FAILURES:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Слишком много попыток входа. Повторите через несколько минут.")
    user = db.scalar(select(User).where(User.username == uname))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        audit(db, None, "auth.login_failed", "user", None, {"username": uname[:64]}, ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")
    user.last_login_at = datetime.now(UTC)
    audit(db, user, "auth.login", "user", user.id, None, client_ip(request))
    db.commit()
    _set_refresh(response, create_refresh_token(user.id, user.token_version))
    return {"access_token": create_access_token(user.id, user.role_codes, user.token_version), "token_type": "bearer",
            "expires_in": get_settings().access_token_minutes * 60, "user": user_payload(user)}


@router.post("/refresh", summary="Обновить access-токен по refresh-cookie")
def refresh(response: Response, db: Session = Depends(get_db), lactocore_refresh: str | None = Cookie(default=None),
            boviid_refresh: str | None = Cookie(default=None)):
    token = lactocore_refresh or boviid_refresh
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Нет активной сессии")
    if boviid_refresh:
        response.delete_cookie(LEGACY_REFRESH_COOKIE, path="/api/auth")  # migrated to the new name below
    try:
        data = decode_token(token, "refresh")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия истекла") from None
    user = db.get(User, int(data["sub"]))
    if not user or not user.is_active or user.token_version != data.get("ver"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия недействительна")
    demo = bool(data.get("demo"))
    if demo and not get_settings().demo_login_enabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Демо-сессия недействительна: демо-режим отключён")
    _set_refresh(response, create_refresh_token(user.id, user.token_version, demo))  # rotate (a demo session stays a demo session)
    return {"access_token": create_access_token(user.id, user.role_codes, user.token_version, demo), "token_type": "bearer",
            "expires_in": get_settings().access_token_minutes * 60, "user": user_payload(user, demo)}


@router.post("/logout", summary="Выход (отзыв всех токенов пользователя)")
def logout(response: Response, request: Request, current: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    current.user.token_version += 1  # invalidates all issued access/refresh tokens
    audit(db, current, "auth.logout", "user", current.id, None, client_ip(request))
    db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    response.delete_cookie(LEGACY_REFRESH_COOKIE, path="/api/auth")
    return {"ok": True}


@router.get("/config", summary="Публичные параметры входа (демо-учётные записи, демо-режим с выбором роли)")
def auth_config():
    s = get_settings()
    return {"demo_users": s.demo_users_enabled, "demo_mode": s.demo_login_enabled,
            "demo_roles": [r.value for r in DEMO_ACCOUNTS] if s.demo_login_enabled else [], "app": "LactoCore"}


# Demo role selector → fixed, pre-seeded demo account. The client chooses a *role*, never a username, so the endpoint
# cannot be used to sign in as any other user; the account's real roles and the normal RBAC apply to every request.
DEMO_ACCOUNTS: dict[Role, str] = {Role.ZOOTECH: "zootech", Role.VET: "vet", Role.OPERATOR: "operator", Role.MANAGER: "manager"}


class DemoLoginIn(BaseModel):
    role: Role


@router.post("/demo-login", summary="Демо-режим: вход по выбору роли без пароля (только при DEMO_MODE=true вне production)")
def demo_login(body: DemoLoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not get_settings().demo_login_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Демо-режим отключён")
    user = db.scalar(select(User).where(User.username == DEMO_ACCOUNTS[body.role]))
    if not user or not user.is_active or body.role.value not in user.role_codes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Демо-роль недоступна")
    user.last_login_at = datetime.now(UTC)
    audit(db, user, "auth.demo_login", "user", user.id, {"role": body.role.value}, client_ip(request))
    db.commit()
    _set_refresh(response, create_refresh_token(user.id, user.token_version, demo=True))
    return {"access_token": create_access_token(user.id, user.role_codes, user.token_version, demo=True), "token_type": "bearer",
            "expires_in": get_settings().access_token_minutes * 60, "user": user_payload(user, demo=True)}


@router.get("/me", summary="Текущий пользователь и его права")
def me(current: CurrentUser = Depends(get_current_user), creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
    demo = bool(creds and decode_token(creds.credentials, "access").get("demo"))
    return user_payload(current.user, demo)
