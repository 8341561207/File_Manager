"""Explicit JSONB record persistence primitives.

Callers decide when records should be persisted; this module does not choose a
submission append/replace policy or a business-record uniqueness key.
"""
from typing import Any, Iterable
from sqlalchemy.orm import Session
from backend.database.models.client_records import ClientRecord

def persist_records(db: Session, *, client_id, file_id, records: Iterable[dict[str, Any]]) -> int:
    """Insert the supplied records as-is and return the inserted count."""
    rows = [ClientRecord(client_id=client_id, file_id=file_id, record_data=row) for row in records]
    if rows:
        db.add_all(rows)
        db.flush()
    return len(rows)
