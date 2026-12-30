"""Backend-only original-file retrieval for validation and review services."""
from dataclasses import dataclass
from typing import BinaryIO
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.exceptions import FileNotFoundError, FileUnavailableError, StandardVersionNotFoundError
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.contracts.file_contracts import FileContext
from backend.file_management.storage import ObjectStorage, get_storage

@dataclass
class RetrievedFile:
    file_id: object
    client_id: object
    filename: str
    file_format: str
    file_hash: str
    file_type: str
    content: BinaryIO

async def _retrieve(db: AsyncSession, file: File, storage: ObjectStorage | None) -> RetrievedFile:
    provider = storage or get_storage()
    try:
        import asyncio
        stream = await asyncio.to_thread(provider.download, file.storage_key)
    except Exception as exc:
        raise FileUnavailableError("Original file content is unavailable.") from exc
    return RetrievedFile(file.file_id, file.client_id, file.filename, file.file_format, file.file_hash, file.file_type, stream)

async def get_file(db: AsyncSession, file_id, client_id, *, storage: ObjectStorage | None = None) -> RetrievedFile:
    file = await db.scalar(select(File).where(File.file_id == file_id, File.client_id == client_id))
    if file is None:
        raise FileNotFoundError("File was not found for this client.")
    if file.file_status in {"FAILED", "DELETED", "REJECTED"}:
        raise FileUnavailableError("File is marked unavailable.")
    return await _retrieve(db, file, storage)

async def get_standard_file(db: AsyncSession, standard_version_id, client_id, *, storage: ObjectStorage | None = None) -> RetrievedFile:
    version = await db.scalar(select(StandardFileVersion).where(
        StandardFileVersion.standard_version_id == standard_version_id,
        StandardFileVersion.client_id == client_id,
    ))
    if version is None:
        raise StandardVersionNotFoundError("Standard version was not found for this client.")
    file = await db.get(File, version.file_id)
    if file is None or file.file_status in {"FAILED", "DELETED", "REJECTED"}:
        raise FileUnavailableError("Standard source file is unavailable.")
    return await _retrieve(db, file, storage)

async def get_validation_context(db: AsyncSession, *, file_id, client_id, standard_version_id) -> FileContext:
    """Build a handoff only when the caller supplies the exact standard version."""
    file = await db.scalar(select(File).where(File.file_id == file_id, File.client_id == client_id))
    version = await db.scalar(select(StandardFileVersion).where(
        StandardFileVersion.standard_version_id == standard_version_id,
        StandardFileVersion.client_id == client_id,
    ))
    if file is None or file.file_status in {"FAILED", "DELETED", "REJECTED"}:
        raise FileNotFoundError("File was not found for this client.")
    if version is None:
        raise StandardVersionNotFoundError("The requested standard version was not found for this client.")
    return FileContext(
        client_id=file.client_id, file_id=file.file_id, filename=file.filename,
        file_format=file.file_format, file_hash=file.file_hash, file_type=file.file_type,
        standard_version_id=version.standard_version_id, storage_key=file.storage_key,
        uploaded_by=file.uploaded_by, uploaded_at=file.created_at,
    )

async def get_current_standard_version(db: AsyncSession, client_id) -> StandardFileVersion:
    """Return the explicitly maintained pointer; never infer by max version number."""
    pointer = await db.get(ClientCurrentStandard, client_id)
    if pointer is None:
        raise StandardVersionNotFoundError("Client has no current standard.")
    version = await db.get(StandardFileVersion, pointer.standard_version_id)
    if version is None or version.client_id != client_id:
        raise StandardVersionNotFoundError("Current standard pointer is invalid.")
    return version

async def list_files(db: AsyncSession, client_id, *, offset: int = 0, limit: int = 50) -> list[File]:
    """List only the explicitly selected active version of each logical file."""
    if offset < 0 or limit < 1 or limit > 100:
        raise ValueError("offset must be non-negative and limit must be between 1 and 100.")
    result = await db.scalars(select(File).join(
        LogicalFile, LogicalFile.current_file_id == File.file_id
    ).join(
        LogicalFileVersion, LogicalFileVersion.file_id == File.file_id
    ).where(
        File.client_id == client_id,
        LogicalFileVersion.status == "ACTIVE",
    ).order_by(File.created_at.desc()).offset(offset).limit(limit))
    return list(result)
