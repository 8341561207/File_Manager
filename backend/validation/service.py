"""Orchestrate file validation and persist its result."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from backend.contracts.common import ConfidenceLevel, ValidationStatus
from backend.contracts.validation_contracts import ValidationIssue, ValidationResult
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.client_service import get_client
from backend.file_management.retrieval import (
    RetrievedFile,
    get_current_standard_version,
    get_file,
    get_standard_file,
    get_validation_context,
)
from backend.validation.extractor import (
    AmbiguousFileExtractionError,
    extract_file_data,
    require_unambiguous_extraction,
)
from backend.validation.schema_builder import build_file_schema
from backend.validation.semantic_matcher import (
    semantic_result_to_issues,
    suggest_semantic_matches,
)
from backend.validation.structural_validator import compare_schemas


logger = logging.getLogger(__name__)
STRUCTURAL_ISSUE_TYPES = {
    "COLUMN_NAME_MISMATCH",
    "MISSING_COLUMN",
    "ADDED_COLUMN",
    "DATA_TYPE_MISMATCH",
    "COLUMN_ORDER_CHANGED",
}


def _new_issue(
    issue_type: str,
    explanation: str,
    *,
    expected_column: str | None = None,
    actual_column: str | None = None,
    semantic_suggestion: str | None = None,
    confidence: ConfidenceLevel | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        issue_id=uuid4(),
        issue_type=issue_type,
        expected_column=expected_column,
        actual_column=actual_column,
        semantic_suggestion=semantic_suggestion,
        confidence=confidence,
        explanation=explanation,
        requires_review=True,
    )


def _result(
    *,
    validation_run_id,
    client_id,
    file_id,
    standard_version_id,
    status: ValidationStatus,
    issues: list[ValidationIssue],
    created_at: datetime,
) -> ValidationResult:
    return ValidationResult(
        validation_run_id=validation_run_id,
        client_id=client_id,
        file_id=file_id,
        standard_version_id=standard_version_id,
        overall_status=status,
        issues=issues,
        created_at=created_at,
    )


async def persist_validation_result(
    db: AsyncSession,
    result: ValidationResult,
    *,
    started_at: datetime,
) -> None:
    """Persist a run and its issues atomically; this service owns the commit.

    The caller must provide the time captured before validation started. This
    service commits the request session after adding the complete result and
    rolls it back if flush or commit fails.
    """
    structural_count = sum(
        issue.issue_type in STRUCTURAL_ISSUE_TYPES
        for issue in result.issues
    )
    semantic_count = sum(
        issue.issue_type
        in {"SEMANTIC_MATCH_SUGGESTION", "SEMANTIC_MATCHER_ERROR"}
        for issue in result.issues
    )
    operational_count = sum(
        issue.issue_type == "VALIDATION_ERROR" for issue in result.issues
    )
    extraction_count = sum(
        issue.issue_type == "EXTRACTION_AMBIGUOUS" for issue in result.issues
    )
    run = ValidationRun(
        validation_run_id=result.validation_run_id,
        client_id=result.client_id,
        file_id=result.file_id,
        standard_version_id=result.standard_version_id,
        status=result.overall_status,
        started_at=started_at,
        completed_at=result.created_at,
        summary=(
            f"{result.overall_status.value}; "
            f"{structural_count} structural finding(s); "
            f"{semantic_count} semantic item(s); "
            f"{extraction_count} extraction decision(s); "
            f"{operational_count} operational error(s)."
        ),
    )
    issue_rows = [
        ValidationIssueModel(
            issue_id=issue.issue_id,
            validation_run_id=result.validation_run_id,
            issue_type=issue.issue_type,
            expected_column=issue.expected_column,
            actual_column=issue.actual_column,
            expected_data_type=issue.expected_data_type,
            actual_data_type=issue.actual_data_type,
            column_position=issue.column_position,
            semantic_suggestion=issue.semantic_suggestion,
            confidence=issue.confidence.value if issue.confidence else None,
            explanation=issue.explanation,
            requires_review=issue.requires_review,
        )
        for issue in result.issues
    ]

    try:
        db.add(run)
        await db.flush()
        if issue_rows:
            db.add_all(issue_rows)
            await db.flush()
        from backend.review.review_service import create_review_for_validation
        await create_review_for_validation(db, run)
        await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            # Preserve the original persistence error if rollback also fails.
            pass
        raise


async def validate_file(
    db: AsyncSession,
    *,
    file_id,
    client_id,
    structural_similarity_threshold: float = 0.80,
    semantic_similarity_threshold: float = 0.60,
    llm: Any | None = None,
) -> ValidationResult:
    """Validate a submission against the client's explicitly current standard.

    Missing clients/files/standards are raised as the existing Member 1
    exceptions because a valid result (and its required foreign keys) cannot
    be created for those precondition failures. Once the exact IDs are known,
    pipeline errors are returned and persisted with status FAILED.
    """
    started_at = datetime.now(timezone.utc)
    client = await get_client(db, client_id)
    standard_version = await get_current_standard_version(db, client_id)
    context = await get_validation_context(
        db,
        file_id=file_id,
        client_id=client_id,
        standard_version_id=standard_version.standard_version_id,
    )
    if context.standard_version_id is None:
        raise ValueError("Validation requires an exact standard version.")

    run_id = uuid4()
    retrieved: list[RetrievedFile] = []
    structural_issues: list[ValidationIssue] = []
    semantic_issues: list[ValidationIssue] = []
    status = ValidationStatus.FAILED

    try:
        submission = await get_file(db, file_id, client_id)
        retrieved.append(submission)
        standard = await get_standard_file(
            db, context.standard_version_id, client_id
        )
        retrieved.append(standard)

        if submission.file_type != "SUBMISSION":
            raise ValueError("Only submission files can be validated.")

        submission_content = await asyncio.to_thread(submission.content.read)
        standard_content = await asyncio.to_thread(standard.content.read)
        submission_data = await extract_file_data(
            submission_content,
            submission.file_format,
            filename=submission.filename,
        )
        standard_data = await extract_file_data(
            standard_content,
            standard.file_format,
            filename=standard.filename,
        )
        require_unambiguous_extraction(submission_data)
        require_unambiguous_extraction(standard_data)
        submission_schema = await build_file_schema(
            submission_data, client.client_prefix
        )
        standard_schema = await build_file_schema(
            standard_data, client.client_prefix
        )
        structural_issues = await compare_schemas(
            standard_schema,
            submission_schema,
            name_similarity_threshold=structural_similarity_threshold,
        )
        status = (
            ValidationStatus.ISSUES_FOUND
            if structural_issues
            else ValidationStatus.PASSED
        )

        try:
            semantic_result = await suggest_semantic_matches(
                standard_schema,
                submission_schema,
                similarity_threshold=semantic_similarity_threshold,
                llm=llm,
            )
            semantic_issues = semantic_result_to_issues(semantic_result)
        except Exception:
            logger.exception(
                "Unexpected semantic matcher failure",
                extra={
                    "client_id": str(client_id),
                    "file_id": str(file_id),
                    "standard_version_id": str(context.standard_version_id),
                },
            )
            semantic_issues = [
                _new_issue(
                    "SEMANTIC_MATCHER_ERROR",
                    "Semantic matching failed due to an unexpected error.",
                )
            ]
    except AmbiguousFileExtractionError as exc:
        logger.warning(
            "Validation was blocked by ambiguous file extraction",
            extra={
                "validation_run_id": str(run_id),
                "client_id": str(client_id),
                "file_id": str(file_id),
                "standard_version_id": str(context.standard_version_id),
            },
        )
        status = ValidationStatus.FAILED
        structural_issues = [
            _new_issue(
                "EXTRACTION_AMBIGUOUS",
                f"{exc} Candidate details: "
                f"{json.dumps(exc.diagnostics, ensure_ascii=False)}",
            )
        ]
    except Exception:
        logger.exception(
            "Validation pipeline failed",
            extra={
                "validation_run_id": str(run_id),
                "client_id": str(client_id),
                "file_id": str(file_id),
                "standard_version_id": str(context.standard_version_id),
            },
        )
        status = ValidationStatus.FAILED
        structural_issues = [
            _new_issue(
                "VALIDATION_ERROR",
                "Validation could not complete due to an operational error.",
            )
        ]
    finally:
        for item in retrieved:
            try:
                await asyncio.to_thread(item.content.close)
            except Exception:
                pass

    completed_at = max(datetime.now(timezone.utc), started_at)
    result = _result(
        validation_run_id=run_id,
        client_id=context.client_id,
        file_id=context.file_id,
        standard_version_id=context.standard_version_id,
        status=status,
        issues=[*structural_issues, *semantic_issues],
        created_at=completed_at,
    )
    await persist_validation_result(db, result, started_at=started_at)
    return result
