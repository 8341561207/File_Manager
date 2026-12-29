
"""Tests for schema_builder.py."""

from datetime import date, datetime
import threading

import pytest

from backend.validation.schema_builder import (
    build_file_schema,
    infer_data_type,
)
from backend.validation.extractor import AmbiguousFileExtractionError
from backend.validation import schema_builder
from backend.validation.schemas import FileSchema


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Reyyi", "string"),
        ("23", "integer"),
        ("25000.50", "decimal"),
        ("true", "boolean"),
        ("2026-12-22", "date"),
        ("2026-12-22T10:30:00", "datetime"),
        ("00123", "string"),
        (None, "unknown"),
        ("   ", "unknown"),
        (23, "integer"),
        (25.5, "decimal"),
        (True, "boolean"),
        (date(2026, 12, 22), "date"),
        (datetime(2026, 12, 22, 10, 30), "datetime"),
    ],
)
@pytest.mark.asyncio
async def test_infer_data_type(value, expected):
    assert await infer_data_type(value) == expected


@pytest.mark.asyncio
async def test_build_file_schema():
    extracted_data = {
        "columns": [
            {"name": "Name", "position": 0},
            {"name": "Age", "position": 1},
            {"name": "Salary", "position": 2},
        ],
        "records": [
            {"Name": "Reyyi", "Age": "23", "Salary": "25000.50"},
            {"Name": "John", "Age": "25", "Salary": "30000.00"},
            {"Name": "Sam", "Age": "24", "Salary": "28000.50"},
        ],
        "total_records": 3,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert result.client_prefix == "ABC"
    assert len(result.columns) == 3

    assert result.columns[0].name == "Name"
    assert result.columns[0].data_type == "string"
    assert result.columns[0].position == 0

    assert result.columns[1].data_type == "integer"
    assert result.columns[2].data_type == "decimal"


@pytest.mark.asyncio
async def test_empty_column_gets_unknown_type():
    extracted_data = {
        "columns": [
            {"name": "Name", "position": 0},
            {"name": "Department", "position": 1},
        ],
        "records": [
            {"Name": "Reyyi", "Department": None},
            {"Name": "John", "Department": None},
        ],
        "total_records": 2,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert result.columns[1].data_type == "unknown"


@pytest.mark.asyncio
async def test_majority_data_type_is_selected():
    extracted_data = {
        "columns": [
            {"name": "Age", "position": 0},
        ],
        "records": [
            {"Age": "23"},
            {"Age": "25"},
            {"Age": "24"},
            {"Age": "unknown"},
            {"Age": "26"},
        ],
        "total_records": 5,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert result.columns[0].data_type == "integer"


@pytest.mark.asyncio
async def test_tied_data_types_return_unknown():
    extracted_data = {
        "columns": [
            {"name": "Value", "position": 0},
        ],
        "records": [
            {"Value": "23"},
            {"Value": "Reyyi"},
        ],
        "total_records": 2,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert result.columns[0].data_type == "unknown"


@pytest.mark.asyncio
async def test_empty_values_are_ignored_during_inference():
    extracted_data = {
        "columns": [
            {"name": "Age", "position": 0},
        ],
        "records": [
            {"Age": "23"},
            {"Age": None},
            {"Age": ""},
            {"Age": "25"},
        ],
        "total_records": 4,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert result.columns[0].data_type == "integer"


@pytest.mark.asyncio
async def test_invalid_extracted_data_is_rejected():
    with pytest.raises(ValueError, match="must contain a columns list"):
        await build_file_schema({}, "ABC")


@pytest.mark.asyncio
async def test_ambiguous_extraction_cannot_be_used_to_build_a_schema():
    with pytest.raises(AmbiguousFileExtractionError):
        await build_file_schema(
            {
                "extraction_status": "ambiguous",
                "diagnostics": {"candidates": []},
                "columns": [],
                "records": [],
            },
            "ABC",
        )


@pytest.mark.asyncio
async def test_result_is_pydantic_file_schema():
    extracted_data = {
        "columns": [{"name": "Age", "position": 0}],
        "records": [
            {"Age": "23"},
            {"Age": "24"},
        ],
        "total_records": 2,
    }

    result = await build_file_schema(extracted_data, "ABC")

    assert isinstance(result, FileSchema)


@pytest.mark.asyncio
async def test_schema_build_runs_in_worker_thread(monkeypatch):
    loop_thread_id = threading.get_ident()
    builder_thread_ids = []
    original_builder = schema_builder._build_file_schema_sync

    def tracked_builder(extracted_data, client_prefix):
        builder_thread_ids.append(threading.get_ident())
        return original_builder(extracted_data, client_prefix)

    monkeypatch.setattr(
        schema_builder, "_build_file_schema_sync", tracked_builder
    )
    result = await build_file_schema(
        {
            "columns": [{"name": "Age", "position": 0}],
            "records": [{"Age": "23"}],
        },
        "ABC",
    )

    assert result.columns[0].data_type == "integer"
    assert builder_thread_ids[0] != loop_thread_id


@pytest.mark.asyncio
async def test_schema_builder_worker_exception_is_propagated(monkeypatch):
    def fail_builder(_extracted_data, _client_prefix):
        raise ValueError("schema worker failed")

    monkeypatch.setattr(
        schema_builder, "_build_file_schema_sync", fail_builder
    )

    with pytest.raises(ValueError, match="schema worker failed"):
        await build_file_schema(
            {"columns": [], "records": []},
            "ABC",
        )
