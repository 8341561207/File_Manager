"""Protected validation review API routes."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.audit.audit_service import record_audit_event
from backend.contracts.common import ReviewDecisionType
from backend.contracts.review_contracts import (
    ReconsiderDecisionRequest,
    ReviewDecisionRequest,
)
from backend.database.models.users import User
from backend.database.session import get_db
from backend.file_management.retrieval import get_file
from backend.review.decisions import (
    ReviewConflictError,
    ReviewInvalidTransitionError,
    ReviewNotFoundError,
    ReviewReconsiderationNotAllowedError,
)
from backend.review.review_service import (
    approve_validation_run,
    get_decision_history,
    get_effective_decision,
    get_review_item,
    list_reviewable_items,
    reconsider_validation_run,
    reject_validation_run,
)


router = APIRouter(prefix="/review", tags=["review"])


def _review_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ReviewNotFoundError):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        exc,
        (ReviewConflictError, ReviewReconsiderationNotAllowedError),
    ):
        code = status.HTTP_409_CONFLICT
    else:
        code = status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


@router.get("/pending")
async def pending_reviews(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("files:read_pending")),
):
    runs = await list_reviewable_items(db)
    return [
        {
            "validation_run_id": run.validation_run_id,
            "client_id": run.client_id,
            "file_id": run.file_id,
            "standard_version_id": run.standard_version_id,
            "review_status": run.status.value,
            "created_at": run.started_at,
        }
        for run in runs
    ]


@router.get("/runs/{validation_run_id}")
async def review_item(
    validation_run_id,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("files:read_pending")),
):
    try:
        run = await get_review_item(db, validation_run_id)
    except (ReviewNotFoundError, ReviewInvalidTransitionError) as exc:
        raise _review_http_error(exc) from exc
    return {
        "validation_run_id": run.validation_run_id,
        "client_id": run.client_id,
        "file_id": run.file_id,
        "standard_version_id": run.standard_version_id,
        "status": run.status.value,
        "summary": run.summary,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
    }


@router.post("/runs/{validation_run_id}/approve")
async def approve_review(
    validation_run_id,
    request: ReviewDecisionRequest,
    db: AsyncSession = Depends(get_db),
    reviewer: User = Depends(require_permission("files:approve")),
):
    if request.decision != ReviewDecisionType.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use the reject or reconsider route for this decision.",
        )
    try:
        decision, version = await approve_validation_run(
            db,
            validation_run_id=validation_run_id,
            reviewer=reviewer,
            reason=request.decision_reason,
        )
    except (
        ReviewNotFoundError,
        ReviewConflictError,
        ReviewInvalidTransitionError,
    ) as exc:
        raise _review_http_error(exc) from exc
    return {
        "decision_id": decision.decision_id,
        "validation_run_id": decision.validation_run_id,
        "decision": decision.decision.value,
        "decision_reason": decision.reason,
        "reviewer_id": decision.reviewer_id,
        "decided_at": decision.decided_at,
        "activation_version_id": version.standard_version_id,
    }


@router.post("/runs/{validation_run_id}/reject")
async def reject_review(
    validation_run_id,
    request: ReviewDecisionRequest,
    db: AsyncSession = Depends(get_db),
    reviewer: User = Depends(require_permission("files:reject")),
):
    if request.decision != ReviewDecisionType.REJECTED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use the approve route for this decision.",
        )
    try:
        decision = await reject_validation_run(
            db,
            validation_run_id=validation_run_id,
            reviewer=reviewer,
            reason=request.decision_reason,
        )
    except (
        ReviewNotFoundError,
        ReviewConflictError,
        ReviewInvalidTransitionError,
    ) as exc:
        raise _review_http_error(exc) from exc
    return {
        "decision_id": decision.decision_id,
        "validation_run_id": decision.validation_run_id,
        "decision": decision.decision.value,
        "decision_reason": decision.reason,
        "reviewer_id": decision.reviewer_id,
        "decided_at": decision.decided_at,
    }


@router.post("/runs/{validation_run_id}/reconsider")
async def reconsider_review(
    validation_run_id,
    request: ReconsiderDecisionRequest,
    db: AsyncSession = Depends(get_db),
    reviewer: User = Depends(require_permission("files:approve")),
    _: User = Depends(require_permission("files:reject")),
):
    try:
        decision, version = await reconsider_validation_run(
            db,
            validation_run_id=validation_run_id,
            reviewer=reviewer,
            decision_type=request.decision,
            reason=request.decision_reason,
        )
    except (
        ReviewNotFoundError,
        ReviewConflictError,
        ReviewInvalidTransitionError,
        ReviewReconsiderationNotAllowedError,
    ) as exc:
        raise _review_http_error(exc) from exc
    return {
        "decision_id": decision.decision_id,
        "validation_run_id": decision.validation_run_id,
        "decision": decision.decision.value,
        "decision_reason": decision.reason,
        "reviewer_id": decision.reviewer_id,
        "decided_at": decision.decided_at,
        "activation_version_id": (
            version.standard_version_id if version is not None else None
        ),
    }


@router.get("/runs/{validation_run_id}/history")
async def review_history(
    validation_run_id,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("files:read_pending")),
):
    try:
        decisions = await get_decision_history(db, validation_run_id)
    except ReviewNotFoundError as exc:
        raise _review_http_error(exc) from exc
    return [
        {
            "decision_id": decision.decision_id,
            "validation_run_id": decision.validation_run_id,
            "decision": decision.decision.value,
            "decision_reason": decision.reason,
            "reviewer_id": decision.reviewer_id,
            "decided_at": decision.decided_at,
        }
        for decision in decisions
    ]


@router.get("/runs/{validation_run_id}/effective")
async def effective_review(
    validation_run_id,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("files:read_pending")),
):
    try:
        decision = await get_effective_decision(db, validation_run_id)
    except ReviewNotFoundError as exc:
        raise _review_http_error(exc) from exc
    if decision is None:
        return None
    return {
        "decision_id": decision.decision_id,
        "validation_run_id": decision.validation_run_id,
        "decision": decision.decision.value,
        "decision_reason": decision.reason,
        "reviewer_id": decision.reviewer_id,
        "decided_at": decision.decided_at,
    }


@router.get("/runs/{validation_run_id}/content")
async def review_content(
    validation_run_id,
    db: AsyncSession = Depends(get_db),
    reviewer: User = Depends(
        require_permission("files:read_pending_content")
    ),
):
    try:
        run = await get_review_item(db, validation_run_id)
        retrieved = await get_file(db, run.file_id, run.client_id)
        content = await asyncio.to_thread(retrieved.content.read)
        try:
            await asyncio.to_thread(retrieved.content.close)
        except Exception:
            pass
    except Exception as exc:
        if isinstance(
            exc,
            (ReviewNotFoundError, ReviewInvalidTransitionError),
        ):
            raise _review_http_error(exc) from exc
        raise

    await record_audit_event(
        db,
        actor_id=reviewer.id,
        actor_role="REVIEWER",
        action="review.pending_content_accessed",
        entity_type="validation_run",
        entity_id=run.validation_run_id,
        client_id=run.client_id,
        details={
            "file_id": str(run.file_id),
            "file_format": retrieved.file_format,
        },
    )
    await db.commit()
    media_type = (
        "text/csv"
        if retrieved.file_format == "CSV"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(content=content, media_type=media_type)
