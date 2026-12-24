"""Review queue and review workflow persistence."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.contracts.common import ReviewDecisionType, ReviewStatus, ValidationStatus
from backend.contracts.review_contracts import ReviewDecisionRequest, ReviewDecisionResponse, ReviewItem
from backend.core.exceptions import ReviewConflictError, ReviewNotFoundError
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.reviews import Review
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.versioning import activate_approved_file_version, reject_file_version
from backend.audit.audit_service import record_audit_event


async def create_review_for_validation(db: AsyncSession, run: ValidationRun) -> Review | None:
    """Queue only successful validations of pending submission candidates."""
    if run.status == ValidationStatus.FAILED:
        return None
    version = await db.scalar(select(LogicalFileVersion).where(
        LogicalFileVersion.file_id == run.file_id,
        LogicalFileVersion.status == "PENDING",
    ))
    if version is None:
        return None
    logical = await db.scalar(select(LogicalFile).where(
        LogicalFile.logical_file_id == version.logical_file_id
    ).with_for_update())
    existing = await db.scalar(select(Review).where(Review.validation_run_id == run.validation_run_id))
    if existing is None:
        existing = await db.scalar(select(Review).where(
            Review.file_id == run.file_id,
            Review.status.in_((ReviewStatus.PENDING_REVIEW.value,
                               ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
                               ReviewStatus.ACTIVATION_FAILED.value)),
        ))
    if existing is not None:
        return existing
    review = Review(
        validation_run_id=run.validation_run_id,
        client_id=run.client_id,
        file_id=run.file_id,
        standard_version_id=run.standard_version_id,
        expected_current_file_id=logical.current_file_id if logical else None,
        status=ReviewStatus.PENDING_REVIEW.value,
    )
    db.add(review)
    await db.flush()
    return review


async def list_review_queue(db: AsyncSession) -> list[ReviewItem]:
    rows = (await db.scalars(select(Review).where(
        Review.status.in_((ReviewStatus.PENDING_REVIEW.value,
                           ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
                           ReviewStatus.ACTIVATION_FAILED.value))
    ).order_by(Review.created_at, Review.review_id))).all()
    return [ReviewItem(
        review_id=row.review_id,
        validation_run_id=row.validation_run_id,
        client_id=row.client_id,
        file_id=row.file_id,
        standard_version_id=row.standard_version_id,
        review_status=row.status,
        expected_current_file_id=row.expected_current_file_id,
        created_at=row.created_at,
    ) for row in rows]


async def get_review(db: AsyncSession, review_id) -> Review:
    review = await db.scalar(select(Review).where(Review.review_id == review_id).with_for_update())
    if review is None:
        raise ReviewNotFoundError("Review was not found.")
    return review


async def decide_review(
    db: AsyncSession,
    request: ReviewDecisionRequest,
    *,
    reviewed_by,
) -> ReviewDecisionResponse:
    review = await get_review(db, request.review_id)
    if (review.validation_run_id != request.validation_run_id or review.client_id != request.client_id
            or review.file_id != request.file_id or review.standard_version_id != request.standard_version_id
            or review.expected_current_file_id != request.expected_current_file_id):
        raise ReviewConflictError("Review identifiers or expected-current snapshot do not match.")

    previous = await db.scalar(select(ReviewDecision).where(ReviewDecision.review_id == review.review_id))
    if previous is not None:
        if previous.decision != request.decision.value:
            raise ReviewConflictError("A different decision is already recorded for this review.")
        return ReviewDecisionResponse(
            review_id=review.review_id, validation_run_id=review.validation_run_id,
            client_id=review.client_id, file_id=review.file_id,
            standard_version_id=review.standard_version_id,
            expected_current_file_id=review.expected_current_file_id,
            decision=previous.decision, decision_id=previous.decision_id,
            review_status=review.status, decision_reason=previous.decision_reason,
            reviewed_by=previous.reviewed_by, reviewed_at=previous.reviewed_at,
        )
    if review.status != ReviewStatus.PENDING_REVIEW.value:
        raise ReviewConflictError("This review is no longer awaiting a decision.")

    decision = ReviewDecision(
        decision_id=uuid4(),
        review_id=review.review_id,
        decision=request.decision.value,
        decision_reason=request.decision_reason,
        reviewed_by=reviewed_by,
        reviewed_at=datetime.now(timezone.utc),
    )
    db.add(decision)
    if request.decision == ReviewDecisionType.REJECTED:
        review.status = ReviewStatus.REJECTED.value
        await reject_file_version(db, client_id=review.client_id, file_id=review.file_id)
    else:
        review.status = ReviewStatus.APPROVED_PENDING_ACTIVATION.value
    await record_audit_event(
        db, actor_user_id=reviewed_by, client_id=review.client_id,
        action=f"review.{request.decision.value.lower()}", entity_type="review",
        entity_id=review.review_id,
        details={"validation_run_id": str(review.validation_run_id), "file_id": str(review.file_id)},
    )
    await db.flush()
    return ReviewDecisionResponse(
        review_id=review.review_id, validation_run_id=review.validation_run_id,
        client_id=review.client_id, file_id=review.file_id,
        standard_version_id=review.standard_version_id,
        expected_current_file_id=review.expected_current_file_id,
        decision=request.decision, decision_id=decision.decision_id,
        review_status=review.status, decision_reason=decision.decision_reason,
        reviewed_by=reviewed_by, reviewed_at=decision.reviewed_at,
    )


async def activate_review(db: AsyncSession, review_id, *, activated_by) -> Review:
    review = await get_review(db, review_id)
    decision = await db.scalar(select(ReviewDecision).where(ReviewDecision.review_id == review.review_id))
    if decision is None or decision.decision != ReviewDecisionType.APPROVED.value:
        raise ReviewConflictError("An approved decision is required before activation.")
    if review.status == ReviewStatus.ACTIVATED.value:
        return review
    if review.status not in {ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
                             ReviewStatus.ACTIVATION_FAILED.value,
                             ReviewStatus.ACTIVATED.value}:
        raise ReviewConflictError("This review is not eligible for activation.")
    await activate_approved_file_version(
        db,
        client_id=review.client_id,
        candidate_file_id=review.file_id,
        expected_current_file_id=review.expected_current_file_id,
        approval_decision_id=decision.decision_id,
    )
    review.status = ReviewStatus.ACTIVATED.value
    await record_audit_event(
        db, actor_user_id=activated_by, client_id=review.client_id,
        action="review.activated", entity_type="review", entity_id=review.review_id,
        details={"file_id": str(review.file_id), "decision_id": str(decision.decision_id)},
    )
    await db.flush()
    return review
