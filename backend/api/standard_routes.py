"""Standard-file version activation and current-standard lookup."""

from uuid import UUID

from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.concurrency import iterate_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.access_control.scoping import enforce_client_scope
from backend.audit.audit_service import record_audit_event
from backend.contracts.file_contracts import StandardReference
from backend.core.exceptions import StandardNotApprovedError, StandardVersionNotFoundError
from backend.database.session import get_db
from backend.file_management.standard_versions import activate_approved_standard
from backend.file_management.retrieval import get_current_standard_version, get_standard_file


router = APIRouter(prefix="/standards", tags=["standards"])


@router.get("/current", response_model=StandardReference)
async def get_current_standard(
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:read_file")),
):
    await enforce_client_scope(db, user, client_id)
    try:
        version = await get_current_standard_version(db, client_id)
    except StandardVersionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StandardReference(standard_version_id=version.standard_version_id,
                             client_id=version.client_id, version_no=str(version.version_no))


@router.post("/{file_id}/activate", response_model=StandardReference)
async def activate_standard(
    file_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("standards:activate")),
):
    await enforce_client_scope(db, user, client_id)
    try:
        version = await activate_approved_standard(db, file_id=file_id, client_id=client_id, approved_by=user.id)
        await record_audit_event(db, actor_user_id=user.id, client_id=client_id,
                                 action="standard.activated", entity_type="standard_version",
                                 entity_id=version.standard_version_id,
                                 details={"file_id": str(file_id), "version_no": version.version_no})
        await db.commit()
    except StandardVersionNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StandardNotApprovedError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return StandardReference(standard_version_id=version.standard_version_id,
                             client_id=version.client_id, version_no=str(version.version_no))


@router.get("/{standard_version_id}/download")
async def download_standard(
    standard_version_id: UUID,
    client_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("files:download")),
):
    await enforce_client_scope(db, user, client_id)
    try:
        retrieved = await get_standard_file(db, standard_version_id, client_id)
    except StandardVersionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    background_tasks.add_task(retrieved.content.close)
    media_type = "text/csv" if retrieved.file_format == "CSV" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return StreamingResponse(
        iterate_in_threadpool(retrieved.content), media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(retrieved.filename)}"},
        background=background_tasks,
    )
