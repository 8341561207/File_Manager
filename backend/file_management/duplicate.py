"""SHA-256 duplicate lookup with explicit, caller-selected scope."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.database.models.files import File

def find_duplicate(db: Session, file_hash: str, *, client_id=None, file_type: str | None = None) -> File | None:
    query = select(File).where(File.file_hash == file_hash)
    if client_id is not None:
        query = query.where(File.client_id == client_id)
    if file_type is not None:
        query = query.where(File.file_type == file_type)
    return db.scalar(query.order_by(File.created_at.asc()).limit(1))
