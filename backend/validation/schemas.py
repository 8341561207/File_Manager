
"""Generic Pydantic models used by the validation engine."""

from typing import Any, Literal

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


class SchemaColumnMatch(BaseModel):
    """A pair of differently named columns the model considers equivalent."""

    previous_column: str = Field(min_length=1)
    uploaded_column: str = Field(min_length=1)


class IngestionSchemaAnalysis(BaseModel):
    """Structured semantic matches and review summary for ingestion."""

    semantic_matches: list[SchemaColumnMatch] = Field(default_factory=list)
    summary: str = Field(min_length=1, max_length=1200)


class ExtractionIgnoredRow(BaseModel):
    """Source row excluded from the selected table with an explicit reason."""

    row_number: int = Field(ge=1)
    reason: str = Field(min_length=1)


class ExtractionCandidate(BaseModel):
    """A plausible table/header choice found during extraction."""

    sheet_name: str | None = None
    sheet_state: str | None = None
    table_name: str | None = None
    cell_range: str = Field(min_length=1)
    header_rows: list[int] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    original_headers: list[list[Any]] = Field(default_factory=list)
    score: float
    reason: str = Field(min_length=1)


class ExtractionDiagnostics(BaseModel):
    """Auditable extraction decisions while preserving the legacy result keys."""

    original_filename: str | None = None
    file_format: str
    status: Literal["clean", "warnings", "ambiguous"]
    selected_sheet: str | None = None
    selected_table: str | None = None
    table_bounds: str | None = None
    detected_header_rows: list[int] = Field(default_factory=list)
    original_headers: list[list[Any]] = Field(default_factory=list)
    record_row_numbers: list[int] = Field(default_factory=list)
    ignored_rows: list[ExtractionIgnoredRow] = Field(default_factory=list)
    ignored_row_count: int = Field(default=0, ge=0)
    omitted_ignored_row_details: int = Field(default=0, ge=0)
    excluded_columns: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    ambiguous: bool = False
    candidates: list[ExtractionCandidate] = Field(default_factory=list)
    worksheet_states: dict[str, str] = Field(default_factory=dict)


__all__ = [
    "NormalizedDataType",
    "ColumnDefinition",
    "FileSchema",
    "ColumnMatchResponse",
    "SchemaColumnMatch",
    "IngestionSchemaAnalysis",
    "ExtractionIgnoredRow",
    "ExtractionCandidate",
    "ExtractionDiagnostics",
    "FileContext",
    "ValidationIssue",
    "ValidationResult",
]
