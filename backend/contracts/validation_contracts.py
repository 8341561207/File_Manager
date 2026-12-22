"""Shared validation contracts consumed by Member 3."""
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from backend.contracts.common import ValidationStatus

class ValidationIssue(BaseModel):
    issue_code: str
    description: str
    expected_column: str | None = None
    actual_column: str | None = None
    evidence: dict | None = None
    suggested_column: str | None = None
    llm_equivalence_result: bool | None = None
    llm_confidence: str | None = None
    llm_explanation: str | None = None

class ValidationResult(BaseModel):
    contract_version: str = "1.0"
    validation_run_id: UUID
    client_id: UUID
    file_id: UUID
    standard_version_id: UUID
    overall_status: ValidationStatus
    issues: list[ValidationIssue] = Field(default_factory=list)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
