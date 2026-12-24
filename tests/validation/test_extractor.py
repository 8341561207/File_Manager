
"""Tests for CSV and XLSX file extraction."""

import io
import threading

import pytest
from openpyxl import Workbook

from backend.validation import extractor
from backend.validation.extractor import (
    FileExtractionError,
    extract_file_data,
)


def create_xlsx(headers, rows=None):
    """Create an in-memory XLSX file for testing."""
    workbook = Workbook()
    worksheet = workbook.active

    worksheet.append(headers)

    for row in rows or []:
        worksheet.append(row)

    file_buffer = io.BytesIO()
    workbook.save(file_buffer)
    workbook.close()

    return file_buffer.getvalue()


@pytest.mark.asyncio
async def test_extract_valid_csv():
    content = b"Name,Age,Salary\nReyyi,23,25000\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
        {"name": "Salary", "position": 2},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
        "Salary": "25000",
    }


@pytest.mark.asyncio
async def test_extract_valid_xlsx():
    content = create_xlsx(
        ["Name", "Age"],
        [["Reyyi", 23]],
    )

    result = await extract_file_data(content, ".xlsx")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": 23,
    }


@pytest.mark.asyncio
async def test_extract_csv_with_empty_column():
    content = b"Name,Age,Salary\nReyyi,,\n"

    result = await extract_file_data(content, ".csv")

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": None,
        "Salary": None,
    }


@pytest.mark.asyncio
async def test_extract_csv_skips_blank_rows():
    content = b"Name,Age\n,\nReyyi,23\n"

    result = await extract_file_data(content, ".csv")

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
    }


@pytest.mark.asyncio
async def test_extract_rejects_empty_file():
    with pytest.raises(FileExtractionError, match="empty"):
        await extract_file_data(b"", ".csv")


@pytest.mark.asyncio
async def test_extract_rejects_missing_header():
    content = b",Age,Salary\n"

    with pytest.raises(FileExtractionError, match="Missing column header"):
        await extract_file_data(content, ".csv")


@pytest.mark.asyncio
async def test_extract_rejects_duplicate_headers():
    content = b"Name,Age,Name\n"

    with pytest.raises(FileExtractionError, match="Duplicate column header"):
        await extract_file_data(content, ".csv")


@pytest.mark.asyncio
async def test_extract_rejects_unsupported_format():
    with pytest.raises(FileExtractionError, match="Unsupported file format"):
        await extract_file_data(b"some data", ".txt")


@pytest.mark.asyncio
async def test_extract_semicolon_separated_csv():
    content = b"Name;Age\nReyyi;23\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
    }


@pytest.mark.asyncio
async def test_extract_rejects_invalid_xlsx():
    with pytest.raises(FileExtractionError, match="Unable to read XLSX"):
        await extract_file_data(b"not an excel file", ".xlsx")


@pytest.mark.asyncio
async def test_csv_parser_runs_in_worker_thread(monkeypatch):
    loop_thread_id = threading.get_ident()
    parser_thread_ids = []

    def parser(_content):
        parser_thread_ids.append(threading.get_ident())
        return {"columns": [], "records": [], "total_records": 0}

    monkeypatch.setattr(extractor, "_extract_csv", parser)

    result = await extract_file_data(b"header\n", ".csv")

    assert result["records"] == []
    assert parser_thread_ids[0] != loop_thread_id


@pytest.mark.asyncio
async def test_csv_parser_worker_exception_is_propagated(monkeypatch):
    def parser(_content):
        raise FileExtractionError("worker parse failed")

    monkeypatch.setattr(extractor, "_extract_csv", parser)

    with pytest.raises(FileExtractionError, match="worker parse failed"):
        await extract_file_data(b"header\n", ".csv")
