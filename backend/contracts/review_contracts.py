"""Shared review decision contracts consumed by API and audit modules."""
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict
from backend.contracts.common import ReviewDecisionType

class ReviewDecision(BaseModel):
    contract_version: str = "1.0"
    review_id: UUID
    validation_run_id: UUID
    client_id: UUID
    file_id: UUID
    standard_version_id: UUID
    decision: ReviewDecisionType
    reason: str
    reviewed_by: UUID
    decided_at: datetime

    model_config = ConfigDict(from_attributes=True)
