
"""Build a generic Pydantic file schema from extracted column data."""

import asyncio
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from backend.validation.schemas import (
    ColumnDefinition,
    FileSchema,
    NormalizedDataType,
)


def _is_empty(value: Any) -> bool:
    return value is None or (
        isinstance(value, str) and not value.strip()
    )


def _infer_data_type_sync(value: Any) -> NormalizedDataType:
    """Synchronous implementation used by the worker-thread wrappers."""
    if _is_empty(value):
        return "unknown"

    if isinstance(value, bool):
        return "boolean"

    if isinstance(value, datetime):
        return "datetime"

    if isinstance(value, date):
        return "date"

    if isinstance(value, int):
        return "integer"

    if isinstance(value, (float, Decimal)):
        return "decimal"

    if isinstance(value, str):
        value = value.strip()

        if value.lower() in {"true", "false"}:
            return "boolean"

        try:
            date.fromisoformat(value)
            return "date"
        except ValueError:
            pass

        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return "datetime"
        except ValueError:
            pass

        # Preserve identifiers such as 00123 as strings.
        if (
            len(value) > 1
            and value.startswith("0")
            and value[1].isdigit()
        ):
            return "string"

        try:
            number = Decimal(value)

            if not number.is_finite():
                return "string"

            if "." in value or "e" in value.lower():
                return "decimal"

            return "integer"

        except InvalidOperation:
            return "string"

    return "string"


async def infer_data_type(value: Any) -> NormalizedDataType:
    """Infer one value without running type parsing on the event loop."""
    return await asyncio.to_thread(_infer_data_type_sync, value)


def _infer_majority_type_sync(
    values: list[Any],
) -> NormalizedDataType:
    """Select the most frequent non-empty data type in a column."""

    non_empty_values = [
        value for value in values if not _is_empty(value)
    ]

    if not non_empty_values:
        return "unknown"

    inferred_types = [_infer_data_type_sync(value) for value in non_empty_values]

    type_counts = Counter(inferred_types)

    highest_count = max(type_counts.values())

    majority_types = [
        data_type
        for data_type, count in type_counts.items()
        if count == highest_count
    ]

    # Do not guess when two or more types have equal frequency.
    if len(majority_types) != 1:
        return "unknown"

    return majority_types[0]


async def _infer_majority_type(
    values: list[Any],
) -> NormalizedDataType:
    """Infer a column's majority type off the event loop."""
    return await asyncio.to_thread(_infer_majority_type_sync, values)


def _build_schema(
    extracted_data: dict,
    client_prefix: str,
    inferred_types: list[NormalizedDataType],
) -> FileSchema:
    """Construct the validated Pydantic schema."""

    columns = extracted_data["columns"]

    column_definitions = [
        ColumnDefinition(
            name=column["name"],
            position=column["position"],
            data_type=data_type,
        )
        for column, data_type in zip(columns, inferred_types)
    ]

    return FileSchema(
        client_prefix=client_prefix,
        columns=column_definitions,
    )


def _build_file_schema_sync(
    extracted_data: dict,
    client_prefix: str,
) -> FileSchema:
    """Validate extracted data and build a schema in a worker thread."""

    if not isinstance(extracted_data, dict):
        raise ValueError("Extracted data must be a dictionary.")

    columns = extracted_data.get("columns")
    records = extracted_data.get("records")

    if not isinstance(columns, list):
        raise ValueError("Extracted data must contain a columns list.")

    if not isinstance(records, list):
        raise ValueError("Extracted data must contain a records list.")

    for column in columns:
        if not isinstance(column, dict):
            raise ValueError("Each column must be a dictionary.")

        if "name" not in column or "position" not in column:
            raise ValueError(
                "Each column must contain name and position."
            )

    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Each record must be a dictionary.")

    column_values = [
        [
            record.get(column["name"])
            for record in records
        ]
        for column in columns
    ]

    inferred_types = [
        _infer_majority_type_sync(values)
        for values in column_values
    ]

    return _build_schema(
        extracted_data,
        client_prefix,
        inferred_types,
    )


async def build_file_schema(
    extracted_data: dict,
    client_prefix: str,
) -> FileSchema:
    """Build a generic file schema without blocking the event loop."""
    return await asyncio.to_thread(
        _build_file_schema_sync,
        extracted_data,
        client_prefix,
    )
