"""Shared validation contracts used by the validation module."""

from datetime import datetime

from pydantic import Field

from backend.contracts.common import (
    ConfidenceLevel,
    EntityId,
    SharedContract,
    ValidationStatus,
)
from backend.contracts.file_contracts import FileContext


class ValidationRequest(SharedContract):
    """Request to validate an uploaded file against its client standard."""

    contract_version: str = "1.0"
    file_context: FileContext


class ValidationIssue(SharedContract):
    """A structural or semantic issue found during validation."""

    issue_id: EntityId
    issue_type: str

    expected_column: str | None = None
    actual_column: str | None = None

    expected_data_type: str | None = None
    actual_data_type: str | None = None

    column_position: int | None = None
    semantic_suggestion: str | None = None
    confidence: ConfidenceLevel | None = None

    explanation: str
    requires_review: bool = False


class ValidationResult(SharedContract):
    """Complete validation result returned by the validation module."""

    contract_version: str = "1.0"

    validation_run_id: EntityId
    client_id: EntityId
    file_id: EntityId
    standard_version_id: EntityId

    overall_status: ValidationStatus
    issues: list[ValidationIssue] = Field(default_factory=list)

    created_at: datetime


class ValidationRunRequest(SharedContract):
    """Public request; internal storage metadata is always resolved server-side."""

    client_id: EntityId
    file_id: EntityId
