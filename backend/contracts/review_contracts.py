"""Shared review and approval contracts."""

from datetime import datetime
from typing import Any
from pydantic import Field

from backend.contracts.common import (
    EntityId,
    ReviewDecisionType,
    ReviewStatus,
    SharedContract,
)
from backend.contracts.validation_contracts import ValidationIssue


class ReviewItem(SharedContract):
    """Validation result presented to a reviewer."""

    contract_version: str = "1.0"

    review_id: EntityId
    validation_run_id: EntityId
    client_id: EntityId
    client_name: str | None = None
    client_prefix: str | None = None
    file_id: EntityId
    standard_version_id: EntityId | None = None
    filename: str | None = None
    issues: list[ValidationIssue] = Field(default_factory=list)

    review_status: ReviewStatus
    expected_current_file_id: EntityId | None = None
    created_at: datetime


class ReviewDecisionRequest(SharedContract):
    """Decision submitted by an authorized reviewer."""

    contract_version: str = "1.0"

    review_id: EntityId
    validation_run_id: EntityId
    client_id: EntityId
    file_id: EntityId
    standard_version_id: EntityId | None = None
    expected_current_file_id: EntityId | None = None

    decision: ReviewDecisionType
    decision_reason: str | None = None
    transformations: dict[str, str] | None = None


class ReviewDecisionResponse(SharedContract):
    """Recorded review decision returned by the backend."""

    contract_version: str = "1.0"

    review_id: EntityId
    validation_run_id: EntityId
    client_id: EntityId
    file_id: EntityId
    standard_version_id: EntityId | None = None
    expected_current_file_id: EntityId | None = None

    decision: ReviewDecisionType
    decision_id: EntityId
    review_status: ReviewStatus
    decision_reason: str | None = None
    reviewed_by: EntityId | None = None
    reviewed_at: datetime


class TransformationOption(SharedContract):
    """Supported column transformation option."""

    id: str
    label: str
    description: str


class ReviewPreviewResponse(SharedContract):
    """First five extracted records and transformation metadata for a review."""

    contract_version: str = "1.0"

    review_id: EntityId
    columns: list[str] = Field(default_factory=list)
    records: list[dict[str, Any]] = Field(default_factory=list)
    total_rows: int = 0
    stored_transformations: dict[str, str] = Field(default_factory=dict)
    available_transformations: list[TransformationOption] = Field(default_factory=list)
