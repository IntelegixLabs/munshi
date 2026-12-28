"""Audit trail (requirement 4.10).

``record_audit`` adds one ``audit_log`` row to the caller's session. It does not commit,
so the entry is saved in the same transaction as the change it describes: both are kept
or both are rolled back. The ``at`` time is filled in by the database.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record_audit(
    session: Session,
    user: User,
    action: str,
    entity: str,
    entity_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Record that ``user`` did ``action`` to ``entity`` (for example ``party.update``).

    ``detail`` must hold JSON-safe values. Never put passwords, tokens or API keys in it.
    """
    return record_audit_for(session, user.shop_id, user.id, action, entity, entity_id, detail)


def record_audit_for(
    session: Session,
    shop_id: int,
    user_id: int | None,
    action: str,
    entity: str,
    entity_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Like ``record_audit`` for code that has ids and no ``User`` object (background tasks).

    ``user_id`` is ``None`` when the system acts alone.
    """
    entry = AuditLog(
        shop_id=shop_id,
        user_id=user_id,
        action=action,
        entity=entity,
        entity_id=entity_id,
        detail_json=detail,
    )
    session.add(entry)
    session.flush()
    return entry
