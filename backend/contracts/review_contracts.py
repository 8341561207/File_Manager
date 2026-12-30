"""Shared review and approval contracts."""

from datetime import datetime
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
