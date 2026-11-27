from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(
    db: Session,
    actor: Any | None,
    action: str,
    entity_type: str | None = None,
    entity_id: Any = None,
    meta: dict | None = None,
    ip: str | None = None,
) -> None:
    """Append an audit entry. ``actor`` is a CurrentUser, User or None (system)."""
    user = getattr(actor, "user", actor)
    db.add(
        AuditLog(
            user_id=getattr(user, "id", None),
            username=getattr(user, "username", None) or "system",
            action=action,
            entity_type=entity_type,
            entity_id=None if entity_id is None else str(entity_id),
            meta=meta,
            ip=ip,
        )
    )
