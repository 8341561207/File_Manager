"""Shared types, enums, and base models for application contracts."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


# Shared identifier type
EntityId = UUID


class FileType(StrEnum):
    STANDARD = "STANDARD"
    SUBMISSION = "SUBMISSION"


class FileStatus(StrEnum):
    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    DELETED = "DELETED"


class ValidationStatus(StrEnum):
    PASSED = "PASSED"
    ISSUES_FOUND = "ISSUES_FOUND"
    FAILED = "FAILED"


class ReviewDecisionType(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ReviewStatus(StrEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED_PENDING_ACTIVATION = "APPROVED_PENDING_ACTIVATION"
    ACTIVATED = "ACTIVATED"
    REJECTED = "REJECTED"
    ACTIVATION_FAILED = "ACTIVATION_FAILED"
    STALE_CONFLICT = "STALE_CONFLICT"


class FileVersionStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    REJECTED = "REJECTED"


class ConfidenceLevel(StrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class SharedContract(BaseModel):
    """Base configuration shared by Pydantic contract models."""

    model_config = ConfigDict(from_attributes=True)


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    from datetime import timezone

    return datetime.now(timezone.utc)
