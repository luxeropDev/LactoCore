from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import P, permissions_for
from app.core.security import decode_token
from app.db.session import get_db
from app.models import User

bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    user: User
    roles: list[str]
    permissions: set[str]

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def name(self) -> str:
        return self.user.full_name

    def has(self, perm: P | str) -> bool:
        return str(perm) in self.permissions


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется авторизация")
    try:
        data = decode_token(creds.credentials, "access")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Срок действия токена истёк") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен") from None
    if data.get("demo") and not get_settings().demo_login_enabled:
        # a session opened through the demo role selector ends when DEMO_MODE is switched off
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Демо-сессия недействительна: демо-режим отключён")
    user = db.get(User, int(data["sub"]))
    if not user or not user.is_active or user.token_version != data.get("ver"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь недоступен")
    roles = user.role_codes
    return CurrentUser(user=user, roles=roles, permissions=permissions_for(roles))


def require(*perms: P):
    """Dependency factory: user must hold ALL listed permissions."""

    def checker(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        missing = [p for p in perms if not current.has(p)]
        if missing:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Недостаточно прав: требуется {', '.join(str(m) for m in missing)}",
            )
        return current

    return checker


def client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None
