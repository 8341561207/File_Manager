"""Append-only audit event persistence and read helpers."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models.audit_logs import AuditLog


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


async def list_audit_events(db: AsyncSession, *, client_id=None, limit: int = 100) -> list[AuditLog]:
    safe_limit = min(max(limit, 1), 500)
    query = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.audit_id.desc()).limit(safe_limit)
    if client_id is not None:
        query = query.where(AuditLog.client_id == client_id)
    return list((await db.scalars(query)).all())
