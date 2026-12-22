"""Shared file-management contracts consumed by Member 2."""
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict
from backend.contracts.common import FileType

class FileContext(BaseModel):
    contract_version: str = "1.0"
    client_id: UUID
    file_id: UUID
    filename: str
    file_format: str
    file_hash: str
    file_type: FileType
    standard_version_id: UUID | None = None
    uploaded_by: UUID
    uploaded_at: datetime

    model_config = ConfigDict(from_attributes=True)
