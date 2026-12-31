"""Review queue and review workflow persistence."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.contracts.common import ReviewDecisionType, ReviewStatus, ValidationStatus
from backend.contracts.review_contracts import (
    ReviewDecisionRequest,
    ReviewDecisionResponse,
    ReviewItem,
    ReviewPreviewResponse,
    TransformationOption,
)
from backend.contracts.validation_contracts import ValidationIssue
from backend.core.exceptions import ReviewConflictError, ReviewNotFoundError, StaleFileVersionError
from backend.database.models.clients import Client
from backend.database.models.client_schemas import ClientSchema
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.reviews import Review
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.validation_runs import ValidationRun
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.file_management.storage import get_storage
from backend.file_management.versioning import activate_approved_file_version, reject_file_version
from backend.audit.audit_service import record_audit_event
from backend.file_management.records import persist_records
from backend.file_management.retrieval import get_file
from backend.validation.extractor import (
    extract_file_data,
    require_unambiguous_extraction,
)
import asyncio
from backend.validation.schemas import FileSchema
from backend.validation.transformations import (
    apply_transformations_to_records,
    list_transformation_options,
    normalize_transformations,
)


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


async def list_review_queue(db: AsyncSession, *, client_id=None) -> list[ReviewItem]:
    query = select(Review).where(
        Review.status.in_((ReviewStatus.PENDING_REVIEW.value,
                           ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
                           ReviewStatus.ACTIVATION_FAILED.value))
    )
    if client_id is not None:
        query = query.where(Review.client_id == client_id)
    rows = (await db.scalars(query.order_by(Review.created_at, Review.review_id))).all()
    if not rows:
        return []
    client_ids = {row.client_id for row in rows}
    file_ids = {row.file_id for row in rows}
    clients = {
        client.client_id: client
        for client in (await db.scalars(select(Client).where(Client.client_id.in_(client_ids)))).all()
    }
    files = {
        file.file_id: file
        for file in (await db.scalars(select(File).where(File.file_id.in_(file_ids)))).all()
    }
    items = []
    for row in rows:
        client = clients.get(row.client_id)
        file = files.get(row.file_id)
        issue_rows = (await db.scalars(select(ValidationIssueModel).where(
            ValidationIssueModel.validation_run_id == row.validation_run_id
        ).order_by(ValidationIssueModel.column_position, ValidationIssueModel.created_at))).all()
        items.append(ReviewItem(
            review_id=row.review_id,
            validation_run_id=row.validation_run_id,
            client_id=row.client_id,
            client_name=client.client_name if client else None,
            client_prefix=client.client_prefix if client else None,
            file_id=row.file_id,
            standard_version_id=row.standard_version_id,
            filename=file.filename if file else None,
            issues=[ValidationIssue(
                issue_id=issue.issue_id,
                issue_type=issue.issue_type,
                expected_column=issue.expected_column,
                actual_column=issue.actual_column,
                expected_data_type=issue.expected_data_type,
                actual_data_type=issue.actual_data_type,
                column_position=issue.column_position,
                semantic_suggestion=issue.semantic_suggestion,
                confidence=issue.confidence,
                explanation=issue.explanation,
                requires_review=issue.requires_review,
            ) for issue in issue_rows],
            review_status=row.status,
            expected_current_file_id=row.expected_current_file_id,
            created_at=row.created_at,
        ))
    return items


async def get_review(db: AsyncSession, review_id) -> Review:
    review = await db.scalar(select(Review).where(Review.review_id == review_id).with_for_update())
    if review is None:
        raise ReviewNotFoundError("Review was not found.")
    return review


async def get_review_preview(db: AsyncSession, review_id) -> ReviewPreviewResponse:
    review = await db.scalar(select(Review).where(Review.review_id == review_id))
    if review is None:
        raise ReviewNotFoundError("Review was not found.")
    uploaded = await get_file(db, review.file_id, review.client_id)
    try:
        content = await asyncio.to_thread(uploaded.content.read)
        extracted = await extract_file_data(
            content,
            uploaded.file_format,
            filename=uploaded.filename,
        )
        require_unambiguous_extraction(extracted)
    finally:
        await asyncio.to_thread(uploaded.content.close)

    records = extracted["records"]
    columns = [c["name"] if isinstance(c, dict) else c for c in list(extracted.get("columns") or [])]
    if not columns and records:
        columns = list(records[0].keys())

    stored: dict[str, str] = {}
    if review.proposed_transformations is not None:
        stored = dict(review.proposed_transformations)
    else:
        accepted = await db.scalar(
            select(ClientSchema).where(ClientSchema.client_id == review.client_id)
        )
        if accepted is not None and accepted.transformations_json:
            stored = dict(accepted.transformations_json)

    # Keep only transformations whose column exists in the uploaded file.
    col_set = set(columns)
    filtered_stored = {
        col: tid for col, tid in stored.items() if col in col_set
    }

    return ReviewPreviewResponse(
        review_id=review.review_id,
        columns=columns,
        records=records[:5],
        total_rows=len(records),
        stored_transformations=filtered_stored,
        available_transformations=[
            TransformationOption(**opt) for opt in list_transformation_options()
        ],
    )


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

    normalized_transformations = (
        normalize_transformations(request.transformations)
        if request.transformations is not None and request.decision == ReviewDecisionType.APPROVED
        else None
    )

    decision = ReviewDecision(
        decision_id=uuid4(),
        review_id=review.review_id,
        decision=request.decision.value,
        decision_reason=request.decision_reason,
        reviewed_by=reviewed_by,
        reviewed_at=datetime.now(timezone.utc),
    )
    db.add(decision)
    storage_deleted = False
    if request.decision == ReviewDecisionType.REJECTED:
        review.status = ReviewStatus.REJECTED.value
        await reject_file_version(db, client_id=review.client_id, file_id=review.file_id)
        file = await db.get(File, review.file_id)
        if file is not None:
            storage_key = getattr(file, "storage_key", None)
            if storage_key:
                await asyncio.to_thread(get_storage().delete, storage_key)
                storage_deleted = True
            file.file_status = "REJECTED"
    else:
        review.status = ReviewStatus.APPROVED_PENDING_ACTIVATION.value
        if normalized_transformations is not None:
            review.proposed_transformations = normalized_transformations
    details = {"validation_run_id": str(review.validation_run_id), "file_id": str(review.file_id)}
    if normalized_transformations:
        details["transformations"] = normalized_transformations
    if request.decision == ReviewDecisionType.REJECTED:
        details["storage_object_deleted"] = storage_deleted
    await record_audit_event(
        db, actor_user_id=reviewed_by, client_id=review.client_id,
        action=f"review.{request.decision.value.lower()}", entity_type="review",
        entity_id=review.review_id,
        details=details,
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
    if review.proposed_schema is not None or review.proposed_transformations is not None:
        accepted = await db.scalar(select(ClientSchema).where(
            ClientSchema.client_id == review.client_id
        ).with_for_update())
        if review.proposed_schema is not None:
            if accepted is None:
                raise StaleFileVersionError("The accepted client schema changed after this file entered review.")
            if review.expected_schema_version is not None and accepted.version != review.expected_schema_version:
                raise StaleFileVersionError("The accepted client schema changed after this file entered review.")
        elif accepted is None:
            raise StaleFileVersionError("No accepted client schema exists for this client.")
        uploaded = await get_file(db, review.file_id, review.client_id)
        try:
            content = await asyncio.to_thread(uploaded.content.read)
            extracted = await extract_file_data(
                content,
                uploaded.file_format,
                filename=uploaded.filename,
            )
            require_unambiguous_extraction(extracted)
        finally:
            await asyncio.to_thread(uploaded.content.close)
        effective_transformations = (
            review.proposed_transformations
            if review.proposed_transformations is not None
            else (accepted.transformations_json or {})
        )
        transformed_records = apply_transformations_to_records(
            extracted["records"],
            effective_transformations,
        )
        await activate_approved_file_version(
            db,
            client_id=review.client_id,
            candidate_file_id=review.file_id,
            expected_current_file_id=review.expected_current_file_id,
            approval_decision_id=decision.decision_id,
        )
        record_count = await persist_records(
            db,
            client_id=review.client_id,
            file_id=review.file_id,
            records=transformed_records,
        )
        if review.proposed_schema is not None:
            file_schema = FileSchema.model_validate(review.proposed_schema)
            accepted.schema_json = file_schema.model_dump(mode="json")
        if review.proposed_transformations is not None:
            accepted.transformations_json = dict(review.proposed_transformations)
        accepted.version += 1
        accepted.source_file_id = review.file_id
        accepted.updated_by = activated_by
        file = await db.get(File, review.file_id)
        if file is not None:
            file.file_status = "PROCESSED"
        await record_audit_event(
            db,
            actor_user_id=activated_by,
            client_id=review.client_id,
            action="file.schema_accepted_and_ingested",
            entity_type="file",
            entity_id=review.file_id,
            details={"schema_version": accepted.version, "record_count": record_count},
        )
    else:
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
