"""Append-only, hash-chained audit log. Details must never contain data values."""

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import now
from app.models import AuditLog, dumps

GENESIS = "0" * 64


def _hash(prev: str, entry: AuditLog) -> str:
    parts = [prev, entry.occurred_at, entry.actor_type, entry.actor_user_id, entry.action,
             entry.entity_type, entry.entity_id, entry.detail_json]
    return hashlib.sha256(dumps(parts).encode()).hexdigest()


def record(db: Session, action: str, entity_type: str, entity_id: int | None = None,
           user_id: int | None = None, detail: dict[str, Any] | None = None) -> None:
    """Add an entry to the caller's transaction. Requires a write session, whose BEGIN IMMEDIATE
    guarantees that no other writer can extend the chain in between."""
    if not db.connection().get_execution_options().get("immediate"):
        raise RuntimeError("audit.record needs a write session")
    db.flush()
    prev = db.scalar(select(AuditLog.entry_hash).order_by(AuditLog.id.desc()).limit(1)) or GENESIS
    entry = AuditLog(
        occurred_at=now(), actor_type="USER" if user_id else "SYSTEM", actor_user_id=user_id, action=action,
        entity_type=entity_type, entity_id=entity_id, detail_json=dumps(detail) if detail else None,
        prev_hash=prev,
    )
    entry.entry_hash = _hash(prev, entry)
    db.add(entry)
    db.flush()


def verify_chain(db: Session) -> int | None:
    """Id of the first entry that does not match the chain, or None when intact."""
    prev = GENESIS
    for entry in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        if entry.prev_hash != prev or entry.entry_hash != _hash(prev, entry):
            return entry.id
        prev = entry.entry_hash
    return None
