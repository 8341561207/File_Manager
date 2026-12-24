
"""Extract column headers and all data records from CSV/XLSX files."""

import asyncio
import csv
import io
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


class FileExtractionError(ValueError):
    """Raised when a CSV or XLSX file cannot be extracted."""


def _is_empty(value: Any) -> bool:
    return value is None or (
        isinstance(value, str) and not value.strip()
    )


def _validate_headers(headers: list[Any]) -> list[str]:
    if not headers:
        raise FileExtractionError("The file does not contain any headers.")

    normalized_headers = []

    for position, header in enumerate(headers):
        if _is_empty(header):
            raise FileExtractionError(
                f"Missing column header at position {position}."
            )

        name = str(header).strip()

        if name in normalized_headers:
            raise FileExtractionError(
                f"Duplicate column header: {name}."
            )

        normalized_headers.append(name)

    return normalized_headers


def _build_result(
    headers: list[str],
    records: list[list[Any]],
) -> dict:
    """Build column metadata, all records, and first non-empty samples."""

    sample_values = [None] * len(headers)
    formatted_records = []

    for row in records:
        record = {}

        for index, name in enumerate(headers):
            value = row[index] if index < len(row) else None
            record[name] = value

            if sample_values[index] is None and not _is_empty(value):
                sample_values[index] = value

        formatted_records.append(record)

    return {
        "columns": [
            {"name": name, "position": position}
            for position, name in enumerate(headers)
        ],
        "records": formatted_records,
        "sample_values": {
            name: value
            for name, value in zip(headers, sample_values)
        },
        "total_records": len(formatted_records),
    }


def _extract_csv(file_content: bytes) -> dict:
    try:
        text = file_content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FileExtractionError(
            "CSV must use UTF-8 or UTF-8 with BOM encoding."
        ) from exc

    if not text.strip():
        raise FileExtractionError("The CSV file is empty.")

    try:
        sample = text[:8192]

        try:
            dialect = csv.Sniffer().sniff(sample)
        except csv.Error:
            dialect = csv.excel

        reader = csv.reader(io.StringIO(text), dialect)
        rows = iter(reader)

        headers = _validate_headers(next(rows))
        records = []

        for row in rows:
            if not row or all(_is_empty(cell) for cell in row):
                continue

            if len(row) > len(headers):
                raise FileExtractionError(
                    "A CSV row contains more values than the header."
                )

            # Missing values are represented as None.
            normalized_row = row + [None] * (len(headers) - len(row))
            records.append(normalized_row)

        return _build_result(headers, records)

    except StopIteration as exc:
        raise FileExtractionError(
            "The CSV file does not contain a header row."
        ) from exc
    except csv.Error as exc:
        raise FileExtractionError(
            f"Unable to parse CSV file: {exc}"
        ) from exc


def _extract_xlsx(file_content: bytes) -> dict:
    workbook = None

    try:
        workbook = load_workbook(
            io.BytesIO(file_content),
            read_only=True,
            data_only=True,
        )

        if not workbook.worksheets:
            raise FileExtractionError(
                "The XLSX file does not contain a worksheet."
            )

        worksheet = workbook.worksheets[0]
        rows = worksheet.iter_rows(values_only=True)

        headers = _validate_headers(list(next(rows)))
        records = []

        for row in rows:
            if all(_is_empty(cell) for cell in row):
                continue

            if len(row) > len(headers) and any(
                not _is_empty(cell) for cell in row[len(headers):]
            ):
                raise FileExtractionError(
                    "An XLSX row contains data beyond the header columns."
                )

            normalized_row = list(row[:len(headers)])
            normalized_row.extend(
                [None] * (len(headers) - len(normalized_row))
            )

            records.append(normalized_row)

        return _build_result(headers, records)

    except FileExtractionError:
        raise
    except (StopIteration, IndexError) as exc:
        raise FileExtractionError(
            "The XLSX worksheet does not contain a header row."
        ) from exc
    except Exception as exc:
        raise FileExtractionError(
            f"Unable to read XLSX file: {exc}"
        ) from exc
    finally:
        if workbook is not None:
            workbook.close()


async def extract_file_data(
    file_content: bytes,
    file_format: str,
) -> dict:
    """Asynchronously extract column metadata and all records."""

    if not file_content:
        raise FileExtractionError("Uploaded file is empty.")

    extension = Path(file_format).suffix.lower()

    if not extension:
        extension = f".{file_format.lower().lstrip('.')}"

    if extension == ".csv":
        return await asyncio.to_thread(_extract_csv, file_content)

    if extension == ".xlsx":
        return await asyncio.to_thread(_extract_xlsx, file_content)

    raise FileExtractionError(
        f"Unsupported file format: {extension}. "
        "Only CSV and XLSX are supported."
    )
