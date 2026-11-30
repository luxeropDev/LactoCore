"""Conversation and context management.

A conversation belongs to one user (every lookup is filtered by ``user_id``). Its *context* is a
small, explicitly structured state — not the chat transcript:

    skill, period, subject (animal set as ids or registry filters), animal (one), group,
    dataset, plan (compact), comparison, methodology/evidence of the last answer, turn count.

Bounds: at most ``MAX_SUBJECT_IDS`` ids, ``MAX_MESSAGES`` stored messages per conversation (oldest
pruned), and the context expires after ``CONTEXT_TTL_MINUTES`` of inactivity (the history remains
visible, but references like «у них» are no longer resolved). The context never grants access: a
subject set is only a filter, re-applied through the executor with the current user's permissions.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import AIConversation, AIMessage

CONTEXT_TTL_MINUTES = 30
MAX_SUBJECT_IDS = 2000
MAX_MESSAGES = 200
MAX_STORED_ROWS = 50
MAX_CONVERSATIONS_PER_USER = 100


@dataclass
class ContextState:
    skill: str | None = None
    period: dict | None = None
    subject: dict | None = None          # result set of the last answer: {"ids": [...]} or {"filters": [...]} + "label"
    scope: dict | None = None            # subject the last query was restricted to (kept when the skill is inherited)
    animal: dict | None = None           # {"id", "label"}
    group: str | None = None
    dataset: str | None = None
    plan: dict | None = None
    comparison: bool = False
    methodology: str | None = None
    evidence: list[dict] = field(default_factory=list)
    entities: dict = field(default_factory=dict)
    turn: int = 0
    updated_at: str | None = None

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ("subject", "scope"):
            if d.get(k) and d[k].get("ids") is not None:
                d[k]["ids"] = d[k]["ids"][:MAX_SUBJECT_IDS]
        d["evidence"] = d["evidence"][:12]
        return d

    @staticmethod
    def from_json(d: dict | None) -> ContextState:
        if not d:
            return ContextState()
        known = {k: v for k, v in d.items() if k in ContextState.__dataclass_fields__}
        return ContextState(**known)

    def expired(self, now: datetime | None = None) -> bool:
        if not self.updated_at:
            return False
        now = now or datetime.now(UTC)
        return now - datetime.fromisoformat(self.updated_at) > timedelta(minutes=CONTEXT_TTL_MINUTES)

    @property
    def empty(self) -> bool:
        return self.skill is None


def get_conversation(db: Session, user_id: int, conversation_id: str) -> AIConversation:
    conv = db.get(AIConversation, conversation_id)
    if not conv or conv.user_id != user_id:  # isolation: another user's id behaves exactly like a missing one
        raise HTTPException(404, "Диалог не найден")
    return conv


def create_conversation(db: Session, user_id: int, title: str) -> AIConversation:
    conv = AIConversation(id=str(uuid.uuid4()), user_id=user_id, title=(title.strip() or "Новый диалог")[:200], state=None, message_count=0)
    db.add(conv)
    db.flush()
    # bound the number of stored threads per user
    ids = [i for (i,) in db.execute(select(AIConversation.id).where(AIConversation.user_id == user_id)
                                    .order_by(AIConversation.updated_at.desc()).offset(MAX_CONVERSATIONS_PER_USER))]
    if ids:
        db.execute(delete(AIConversation).where(AIConversation.id.in_(ids)))
    return conv


def add_message(db: Session, conv: AIConversation, role: str, content: str, payload: dict | None = None) -> AIMessage:
    if payload:
        payload = _cap_payload(payload)
    m = AIMessage(conversation_id=conv.id, role=role, content=content[:20000], payload=payload)
    db.add(m)
    conv.message_count = (conv.message_count or 0) + 1
    conv.updated_at = datetime.now(UTC)
    db.flush()
    n = db.scalar(select(func.count(AIMessage.id)).where(AIMessage.conversation_id == conv.id))
    if n and n > MAX_MESSAGES:
        old = [i for (i,) in db.execute(select(AIMessage.id).where(AIMessage.conversation_id == conv.id)
                                        .order_by(AIMessage.id).limit(n - MAX_MESSAGES))]
        db.execute(delete(AIMessage).where(AIMessage.id.in_(old)))
    return m


def _cap_payload(p: dict) -> dict:
    p = dict(p)
    blocks = []
    for b in p.get("blocks") or []:
        if b.get("type") == "table" and len(b.get("rows") or []) > MAX_STORED_ROWS:
            b = {**b, "rows": b["rows"][:MAX_STORED_ROWS], "stored_truncated": True}
        blocks.append(b)
    p["blocks"] = blocks
    for k in ("rows",):
        if isinstance(p.get(k), list) and len(p[k]) > MAX_STORED_ROWS:
            p[k] = p[k][:MAX_STORED_ROWS]
    p.pop("sql_full", None)
    return p


def save_state(conv: AIConversation, st: ContextState) -> None:
    st.updated_at = datetime.now(UTC).isoformat()
    conv.state = st.to_json()


def clear(db: Session, conv: AIConversation) -> None:
    db.execute(delete(AIMessage).where(AIMessage.conversation_id == conv.id))
    conv.state = None
    conv.message_count = 0


def subject_from_rows(rows: list[dict], label: str) -> dict | None:
    ids = [r["animal_id"] for r in rows if isinstance(r.get("animal_id"), int)]
    if not ids:
        return None
    return {"ids": list(dict.fromkeys(ids))[:MAX_SUBJECT_IDS], "label": label}


def conversation_view(db: Session, conv: AIConversation) -> dict[str, Any]:
    msgs = db.scalars(select(AIMessage).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.id)).all()
    st = ContextState.from_json(conv.state)
    return {"id": conv.id, "title": conv.title, "created_at": conv.created_at.isoformat() if conv.created_at else None,
            "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
            "context": {"active": not st.empty and not st.expired(), "skill": st.skill, "subject": (st.subject or {}).get("label"),
                        "animal": (st.animal or {}).get("label"), "period": (st.period or {}).get("label"), "group": st.group},
            "messages": [{"id": m.id, "role": m.role, "content": m.content, "payload": m.payload,
                          "at": m.created_at.isoformat() if m.created_at else None} for m in msgs]}
