"""Authenticated upload, metadata, version history, and download endpoints."""

import asyncio
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File as UploadFileParam, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.concurrency import iterate_in_threadpool
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from sqlalchemy import delete, select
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
from backend.audit.audit_service import record_audit_event
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.client_records import ClientRecord
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.reviews import Review
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.file_management.storage import get_storage
from backend.database.session import get_db
from backend.file_management.retrieval import get_file, list_files
from backend.file_management.upload import upload_file
from backend.file_management.versioning import get_file_version
from backend.file_management.ingestion_workflow import process_partner_upload
from backend.validation.extractor import AmbiguousFileExtractionError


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
    content: UploadFile = UploadFileParam(...),
    response: Response = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:upload_own")),
):
    try:
        await enforce_client_scope(db, user, client_id)
        outcome = await upload_file(
            db, client_id=client_id, filename=content.filename or "", content=content.file,
            file_type="SUBMISSION", uploaded_by=user.id,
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
    if outcome.duplicate is not None:
        return FileUploadResult(
            file_id=outcome.file.file_id,
            client_id=outcome.file.client_id,
            filename=outcome.file.filename,
            file_type=outcome.file.file_type,
            file_status=outcome.file.file_status,
            is_duplicate=True,
            message="This file already exists. Its rows were not ingested again.",
        )
    try:
        processing = await process_partner_upload(
            db,
            client_id=client_id,
            file_id=outcome.file.file_id,
            uploaded_by=user.id,
        )
    except AmbiguousFileExtractionError as exc:
        await db.rollback()
        detail = exc.as_detail()
        detail["file_id"] = str(outcome.file.file_id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=detail,
        ) from exc
    except Exception as exc:
        await db.rollback()
        row = await db.get(File, outcome.file.file_id)
        if row is not None:
            row.file_status = "FAILED"
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The file was uploaded, but processing failed. Please retry or contact an administrator.",
        ) from exc
    return FileUploadResult(
        file_id=outcome.file.file_id, client_id=outcome.file.client_id,
        filename=outcome.file.filename, file_type=outcome.file.file_type,
        file_status=processing.file_status,
        record_count=processing.record_count,
        review_id=processing.review_id,
        message=processing.message,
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


@router.get("/admin", response_model=list[FileMetadata])
async def list_all_client_files_for_admin(
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_permission("files:read_metadata_all")),
):
    """List pending, historical, and deleted file metadata for administrator cleanup."""
    rows = (await db.scalars(select(File).where(
        File.client_id == client_id,
    ).order_by(File.created_at.desc()))).all()
    return [_metadata(row) for row in rows]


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

@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_client_file(
    file_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("files:delete_all")),
):
    """Remove the stored object and extracted rows while keeping audit history."""
    row = await db.scalar(select(File).where(
        File.file_id == file_id,
        File.client_id == client_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="File was not found for this client.")
    blocked_review = await db.scalar(select(Review.review_id).where(
        Review.file_id == file_id,
        Review.status.in_((
            "PENDING_REVIEW",
            "APPROVED_PENDING_ACTIVATION",
            "ACTIVATION_FAILED",
        )),
    ).limit(1))
    if blocked_review is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Resolve the active review before deleting this file.",
        )

    try:
        await asyncio.to_thread(get_storage().delete, row.storage_key)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="Stored file could not be deleted. Try again.") from exc

    if row.file_status == "DELETED":
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    logical_version = await db.scalar(select(LogicalFileVersion).where(
        LogicalFileVersion.file_id == file_id,
    ).with_for_update())
    if logical_version is not None:
        logical = await db.scalar(select(LogicalFile).where(
            LogicalFile.logical_file_id == logical_version.logical_file_id,
        ).with_for_update())
        if logical is not None and logical.current_file_id == file_id:
            logical.current_file_id = None
            logical_version.status = "SUPERSEDED"
        elif logical_version.status == "PENDING":
            logical_version.status = "REJECTED"

    standard_version = await db.scalar(select(StandardFileVersion).where(
        StandardFileVersion.file_id == file_id,
    ))
    if standard_version is not None:
        current = await db.get(ClientCurrentStandard, client_id)
        if current is not None and current.standard_version_id == standard_version.standard_version_id:
            await db.delete(current)
        mirror = await db.get(CurrentStandardFile, client_id)
        if mirror is not None and mirror.file_id == file_id:
            await db.delete(mirror)

    await db.execute(delete(ClientRecord).where(ClientRecord.file_id == file_id))
    row.file_status = "DELETED"
    await record_audit_event(
        db,
        actor_user_id=admin.id,
        client_id=client_id,
        action="file.deleted",
        entity_type="file",
        entity_id=file_id,
        details={"filename": row.filename, "storage_object_deleted": True},
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)
