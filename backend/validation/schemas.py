
"""Generic Pydantic models used by the validation engine."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Reuse shared contracts. Do not redefine these models locally.
from backend.contracts.file_contracts import FileContext
from backend.contracts.validation_contracts import (
    ValidationIssue,
    ValidationResult,
)


NormalizedDataType = Literal[
    "string",
    "integer",
    "decimal",
    "date",
    "datetime",
    "boolean",
    "unknown",
]


class ColumnDefinition(BaseModel):
    """Represents one column in a file schema."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1)
    data_type: NormalizedDataType
    position: int = Field(ge=0)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def validate_column_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Column name cannot be empty.")
        return value


class FileSchema(BaseModel):
    """Generic schema representing a client's file structure."""

    model_config = ConfigDict(str_strip_whitespace=True)

    client_prefix: str = Field(min_length=1)
    columns: list[ColumnDefinition]


class ColumnMatchResponse(BaseModel):
    """Structured response expected from semantic column matching."""

    standard_column: str = Field(min_length=1)
    uploaded_column: str = Field(min_length=1)
    is_equivalent: bool
    confidence: Literal["High", "Medium", "Low"]
    explanation: str = Field(min_length=1)


__all__ = [
    "NormalizedDataType",
    "ColumnDefinition",
    "FileSchema",
    "ColumnMatchResponse",
    "FileContext",
    "ValidationIssue",
    "ValidationResult",
]
