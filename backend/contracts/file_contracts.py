"""Shared file-management contracts used across backend modules."""

from datetime import datetime

from backend.contracts.common import (
    EntityId,
    FileStatus,
    FileType,
    SharedContract,
)


class FileContext(SharedContract):
    """Internal file metadata passed from Member 1 to Member 2."""

    contract_version: str = "1.0"

    client_id: EntityId
    file_id: EntityId

    filename: str
    file_format: str
    file_hash: str

    file_type: FileType
    standard_version_id: EntityId | None = None

    # Internal backend field. Never expose to unauthorized clients.
    storage_key: str

    uploaded_by: EntityId
    uploaded_at: datetime


class FileMetadata(SharedContract):
    """File metadata returned by authorized file-management APIs."""

    file_id: EntityId
    client_id: EntityId
    filename: str
    file_format: str
    file_type: FileType
    file_status: FileStatus
    uploaded_by: EntityId
    uploaded_at: datetime


class FileUploadResult(SharedContract):
    """Result returned after a file upload operation."""

    file_id: EntityId
    client_id: EntityId
    filename: str
    file_type: FileType
    file_status: FileStatus
    is_duplicate: bool = False
    same_name_different_content: bool = False
    record_count: int = 0
    review_id: EntityId | None = None
    message: str | None = None


class ClientReference(SharedContract):
    """Reference to a registered client."""

    client_id: EntityId


class StandardReference(SharedContract):
    """Reference to a specific standard version."""

    standard_version_id: EntityId
    client_id: EntityId
    version_no: str


class FileVersionMetadata(SharedContract):
    logical_file_id: EntityId
    file_id: EntityId
    client_id: EntityId
    filename: str
    file_type: FileType
    version_no: int
    status: str
    is_current: bool
