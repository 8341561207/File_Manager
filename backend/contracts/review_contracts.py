"""Shared review and approval contracts."""

from datetime import datetime

from backend.contracts.common import (
    EntityId,
    ReviewDecisionType,
    SharedContract,
)


class ReviewItem(SharedContract):
    """Validation result presented to a reviewer."""

    contract_version: str = "1.0"

    review_id: EntityId
    validation_run_id: EntityId
    client_id: EntityId
    file_id: EntityId
    standard_version_id: EntityId

    review_status: str
    created_at: datetime


class ReviewDecisionRequest(SharedContract):
    """Decision submitted by an authorized reviewer."""

    contract_version: str = "1.0"
    decision: ReviewDecisionType
    decision_reason: str | None = None


class ReconsiderDecisionRequest(SharedContract):
    """Reconsideration of an eligible previously rejected ValidationRun."""

    contract_version: str = "1.0"
    decision: ReviewDecisionType
    decision_reason: str | None = None


class ReviewDecisionResponse(SharedContract):
    """Recorded review decision returned by the backend."""

    contract_version: str = "1.0"

    review_id: EntityId
    validation_run_id: EntityId
    client_id: EntityId
    file_id: EntityId
    standard_version_id: EntityId

    decision: ReviewDecisionType
    decision_reason: str | None = None
    reviewed_by: EntityId
    reviewed_at: datetime