"""Safe append-only audit event writer."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models.audit_logs import AuditLog


ALLOWED_AUDIT_DETAIL_KEYS = {
    "file_id",
    "standard_version_id",
    "expected_current_file_id",
    "expected_current_version_id",
    "activated_standard_version_id",
    "activation_outcome",
    "file_format",
    "permission",
    "roles",
    "outcome",
    "error_code",
}


def sanitize_audit_details(details: Mapping[str, object] | None) -> dict:
    """Allow structured scalar/list details while removing sensitive fields."""

    if details is None:
        return {}

    safe: dict = {}
    for key, value in details.items():
        normalized_key = str(key).lower()
        if normalized_key not in ALLOWED_AUDIT_DETAIL_KEYS:
            continue
        if isinstance(value, Mapping):
            nested = sanitize_audit_details(value)
            if nested:
                safe[str(key)] = nested
        elif isinstance(value, (str, int, float, bool, type(None), list, tuple)):
            safe[str(key)] = value
    return safe


async def record_audit_event(
    db: AsyncSession,
    *,
    actor_id: UUID | None,
    actor_role: str | None,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    client_id: UUID | None = None,
    details: Mapping[str, object] | None = None,
    review_decision_id: UUID | None = None,
    activation_version_id: UUID | None = None,
) -> AuditLog:
    """Add an append-only event to the current transaction."""

    row = AuditLog(
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        client_id=client_id,
        review_decision_id=review_decision_id,
        activation_version_id=activation_version_id,
        details=sanitize_audit_details(details),
    )
    db.add(row)
    await db.flush()
    return row
