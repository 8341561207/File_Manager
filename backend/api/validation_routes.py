"""Validation execution and result endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.access_control.scoping import enforce_client_scope
from backend.contracts.validation_contracts import ValidationResult, ValidationRunRequest
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.database.models.validation_runs import ValidationRun
from backend.database.session import get_db
from backend.validation.service import validate_file


router = APIRouter(prefix="/validations", tags=["validation"])


def _validation_result(run: ValidationRun, issues: list[ValidationIssueModel]) -> ValidationResult:
    return ValidationResult(
        validation_run_id=run.validation_run_id,
        client_id=run.client_id,
        file_id=run.file_id,
        standard_version_id=run.standard_version_id,
        overall_status=run.status,
        created_at=run.completed_at or run.started_at,
        issues=[{
            "issue_id": item.issue_id,
            "issue_type": item.issue_type,
            "expected_column": item.expected_column,
            "actual_column": item.actual_column,
            "expected_data_type": item.expected_data_type,
            "actual_data_type": item.actual_data_type,
            "column_position": item.column_position,
            "semantic_suggestion": item.semantic_suggestion,
            "confidence": item.confidence,
            "explanation": item.explanation,
            "requires_review": item.requires_review,
        } for item in issues],
    )


@router.post("", response_model=ValidationResult, status_code=status.HTTP_201_CREATED)
async def run_validation(
    payload: ValidationRunRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("validations:run")),
):
    await enforce_client_scope(db, user, payload.client_id)
    from backend.core.exceptions import ClientNotFoundError, FileNotFoundError, StandardVersionNotFoundError
    try:
        return await validate_file(db, file_id=payload.file_id, client_id=payload.client_id)
    except (ClientNotFoundError, FileNotFoundError, StandardVersionNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{validation_run_id}", response_model=ValidationResult)
async def get_validation_result(
    validation_run_id: UUID,
    client_id: UUID,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("validations:read")),
):
    await enforce_client_scope(db, user, client_id)
    run = await db.scalar(select(ValidationRun).where(
        ValidationRun.validation_run_id == validation_run_id,
        ValidationRun.client_id == client_id,
    ))
    if run is None:
        raise HTTPException(status_code=404, detail="Validation run was not found for this client.")
    issues = (await db.scalars(select(ValidationIssueModel).where(
        ValidationIssueModel.validation_run_id == validation_run_id
    ).order_by(ValidationIssueModel.created_at, ValidationIssueModel.issue_id))).all()
    return _validation_result(run, list(issues))
