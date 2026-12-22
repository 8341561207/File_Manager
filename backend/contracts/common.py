"""Shared enums and common contract fields.

Confirm enum values and identifiers with all members before implementation.
"""
from datetime import datetime
from enum import StrEnum
from uuid import UUID
from pydantic import BaseModel, ConfigDict

class FileType(StrEnum):
    STANDARD = "STANDARD"
    SUBMISSION = "SUBMISSION"

class FileStatus(StrEnum):
    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"

class ValidationStatus(StrEnum):
    PASSED = "PASSED"
    ISSUES_FOUND = "ISSUES_FOUND"
    FAILED = "FAILED"

class ReviewDecisionType(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"

class SharedContract(BaseModel):
    model_config = ConfigDict(from_attributes=True)
