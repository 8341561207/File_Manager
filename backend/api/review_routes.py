"""Reviewer queue, decisions, activation retries, and audit reads."""

import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.audit.audit_service import list_audit_events, record_audit_event
from backend.contracts.common import ReviewStatus, SharedContract
from backend.contracts.review_contracts import (
    ReviewDecisionRequest,
    ReviewDecisionResponse,
    ReviewItem,
    ReviewPreviewResponse,
)
from backend.core.exceptions import (
    FileVersionNotEligibleError,
    FileVersionNotFoundError,
    ReviewConflictError,
    ReviewNotFoundError,
    StaleFileVersionError,
    StorageError,
)
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.reviews import Review
from backend.database.session import get_db
from backend.review.review_service import (
    activate_review,
    decide_review,
    get_review_preview,
    list_review_queue,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reviews", tags=["reviews"])


class AuditEventResponse(SharedContract):
    model_config = ConfigDict(from_attributes=True)
    audit_id: UUID
    actor_user_id: UUID | None
    actor_username: str | None = None
    actor_email: str | None = None
    client_id: UUID | None
    client_name: str | None = None
    client_prefix: str | None = None
    action: str
    entity_type: str
    entity_id: UUID | None
    details: dict
    created_at: datetime


@router.get("", response_model=list[ReviewItem])
async def review_queue(
    client_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_permission("reviews:read")),
):
    return await list_review_queue(db, client_id=client_id)


@router.get("/{review_id}/preview", response_model=ReviewPreviewResponse)
async def review_preview(
    review_id: UUID,
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_permission("reviews:read")),
):
    try:
        return await get_review_preview(db, review_id)
    except ReviewNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileVersionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="Stored file preview could not be loaded.") from exc


@router.post("/{review_id}/decision", response_model=ReviewDecisionResponse)
async def submit_review_decision(
    review_id: UUID,
    payload: ReviewDecisionRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("reviews:decide")),
):
    if payload.review_id != review_id:
        raise HTTPException(status_code=400, detail="Path review_id does not match the request.")
    try:
        response = await decide_review(db, payload, reviewed_by=user.id)
        await db.commit()
    except ReviewNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ReviewConflictError, FileVersionNotEligibleError) as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StorageError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Stored file could not be deleted. Try again.") from exc
    except Exception:
        await db.rollback()
        raise

    if response.decision.value == "REJECTED":
        return response
    try:
        review = await activate_review(db, review_id, activated_by=user.id)
        await db.commit()
        response.review_status = ReviewStatus.ACTIVATED
        return response
    except StaleFileVersionError as exc:
        captured_client_id = None
        captured_file_id = None
        try:
            pre_review = await db.get(Review, review_id)
            if pre_review is not None:
                captured_client_id = pre_review.client_id
                captured_file_id = pre_review.file_id
        except Exception:
            pass
        await db.rollback()
        review = await db.get(Review, review_id)
        if review is not None:
            review.status = ReviewStatus.STALE_CONFLICT.value
            if captured_client_id is not None:
                await record_audit_event(db, actor_user_id=user.id, client_id=captured_client_id,
                                         action="review.stale_conflict", entity_type="review",
                                         entity_id=review_id,
                                         details={"file_id": str(captured_file_id)})
            await db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (FileVersionNotEligibleError, FileVersionNotFoundError, ReviewConflictError) as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        review = await db.get(Review, review_id)
        if review is not None:
            review.status = ReviewStatus.ACTIVATION_FAILED.value
            await record_audit_event(db, actor_user_id=user.id, client_id=review.client_id,
                                     action="review.activation_failed", entity_type="review",
                                     entity_id=review.review_id,
                                     details={"file_id": str(review.file_id)})
            await db.commit()
        logger.error("Review activation failed; review_id=%s; failure_type=%s", review_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Approval was recorded; activation can be retried.") from exc


@router.post("/{review_id}/activate", response_model=ReviewItem)
async def retry_review_activation(
    review_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("reviews:decide")),
):
    try:
        review = await activate_review(db, review_id, activated_by=user.id)
        await db.commit()
        client = await db.get(Client, review.client_id)
        file = await db.get(File, review.file_id)
        return ReviewItem(
            review_id=review.review_id, validation_run_id=review.validation_run_id,
            client_id=review.client_id,
            client_name=client.client_name if client else None,
            client_prefix=client.client_prefix if client else None,
            file_id=review.file_id,
            standard_version_id=review.standard_version_id,
            filename=file.filename if file else None,
            expected_current_file_id=review.expected_current_file_id,
            review_status=review.status, created_at=review.created_at,
        )
    except ReviewNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StaleFileVersionError as exc:
        captured_client_id = None
        captured_file_id = None
        try:
            pre_review = await db.get(Review, review_id)
            if pre_review is not None:
                captured_client_id = pre_review.client_id
                captured_file_id = pre_review.file_id
        except Exception:
            pass
        await db.rollback()
        review = await db.get(Review, review_id)
        if review is not None:
            review.status = ReviewStatus.STALE_CONFLICT.value
            if captured_client_id is not None:
                await record_audit_event(db, actor_user_id=user.id, client_id=captured_client_id,
                                         action="review.stale_conflict", entity_type="review",
                                         entity_id=review_id,
                                         details={"file_id": str(captured_file_id)})
            await db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (FileVersionNotEligibleError, FileVersionNotFoundError, ReviewConflictError) as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        review = await db.get(Review, review_id)
        if review is not None:
            review.status = ReviewStatus.ACTIVATION_FAILED.value
            await record_audit_event(db, actor_user_id=user.id, client_id=review.client_id,
                                     action="review.activation_failed", entity_type="review",
                                     entity_id=review.review_id,
                                     details={"file_id": str(review.file_id)})
            await db.commit()
        logger.error("Review activation retry failed; review_id=%s; failure_type=%s", review_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Activation failed temporarily; retry is available.") from exc


@router.get("/audit", response_model=list[AuditEventResponse])
async def audit_events(
    client_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_permission("audit:read")),
):
    return await list_audit_events(db, client_id=client_id, limit=limit)
