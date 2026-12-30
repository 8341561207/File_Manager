"""Append-only audit event persistence and read helpers."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models.audit_logs import AuditLog
from backend.database.models.clients import Client
from backend.database.models.users import User


async def record_audit_event(
    db: AsyncSession,
    *,
    actor_user_id=None,
    client_id=None,
    action: str,
    entity_type: str,
    entity_id=None,
    details: dict | None = None,
) -> AuditLog:
    """Stage a safe metadata-only audit event in the caller's transaction."""
    row = AuditLog(
        actor_user_id=actor_user_id,
        client_id=client_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )
    db.add(row)
    await db.flush()
    return row


async def list_audit_events(db: AsyncSession, *, client_id=None, limit: int = 100) -> list[dict]:
    safe_limit = min(max(limit, 1), 500)
    query = (
        select(
            AuditLog,
            User.username,
            User.email,
            Client.client_name,
            Client.client_prefix,
        )
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .outerjoin(Client, Client.client_id == AuditLog.client_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.audit_id.desc())
        .limit(safe_limit)
    )
    if client_id is not None:
        query = query.where(AuditLog.client_id == client_id)
    rows = (await db.execute(query)).all()
    return [
        {
            "audit_id": audit.audit_id,
            "actor_user_id": audit.actor_user_id,
            "actor_username": actor_username,
            "actor_email": actor_email,
            "client_id": audit.client_id,
            "client_name": client_name,
            "client_prefix": client_prefix,
            "action": audit.action,
            "entity_type": audit.entity_type,
            "entity_id": audit.entity_id,
            "details": audit.details,
            "created_at": audit.created_at,
        }
        for audit, actor_username, actor_email, client_name, client_prefix in rows
    ]
