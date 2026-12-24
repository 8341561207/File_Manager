"""Authenticated upload, metadata, version history, and download endpoints."""

from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File as UploadFileParam, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.concurrency import iterate_in_threadpool
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.access_control.scoping import enforce_client_scope
from backend.contracts.file_contracts import FileMetadata, FileUploadResult, FileVersionMetadata
from backend.core.exceptions import (
    DuplicateFileError,
    FileNotFoundError as StoredFileNotFoundError,
    FileUnavailableError,
    FileSizeExceededError,
    InvalidFileContentError,
    StorageError,
    UnsupportedFileError,
)
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.session import get_db
from backend.file_management.retrieval import get_file, list_files
from backend.file_management.upload import upload_file
from backend.file_management.versioning import get_file_version


router = APIRouter(prefix="/files", tags=["files"])


def _metadata(file: File) -> FileMetadata:
    return FileMetadata(
        file_id=file.file_id, client_id=file.client_id, filename=file.filename,
        file_format=file.file_format, file_type=file.file_type,
        file_status=file.file_status, uploaded_by=file.uploaded_by,
        uploaded_at=file.created_at,
    )


@router.post("", response_model=FileUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_client_file(
    client_id: UUID = Form(...),
    file_type: str = Form(...),
    content: UploadFile = UploadFileParam(...),
    response: Response = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:upload_own")),
):
    try:
        await enforce_client_scope(db, user, client_id)
        outcome = await upload_file(
            db, client_id=client_id, filename=content.filename or "", content=content.file,
            file_type=file_type, uploaded_by=user.id,
        )
    except DuplicateFileError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except FileSizeExceededError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc
    except (InvalidFileContentError, UnsupportedFileError) as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except StorageError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if response is not None and outcome.duplicate is not None:
        response.status_code = status.HTTP_200_OK
    return FileUploadResult(
        file_id=outcome.file.file_id, client_id=outcome.file.client_id,
        filename=outcome.file.filename, file_status=outcome.file.file_status,
        is_duplicate=outcome.duplicate is not None,
        message="This file already exists. No need to duplicate the data." if outcome.duplicate else "File uploaded.",
    )


@router.get("", response_model=list[FileMetadata])
async def list_client_files(
    client_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:read_file")),
):
    await enforce_client_scope(db, user, client_id)
    return [_metadata(row) for row in await list_files(db, client_id, offset=offset, limit=limit)]


@router.get("/{file_id}", response_model=FileMetadata)
async def get_file_metadata(
    file_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:read_file")),
):
    await enforce_client_scope(db, user, client_id)
    row = await db.scalar(select(File).where(File.file_id == file_id, File.client_id == client_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File was not found for this client.")
    return _metadata(row)


@router.get("/{file_id}/versions", response_model=list[FileVersionMetadata])
async def list_file_versions(
    file_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:read_file")),
):
    await enforce_client_scope(db, user, client_id)
    candidate = await get_file_version(db, client_id=client_id, file_id=file_id)
    logical = await db.get(LogicalFile, candidate.logical_file_id)
    if logical is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Logical file was not found.")
    rows = (await db.scalars(select(LogicalFileVersion).where(
        LogicalFileVersion.logical_file_id == logical.logical_file_id
    ).order_by(LogicalFileVersion.version_no))).all()
    return [FileVersionMetadata(
        logical_file_id=logical.logical_file_id, file_id=version.file_id,
        client_id=logical.client_id, filename=logical.filename, file_type=logical.file_type,
        version_no=version.version_no, status=version.status,
        is_current=logical.current_file_id == version.file_id,
    ) for version in rows]


@router.get("/{file_id}/download")
async def download_client_file(
    file_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:download")),
):
    await enforce_client_scope(db, user, client_id)
    try:
        retrieved = await get_file(db, file_id, client_id)
    except (StoredFileNotFoundError, FileUnavailableError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    media_type = "text/csv" if retrieved.file_format == "CSV" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(retrieved.filename)}"}
    return StreamingResponse(
        iterate_in_threadpool(retrieved.content), media_type=media_type, headers=headers,
        background=BackgroundTask(retrieved.content.close),
    )
