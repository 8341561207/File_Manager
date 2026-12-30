"""Deterministic CSV/XLSX table extraction with source diagnostics."""

import asyncio
import csv
import io
import math
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from statistics import mode
from typing import Any, Sequence

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries

from backend.validation.schemas import (
    ExtractionCandidate,
    ExtractionDiagnostics,
    ExtractionIgnoredRow,
)


MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_XLSX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_SOURCE_ROWS = 200_000
MAX_SOURCE_CELLS = 2_000_000
MAX_DIAGNOSTIC_ROWS = 500
SUPPORTED_DELIMITERS = (",", ";", "\t", "|")


class FileExtractionError(ValueError):
    """Raised when a CSV or XLSX file cannot be extracted."""


class AmbiguousFileExtractionError(FileExtractionError):
    """An extraction decision is ambiguous and must be resolved first."""

    def __init__(self, message: str, diagnostics: dict[str, Any]):
        super().__init__(message)
        self.diagnostics = diagnostics

    def as_detail(self) -> dict[str, Any]:
        """Return safe, actionable diagnostics for the HTTP response."""
        return {
            "message": str(self),
            "diagnostics": self.diagnostics,
        }


@dataclass(frozen=True)
class _SourceRow:
    row_number: int
    cells: dict[int, Any]
    blank_before: bool = False
    hidden: bool = False


@dataclass
class _TableCandidate:
    sheet_name: str | None
    sheet_state: str | None
    table_name: str | None
    min_row: int
    max_row: int
    min_col: int
    max_col: int
    source_columns: list[int]
    header_rows: tuple[int, ...]
    headers: list[str | None]
    original_headers: list[list[Any]]
    excluded_columns: list[dict[str, Any]]
    blank_before_header: bool
    score: float
    reason: str
    header_error: str | None = None
    explicit_table: bool = False

    @property
    def cell_range(self) -> str:
        start = f"{get_column_letter(self.min_col)}{self.min_row}"
        end = f"{get_column_letter(self.max_col)}{self.max_row}"
        return f"{start}:{end}"

    @property
    def signature(self) -> tuple[str | None, ...]:
        return tuple(
            header.casefold() if header is not None else None
            for header in self.headers
        )

    @property
    def raw_signature(self) -> tuple[str | None, ...]:
        if not self.original_headers:
            return ()
        last_header = self.original_headers[-1]
        return tuple(
            part.casefold() if (part := _as_header_part(
                last_header[column - self.min_col]
            )) else None
            for column in self.source_columns
        )


def _is_empty(value: Any) -> bool:
    return value is None or (
        isinstance(value, str) and not value.strip()
    )


def _as_header_part(value: Any) -> str | None:
    if _is_empty(value):
        return None
    return re.sub(r"\s+", " ", str(value).replace("\r", " ").replace("\n", " ")).strip()


def _row_is_empty(row: _SourceRow) -> bool:
    return all(_is_empty(value) for value in row.cells.values())


def _candidate_row_values(row: _SourceRow, candidate: _TableCandidate) -> list[Any]:
    return [row.cells.get(column) for column in candidate.source_columns]


def _candidate_row_key(
    row: _SourceRow,
    candidate: _TableCandidate,
) -> tuple[str | None, ...]:
    return tuple(
        part.casefold() if (part := _as_header_part(value)) else None
        for value in _candidate_row_values(row, candidate)
    )


def _record_result(
    headers: list[str],
    records: list[dict[str, Any]],
    diagnostics: ExtractionDiagnostics,
) -> dict[str, Any]:
    samples: dict[str, Any] = {name: None for name in headers}
    for record in records:
        for name in headers:
            if samples[name] is None and not _is_empty(record.get(name)):
                samples[name] = record[name]
    return {
        "columns": [
            {"name": name, "position": position}
            for position, name in enumerate(headers)
        ],
        "records": records,
        "sample_values": samples,
        "total_records": len(records),
        "extraction_status": diagnostics.status,
        "diagnostics": diagnostics.model_dump(mode="json"),
    }


def _json_safe_cell(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "item"):
        return _json_safe_cell(value.item())
    return str(value)


def _ambiguous_result(
    *,
    file_format: str,
    filename: str | None,
    message: str,
    candidates: list[_TableCandidate] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    diagnostics = ExtractionDiagnostics(
        original_filename=filename,
        file_format=file_format,
        status="ambiguous",
        ambiguous=True,
        warnings=[message, *(warnings or [])],
        candidates=[
            ExtractionCandidate(
                sheet_name=candidate.sheet_name,
                sheet_state=candidate.sheet_state,
                table_name=candidate.table_name,
                cell_range=candidate.cell_range,
                header_rows=list(candidate.header_rows),
                columns=[header or "" for header in candidate.headers],
                original_headers=candidate.original_headers,
                score=round(candidate.score, 3),
                reason=candidate.header_error or candidate.reason,
            )
            for candidate in candidates or []
        ],
    )
    return _record_result([], [], diagnostics)


def _decode_csv(file_content: bytes) -> tuple[str, str, list[str]]:
    warnings = []
    if file_content.startswith((b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")):
        encoding = "utf-32"
    elif file_content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif file_content.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"
    try:
        return file_content.decode(encoding), encoding, warnings
    except UnicodeDecodeError:
        try:
            return file_content.decode("cp1252"), "cp1252", [
                "CSV encoding was interpreted as Windows-1252 after UTF decoding failed."
            ]
        except UnicodeDecodeError as exc:
            raise FileExtractionError(
                "CSV encoding could not be detected as UTF-8, UTF-16, or Windows-1252."
            ) from exc


def _delimiter_score(sample: str, delimiter: str) -> tuple[float, int]:
    try:
        rows = list(csv.reader(
            io.StringIO(sample, newline=""),
            delimiter=delimiter,
        ))[:30]
    except csv.Error:
        return 0.0, 0
    widths = [len(row) for row in rows if row and any(not _is_empty(cell) for cell in row)]
    if not widths or max(widths) <= 1:
        return 0.0, 0
    common_width = mode(widths)
    consistency = sum(width == common_width for width in widths) / len(widths)
    return (common_width - 1) * consistency, common_width


def _detect_delimiter(
    text: str,
    explicit_delimiter: str | None,
) -> tuple[str, list[_TableCandidate], list[str]]:
    if explicit_delimiter is not None:
        if explicit_delimiter not in SUPPORTED_DELIMITERS:
            raise FileExtractionError(
                "CSV delimiter must be comma, semicolon, tab, or pipe."
            )
        return explicit_delimiter, [], []

    sample = text[:65536]
    scores = {
        delimiter: _delimiter_score(sample, delimiter)
        for delimiter in SUPPORTED_DELIMITERS
    }
    highest = max(score for score, _ in scores.values())
    if highest == 0:
        return ",", [], []

    contenders = [
        delimiter
        for delimiter, (score, _) in scores.items()
        if math.isclose(score, highest, rel_tol=0, abs_tol=0.15)
    ]
    try:
        sniffed = csv.Sniffer().sniff(
            sample,
            delimiters="".join(SUPPORTED_DELIMITERS),
        ).delimiter
    except csv.Error:
        sniffed = None

    if len(contenders) == 1:
        return contenders[0], [], []
    if sniffed in contenders:
        return sniffed, [], [
            f"Delimiter selection was close; CSV Sniffer selected {sniffed!r}."
        ]

    candidates = [
        _TableCandidate(
            sheet_name=None,
            sheet_state=None,
            table_name=None,
            min_row=1,
            max_row=1,
            min_col=1,
            max_col=max(1, scores[delimiter][1]),
            source_columns=list(range(1, max(1, scores[delimiter][1]) + 1)),
            header_rows=(),
            headers=[],
            original_headers=[],
            excluded_columns=[],
            blank_before_header=False,
            score=scores[delimiter][0],
            reason=f"Possible CSV delimiter {delimiter!r}.",
        )
        for delimiter in contenders
    ]
    return "", candidates, ["CSV delimiter could not be selected confidently."]


def _source_rows_from_csv(text: str, delimiter: str) -> list[_SourceRow]:
    reader = csv.reader(
        io.StringIO(text, newline=""),
        delimiter=delimiter,
        strict=True,
    )
    rows = []
    previous_line = 0
    cell_count = 0
    try:
        for row in reader:
            if len(rows) >= MAX_SOURCE_ROWS:
                raise FileExtractionError(
                    f"CSV exceeds the {MAX_SOURCE_ROWS:,}-row extraction limit."
                )
            cells = {
                position: value
                for position, value in enumerate(row, start=1)
            }
            row_number = previous_line + 1
            previous_line = reader.line_num
            rows.append(_SourceRow(
                row_number=row_number,
                cells=cells,
                blank_before=bool(rows) and _row_is_empty(rows[-1]),
            ))
            cell_count += len(cells)
            if cell_count > MAX_SOURCE_CELLS:
                raise FileExtractionError(
                    f"CSV exceeds the {MAX_SOURCE_CELLS:,}-cell extraction limit."
                )
    except csv.Error as exc:
        raise FileExtractionError(f"Unable to parse CSV file: {exc}") from exc
    return rows


def _normalise_headers(
    rows: Sequence[_SourceRow],
    header_rows: tuple[int, ...],
    min_col: int,
    max_col: int,
    merged_headers: dict[tuple[int, int], Any] | None = None,
) -> tuple[list[str | None], list[list[Any]], str | None]:
    by_number = {row.row_number: row for row in rows}
    raw_headers = []
    normalized_parts: list[list[str]] = [[] for _ in range(min_col, max_col + 1)]
    merged_headers = merged_headers or {}

    for row_number in header_rows:
        row = by_number.get(row_number)
        if row is None:
            return [], [], "One or more configured header rows do not exist."
        raw = [
            merged_headers.get((row_number, column), row.cells.get(column))
            for column in range(min_col, max_col + 1)
        ]
        raw_headers.append(raw)
        for offset, value in enumerate(raw):
            part = _as_header_part(value)
            if part:
                normalized_parts[offset].append(part)

    headers: list[str | None] = []
    for parts in normalized_parts:
        headers.append(" ".join(parts) if parts else None)
    return headers, raw_headers, None


def _lookahead_rows(
    rows: Sequence[_SourceRow],
    after_row: int,
    limit: int = 8,
) -> list[_SourceRow]:
    following = []
    found_content = False
    for row in rows:
        if row.row_number <= after_row:
            continue
        if _row_is_empty(row):
            if found_content:
                break
            continue
        following.append(row)
        found_content = True
        if len(following) >= limit:
            break
    return following


def _is_data_scalar(value: Any) -> bool:
    if _is_empty(value):
        return False
    if isinstance(value, (bool, int, float, Decimal)):
        return True
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return True
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(
        re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", text)
        or re.fullmatch(
            r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T\s]\d{2}:\d{2}(?::\d{2})?)?",
            text,
        )
        or re.fullmatch(r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}", text)
        or re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", text)
        or re.fullmatch(r"\+?\d[\d\s()-]{5,}", text)
    )


def _row_has_data_scalar(row: _SourceRow) -> bool:
    return any(_is_data_scalar(value) for value in row.cells.values())


def _is_multiline_header(
    first: _SourceRow,
    second: _SourceRow,
    merged_header_rows: set[int] | None = None,
) -> bool:
    if second.row_number != first.row_number + 1:
        return False
    if _row_has_data_scalar(second):
        return False
    if first.row_number in (merged_header_rows or set()):
        return True
    if _row_has_data_scalar(first):
        return False
    first_values = [
        part.casefold()
        for value in first.cells.values()
        if (part := _as_header_part(value))
    ]
    repeated_groups = len(first_values) != len(set(first_values))
    populated_cols = [
        col for col, value in first.cells.items() if not _is_empty(value)
    ]
    has_gaps = bool(populated_cols) and any(
        _is_empty(first.cells.get(col))
        for col in range(min(populated_cols), max(populated_cols) + 1)
    )
    return repeated_groups or has_gaps


def _candidate_score(
    rows: Sequence[_SourceRow],
    candidate: _TableCandidate,
) -> tuple[float, int]:
    width = candidate.max_col - candidate.min_col + 1
    populated_headers = sum(header is not None for header in candidate.headers)
    if width == 0 or populated_headers == 0:
        return 0.0, 0
    uniqueness = len({
        header.casefold()
        for header in candidate.headers
        if header is not None
    }) / populated_headers
    alphabetic_headers = sum(
        any(character.isalpha() for character in header)
        for header in candidate.headers
        if header is not None
    ) / populated_headers
    text_ratio = sum(
        any(isinstance(value, str) for value in raw_row)
        for raw_row in candidate.original_headers
    ) / max(1, len(candidate.original_headers))
    support = 0
    examined = 0
    column_kinds: dict[int, list[str]] = {
        column: [] for column in candidate.source_columns
    }
    for row in _lookahead_rows(rows, max(candidate.header_rows)):
        if row.row_number > candidate.max_row and candidate.explicit_table:
            continue
        if _candidate_row_key(row, candidate) == candidate.signature:
            continue
        examined += 1
        in_range = sum(
            not _is_empty(row.cells.get(column))
            for column in candidate.source_columns
        )
        for column in candidate.source_columns:
            value = row.cells.get(column)
            if _is_empty(value):
                continue
            if isinstance(value, bool):
                kind = "boolean"
            elif isinstance(value, (int, float)):
                kind = "number"
            elif hasattr(value, "isoformat") and not isinstance(value, str):
                kind = "date"
            elif isinstance(value, str) and re.fullmatch(
                r"[-+]?\d+(?:[.,]\d+)?", value.strip()
            ):
                kind = "number"
            else:
                kind = "text"
            column_kinds[column].append(kind)
        outside = any(
            not _is_empty(value)
            for column, value in row.cells.items()
            if column < candidate.min_col or column > candidate.max_col
        )
        if not outside and in_range >= 1:
            support += 1
    density = populated_headers / width
    support_ratio = support / max(1, examined)
    consistency = sum(
        max((kinds.count(kind) for kind in set(kinds)), default=0)
        / max(1, len(kinds))
        for kinds in column_kinds.values()
    ) / max(1, len(column_kinds))
    score = (
        2.0 * density
        + uniqueness
        + 0.35 * text_ratio
        + 2.0 * alphabetic_headers
        + min(support, 8) * 0.45
        + support_ratio
        + consistency
        + (1.25 if len(candidate.header_rows) > 1 else 0.0)
        + (1.0 if candidate.explicit_table else 0.0)
    )
    return score, support


def _make_candidate(
    rows: Sequence[_SourceRow],
    header_rows: tuple[int, ...],
    *,
    sheet_name: str | None,
    sheet_state: str | None,
    table_name: str | None = None,
    table_bounds: tuple[int, int, int, int] | None = None,
    merged_headers: dict[tuple[int, int], Any] | None = None,
    explicit_table: bool = False,
) -> _TableCandidate | None:
    by_number = {row.row_number: row for row in rows}
    if any(row_number not in by_number for row_number in header_rows):
        return None
    if table_bounds is not None:
        min_col, min_row, max_col, max_row = table_bounds
        if any(row_number < min_row or row_number > max_row for row_number in header_rows):
            return None
    else:
        header_cells = [
            column
            for row_number in header_rows
            for column in by_number[row_number].cells
        ]
        following_rows = _lookahead_rows(rows, max(header_rows), limit=4)
        following_cells = [
            column
            for row in following_rows
            for column in row.cells
        ]
        table_columns = header_cells + following_cells
        if not table_columns:
            return None
        min_col, max_col = min(table_columns), max(table_columns)
        min_row = min(header_rows)
        max_row = max((row.row_number for row in rows), default=max(header_rows))

    headers, original_headers, header_error = _normalise_headers(
        rows,
        header_rows,
        min_col,
        max_col,
        merged_headers,
    )
    source_columns = []
    selected_headers: list[str | None] = []
    excluded_columns = []
    for offset, header in enumerate(headers):
        column = min_col + offset
        if header is None:
            has_data = any(
                not _is_empty(row.cells.get(column))
                for row in rows
                if row.row_number > max(header_rows)
                and (table_bounds is None or row.row_number <= max_row)
            )
            if has_data:
                header_error = (
                    f"Column {get_column_letter(column)} has data but no header."
                )
                source_columns.append(column)
                selected_headers.append(None)
            else:
                excluded_columns.append({
                    "source_column": column,
                    "original_header": [
                        raw[offset] for raw in original_headers
                    ],
                    "reason": "entirely_empty_column",
                })
            continue
        source_columns.append(column)
        selected_headers.append(header)

    candidate = _TableCandidate(
        sheet_name=sheet_name,
        sheet_state=sheet_state,
        table_name=table_name,
        min_row=min_row,
        max_row=max_row,
        min_col=min_col,
        max_col=max_col,
        source_columns=source_columns,
        header_rows=header_rows,
        headers=selected_headers,
        original_headers=original_headers,
        excluded_columns=excluded_columns,
        blank_before_header=by_number[min(header_rows)].blank_before,
        score=0.0,
        reason=(
            "Excel named table supplies an explicit boundary."
            if explicit_table
            else "Header and following-row structure indicate a table."
        ),
        header_error=header_error,
        explicit_table=explicit_table,
    )
    populated = sum(header is not None for header in headers)
    if populated == 0:
        return None
    score, support = _candidate_score(rows, candidate)
    candidate.score = score
    if explicit_table or support > 0 or len([
        row for row in rows if not _row_is_empty(row)
    ]) == len(header_rows):
        return candidate
    return None


def _find_candidates(
    rows: Sequence[_SourceRow],
    *,
    sheet_name: str | None,
    sheet_state: str | None,
    header_rows: tuple[int, ...] | None = None,
    merged_headers: dict[tuple[int, int], Any] | None = None,
    merged_header_rows: set[int] | None = None,
) -> list[_TableCandidate]:
    nonempty_rows = [row for row in rows if not _row_is_empty(row)]
    if header_rows is not None:
        candidate = _make_candidate(
            rows,
            header_rows,
            sheet_name=sheet_name,
            sheet_state=sheet_state,
            merged_headers=merged_headers,
        )
        return [candidate] if candidate else []

    candidates = []
    for index, row in enumerate(nonempty_rows):
        combos = [(row.row_number,)]
        if index + 1 < len(nonempty_rows):
            next_row = nonempty_rows[index + 1]
            if _is_multiline_header(row, next_row, merged_header_rows):
                combos.append((row.row_number, next_row.row_number))
        for combo in combos:
            candidate = _make_candidate(
                rows,
                combo,
                sheet_name=sheet_name,
                sheet_state=sheet_state,
                merged_headers=merged_headers,
            )
            if candidate:
                candidates.append(candidate)
    filtered = []
    for candidate in sorted(candidates, key=lambda item: min(item.header_rows)):
        row_number = min(candidate.header_rows)
        source_row = next(
            (row for row in rows if row.row_number == row_number),
            None,
        )
        repeated = (
            len(candidate.header_rows) == 1
            and source_row is not None
            and not source_row.blank_before
            and any(
                len(previous.header_rows) == 1
                and previous.sheet_name == candidate.sheet_name
                and max(previous.header_rows) < row_number
                and _matches_repeated_header(
                    candidate.raw_signature,
                    (previous.raw_signature,),
                )
                for previous in filtered
            )
        )
        if not repeated:
            filtered.append(candidate)
    return filtered


def _choose_candidate(
    candidates: list[_TableCandidate],
    *,
    file_format: str,
    filename: str | None,
    requested_sheet: str | None,
    requested_table: str | None,
    warnings: list[str],
) -> _TableCandidate | dict[str, Any]:
    filtered = [
        candidate
        for candidate in candidates
        if (requested_sheet is None or candidate.sheet_name == requested_sheet)
        and (requested_table is None or candidate.table_name == requested_table)
    ]
    if not filtered:
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message="No table candidate matched the requested sheet, table, or header rows.",
            candidates=candidates,
            warnings=warnings,
        )

    filtered.sort(key=lambda candidate: candidate.score, reverse=True)
    top = filtered[0]
    if requested_sheet is None:
        visible = [
            candidate for candidate in filtered
            if candidate.sheet_state == "visible"
        ]
        hidden = [
            candidate for candidate in filtered
            if candidate.sheet_state in {"hidden", "veryHidden"}
        ]
        if visible and hidden:
            return _ambiguous_result(
                file_format=file_format,
                filename=filename,
                message=(
                    "Plausible tables exist on both visible and hidden worksheets; "
                    "select a worksheet explicitly."
                ),
                candidates=[*visible, *hidden],
                warnings=warnings,
            )
    def _is_data_row_inside_top(candidate: _TableCandidate) -> bool:
        if (
            candidate.sheet_name != top.sheet_name
            or min(candidate.header_rows) <= max(top.header_rows)
            or set(candidate.source_columns) != set(top.source_columns)
        ):
            return False
        top_all_text = all(
            isinstance(value, str) and not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", value.strip())
            for raw_row in top.original_headers
            for value in raw_row
            if not _is_empty(value)
        )
        candidate_has_numeric = any(
            isinstance(value, (int, float))
            or (isinstance(value, str) and re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", value.strip()))
            for raw_row in candidate.original_headers
            for value in raw_row
            if not _is_empty(value)
        )
        return top_all_text and candidate_has_numeric

    def _is_narrow_metadata_above_top(candidate: _TableCandidate) -> bool:
        return (
            candidate.sheet_name == top.sheet_name
            and max(candidate.header_rows) < min(top.header_rows)
            and sum(1 for header in candidate.headers if header is not None)
            < sum(1 for header in top.headers if header is not None)
        )

    def _is_trailing_footer_note(candidate: _TableCandidate) -> bool:
        non_empty = [header for header in candidate.headers if header is not None]
        return (
            candidate.sheet_name == top.sheet_name
            and min(candidate.header_rows) > max(top.header_rows)
            and len(non_empty) == 1
            and _is_explicit_footer_note(non_empty[0])
        )

    def _better_table_below_title(candidate: _TableCandidate) -> _TableCandidate | None:
        if min(candidate.header_rows) <= max(top.header_rows):
            return None
        candidate_width = sum(1 for header in candidate.headers if header is not None)
        better = [
            other
            for other in filtered
            if other is not top
            and other is not candidate
            and other.sheet_name == candidate.sheet_name
            and min(other.header_rows) > max(candidate.header_rows)
            and sum(1 for header in other.headers if header is not None) > candidate_width
            and other.score >= candidate.score
        ]
        if not better:
            return None
        return max(
            better,
            key=lambda item: (item.score, -min(item.header_rows)),
        )

    separated_candidates: list[_TableCandidate] = []
    seen_ranges: set[tuple[str | None, tuple[int, ...], int, int]] = set()
    for candidate in filtered[1:]:
        if (
            candidate.blank_before_header
            and candidate.score >= top.score - 2.0
            and not _is_data_row_inside_top(candidate)
            and not _is_narrow_metadata_above_top(candidate)
            and not _is_trailing_footer_note(candidate)
        ):
            replacement = _better_table_below_title(candidate) or candidate
            key = (
                replacement.sheet_name,
                replacement.header_rows,
                replacement.min_col,
                replacement.max_col,
            )
            if key not in seen_ranges:
                seen_ranges.add(key)
                separated_candidates.append(replacement)
    if separated_candidates:
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message=(
                "A separate plausible table section follows a blank row; "
                "select the intended table explicitly."
            ),
            candidates=[top, *separated_candidates],
            warnings=warnings,
        )
    tied = [
        candidate
        for candidate in filtered[1:]
        if abs(top.score - candidate.score) < 0.5
        and not _is_data_row_inside_top(candidate)
        and not _is_narrow_metadata_above_top(candidate)
        and not _is_trailing_footer_note(candidate)
        and _better_table_below_title(candidate) is None
    ]
    if tied:
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message="Multiple table/header candidates have similar structural support.",
            candidates=[top, *tied],
            warnings=warnings,
        )
    if (
        top.sheet_state in {"hidden", "veryHidden"}
        and requested_sheet is None
        and requested_table is None
    ):
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message=(
                f"The only supported table candidate is on a {top.sheet_state} "
                "worksheet; select it explicitly to continue."
            ),
            candidates=[top],
            warnings=warnings,
        )
    if top.header_error:
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message=top.header_error,
            candidates=[top],
            warnings=warnings,
        )
    if any(header is None for header in top.headers):
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message=(
                "A populated table column has no header. Supply a header-row "
                "selection or correct the source file."
            ),
            candidates=[top],
            warnings=warnings,
        )
    if (
        not top.explicit_table
        and any(
            right - left > 1
            for left, right in zip(top.source_columns, top.source_columns[1:])
        )
    ):
        return _ambiguous_result(
            file_format=file_format,
            filename=filename,
            message=(
                "An entirely empty column separates populated column groups; "
                "the workbook may contain multiple side-by-side tables."
            ),
            candidates=[top],
            warnings=warnings,
        )
    return top


def _headers_with_unique_names(
    candidate: _TableCandidate,
    warnings: list[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    headers = []
    excluded = list(candidate.excluded_columns)
    seen: dict[str, int] = {}
    for offset, original in enumerate(candidate.headers):
        if original is None:
            excluded.append({
                "position": offset,
                "source_column": candidate.min_col + offset,
                "reason": "empty_header_and_empty_column",
            })
            continue
        normalized = re.sub(r"\s+", " ", original).strip()
        key = normalized.casefold()
        seen[key] = seen.get(key, 0) + 1
        name = normalized if seen[key] == 1 else f"{normalized} [{seen[key]}]"
        if seen[key] > 1:
            warnings.append(
                f"Duplicate header {normalized!r} was disambiguated as {name!r}."
            )
        headers.append(name)
    return headers, excluded


def _looks_like_summary(
    row: _SourceRow,
    candidate: _TableCandidate,
    *,
    is_last_content_row: bool,
) -> bool:
    if not is_last_content_row:
        return False
    values = _candidate_row_values(row, candidate)
    populated = [(index, value) for index, value in enumerate(values) if not _is_empty(value)]
    if not populated:
        return False
    label = _as_header_part(populated[0][1])
    if not label or label.casefold().rstrip(":") not in {
        "total",
        "total count",
        "total records",
        "subtotal",
        "grand total",
        "record count",
        "summary",
        "count",
    }:
        return False
    sparse = len(populated) <= max(2, math.ceil(len(candidate.headers) * 0.6))
    aggregate = any(
        isinstance(value, (int, float))
        or (isinstance(value, str) and re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", value.strip()))
        for _, value in populated[1:]
    )
    return sparse and aggregate and (row.blank_before or len(populated) < len(candidate.headers))


def _is_explicit_footer_note(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    normalized = value.strip().casefold()
    return normalized.startswith((
        "note:",
        "notes:",
        "generated by ",
        "report generated ",
        "source:",
        "disclaimer:",
        "confidentiality:",
        "end of report",
    ))


def _matches_repeated_header(
    row_key: tuple[str | None, ...],
    signatures: Sequence[tuple[str | None, ...]],
) -> bool:
    for signature in signatures:
        if row_key == signature:
            return True
        if len(row_key) != len(signature):
            continue
        populated = [
            (actual, expected)
            for actual, expected in zip(row_key, signature)
            if actual is not None
        ]
        if (
            len(populated) >= 2
            and len(populated) >= len(signature) - 1
            and all(actual == expected for actual, expected in populated)
        ):
            return True
    return False


def _extract_candidate_records(
    rows: Sequence[_SourceRow],
    candidate: _TableCandidate,
    headers: list[str],
    *,
    file_format: str,
    filename: str | None,
    warnings: list[str],
    ignored_rows: list[ExtractionIgnoredRow],
    ignored_row_count: int,
    record_row_numbers: list[int],
    original_headers: list[list[Any]],
    excluded_columns: list[dict[str, Any]],
    formula_cells: set[tuple[str, int, int]] | None = None,
    error_cells: set[tuple[str, int, int]] | None = None,
    number_formats: dict[tuple[str, int, int], str] | None = None,
) -> dict[str, Any]:
    data_start = max(candidate.header_rows)
    post_rows = [
        row
        for row in rows
        if row.row_number > data_start
        and (not candidate.explicit_table or row.row_number <= candidate.max_row)
    ]
    repeated_keys = {candidate.signature, candidate.raw_signature}
    records = []
    selected_sheet = candidate.sheet_name
    formula_cells = formula_cells or set()
    error_cells = error_cells or set()
    number_formats = number_formats or {}

    for position, row in enumerate(post_rows):
        if _row_is_empty(row):
            ignored_row_count += 1
            if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                ignored_rows.append(ExtractionIgnoredRow(
                    row_number=row.row_number,
                    reason="blank_row",
                ))
            continue

        row_key = _candidate_row_key(row, candidate)
        if _matches_repeated_header(row_key, tuple(repeated_keys)):
            ignored_row_count += 1
            if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                ignored_rows.append(ExtractionIgnoredRow(
                    row_number=row.row_number,
                    reason="repeated_header",
                ))
            continue

        populated_values = [
            value
            for value in _candidate_row_values(row, candidate)
            if not _is_empty(value)
        ]
        if records and len(populated_values) == 1:
            if _is_explicit_footer_note(populated_values[0]):
                ignored_row_count += 1
                if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                    ignored_rows.append(ExtractionIgnoredRow(
                        row_number=row.row_number,
                        reason="explicit_footer_note",
                    ))
                continue
            if row.blank_before:
                return _ambiguous_result(
                    file_format=file_format,
                    filename=filename,
                    message=(
                        f"Row {row.row_number} contains a sparse value after a blank "
                        "row; it may be a footer note or a partial business record."
                    ),
                    candidates=[candidate],
                    warnings=warnings,
                )

        populated_outside = [
            (column, value)
            for column, value in row.cells.items()
            if (column < candidate.min_col or column > candidate.max_col)
            and not _is_empty(value)
        ]
        if populated_outside:
            if candidate.explicit_table:
                warnings.append(
                    f"Content outside the explicitly selected named table at source row {row.row_number} was not included."
                )
            else:
                is_trailing = not any(
                    not _row_is_empty(future)
                    for future in post_rows[position + 1:]
                )
                if is_trailing and row.blank_before:
                    ignored_row_count += 1
                    if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                        ignored_rows.append(ExtractionIgnoredRow(
                            row_number=row.row_number,
                            reason="footer_outside_table_bounds",
                        ))
                    warnings.append(
                        f"Trailing content outside the table at source row {row.row_number} was excluded as a footer."
                    )
                    continue
                return _ambiguous_result(
                    file_format=file_format,
                    filename=filename,
                    message=(
                        f"Unexpected populated cells outside the selected table at "
                        f"source row {row.row_number}."
                    ),
                    candidates=[candidate],
                    warnings=warnings,
                )

        row_values = _candidate_row_values(row, candidate)
        if any(column not in row.cells for column in candidate.source_columns):
            warnings.append(
                f"Short row at source row {row.row_number} was padded with empty values."
            )
        is_last = not any(
            not _row_is_empty(future)
            and not (
                len([v for v in _candidate_row_values(future, candidate) if not _is_empty(v)]) == 1
                and _is_explicit_footer_note(
                    next(v for v in _candidate_row_values(future, candidate) if not _is_empty(v))
                )
            )
            for future in post_rows[position + 1:]
        )
        if _looks_like_summary(row, candidate, is_last_content_row=is_last):
            ignored_row_count += 1
            if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                ignored_rows.append(ExtractionIgnoredRow(
                    row_number=row.row_number,
                    reason="terminal_sparse_aggregate_summary",
                ))
            warnings.append(
                f"A structurally sparse terminal aggregate row at source row {row.row_number} was excluded."
            )
            continue

        missing_count = max(0, len(headers) - len(row_values))
        if missing_count:
            row_values.extend([None] * missing_count)
            warnings.append(
                f"Short row at source row {row.row_number} was padded with empty values."
            )
        if len(row_values) > len(headers):
            extra = row_values[len(headers):]
            if any(not _is_empty(value) for value in extra):
                return _ambiguous_result(
                    file_format=file_format,
                    filename=filename,
                    message=f"Unexpected extra cells at source row {row.row_number}.",
                    candidates=[candidate],
                    warnings=warnings,
                )
            row_values = row_values[:len(headers)]
            warnings.append(
                f"Trailing empty cells at source row {row.row_number} were ignored."
            )

        record = {}
        for name, column, value in zip(headers, candidate.source_columns, row_values):
            number_format = number_formats.get(
                (selected_sheet or "", row.row_number, column),
                "",
            )
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and isinstance(number_format, str)
                and re.fullmatch(r"0{2,}", number_format)
                and float(value).is_integer()
            ):
                value = str(int(value)).zfill(len(number_format))
            else:
                value = _json_safe_cell(value)
            record[name] = value
        records.append(record)
        record_row_numbers.append(row.row_number)
        if any(
            (selected_sheet or "", row.row_number, column)
            in formula_cells
            for column in candidate.source_columns
        ):
            warnings.append(
                f"Formula cells occur in source row {row.row_number}; cached values are used when available."
            )
        if any(
            (selected_sheet or "", row.row_number, column)
            in error_cells
            for column in range(candidate.min_col, candidate.max_col + 1)
        ):
            warnings.append(
                f"Excel formula/error values occur in source row {row.row_number} and are preserved."
            )

    for row in rows:
        if row.row_number < min(candidate.header_rows) and not _row_is_empty(row):
            ignored_row_count += 1
            if len(ignored_rows) < MAX_DIAGNOSTIC_ROWS:
                ignored_rows.append(ExtractionIgnoredRow(
                    row_number=row.row_number,
                    reason="metadata_before_header",
                ))

    if ignored_row_count > len(ignored_rows):
        omitted = ignored_row_count - len(ignored_rows)
    else:
        omitted = 0
    diagnostics = ExtractionDiagnostics(
        original_filename=filename,
        file_format=file_format,
        status="warnings" if warnings or ignored_row_count or excluded_columns else "clean",
        selected_sheet=candidate.sheet_name,
        selected_table=candidate.table_name,
        table_bounds=candidate.cell_range,
        detected_header_rows=list(candidate.header_rows),
        original_headers=original_headers,
        record_row_numbers=record_row_numbers,
        ignored_rows=ignored_rows,
        ignored_row_count=ignored_row_count,
        omitted_ignored_row_details=omitted,
        excluded_columns=excluded_columns,
        warnings=list(dict.fromkeys(warnings)),
    )
    return _record_result(headers, records, diagnostics)


def _extract_csv(
    file_content: bytes,
    *,
    filename: str | None = None,
    delimiter: str | None = None,
    header_rows: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    text, encoding, warnings = _decode_csv(file_content)
    if not text.strip():
        raise FileExtractionError("The CSV file is empty.")
    detected_delimiter, delimiter_candidates, delimiter_warnings = _detect_delimiter(
        text,
        delimiter,
    )
    warnings.extend(delimiter_warnings)
    if delimiter_candidates:
        return _ambiguous_result(
            file_format="CSV",
            filename=filename,
            message="CSV delimiter is ambiguous; specify delimiter to continue.",
            candidates=delimiter_candidates,
            warnings=warnings,
        )
    try:
        rows = _source_rows_from_csv(text, detected_delimiter)
    except csv.Error as exc:
        raise FileExtractionError(f"Unable to parse CSV file: {exc}") from exc
    if not rows or all(_row_is_empty(row) for row in rows):
        raise FileExtractionError("The CSV file does not contain a table.")
    candidates = _find_candidates(
        rows,
        sheet_name=None,
        sheet_state=None,
        header_rows=header_rows,
    )
    selected = _choose_candidate(
        candidates,
        file_format="CSV",
        filename=filename,
        requested_sheet=None,
        requested_table=None,
        warnings=warnings,
    )
    if isinstance(selected, dict):
        return selected

    header_names, excluded = _headers_with_unique_names(selected, warnings)
    if not header_names:
        return _ambiguous_result(
            file_format="CSV",
            filename=filename,
            message="The candidate header does not contain usable column names.",
            candidates=[selected],
            warnings=warnings,
        )
    original_headers = selected.original_headers
    if encoding not in {"utf-8", "utf-8-sig"}:
        warnings.append(f"CSV source encoding: {encoding}.")
    return _extract_candidate_records(
        rows,
        selected,
        header_names,
        file_format="CSV",
        filename=filename,
        warnings=warnings,
        ignored_rows=[],
        ignored_row_count=0,
        record_row_numbers=[],
        original_headers=original_headers,
        excluded_columns=excluded,
    )


def _xlsx_preflight(file_content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(file_content)) as archive:
            names = archive.namelist()
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise FileExtractionError(
                    "Unable to read XLSX file: content is not a valid workbook."
                )
            if len(names) > 10_000:
                raise FileExtractionError("XLSX contains too many internal files.")
            expanded_size = sum(item.file_size for item in archive.infolist())
            if expanded_size > MAX_XLSX_EXPANDED_BYTES:
                raise FileExtractionError(
                    "XLSX expanded content exceeds the configured extraction limit."
                )
    except FileExtractionError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise FileExtractionError(
            "Unable to read XLSX file: content is not a valid workbook."
        ) from exc


def _worksheet_source_rows(
    worksheet,
    formula_worksheet,
) -> tuple[list[_SourceRow], dict[tuple[int, int], Any], set[int]]:
    grid: dict[int, dict[int, Any]] = {}
    nonempty_cell_count = 0
    for cell in worksheet._cells.values():
        if cell.value is not None:
            grid.setdefault(cell.row, {})[cell.column] = cell.value
            nonempty_cell_count += 1
            if nonempty_cell_count > MAX_SOURCE_CELLS:
                raise FileExtractionError(
                    f"XLSX exceeds the {MAX_SOURCE_CELLS:,}-cell extraction limit."
                )
    for cell in formula_worksheet._cells.values():
        if cell.data_type == "f":
            grid.setdefault(cell.row, {}).setdefault(cell.column, None)
    if grid and max(grid) > MAX_SOURCE_ROWS:
        raise FileExtractionError(
            f"XLSX exceeds the {MAX_SOURCE_ROWS:,}-row extraction limit."
        )

    merged_headers: dict[tuple[int, int], Any] = {}
    merged_header_rows = set()
    for merged_range in worksheet.merged_cells.ranges:
        min_col, min_row, max_col, max_row = range_boundaries(str(merged_range))
        top_left = grid.get(min_row, {}).get(min_col)
        for row_number in range(min_row, max_row + 1):
            merged_header_rows.add(row_number)
            for column in range(min_col, max_col + 1):
                if top_left is not None:
                    merged_headers[(row_number, column)] = top_left

    rows = []
    last_nonempty_row = max(grid, default=0)
    previous_row_empty = False
    for row_number in range(1, last_nonempty_row + 1):
        cells = grid.get(row_number, {})
        rows.append(_SourceRow(
            row_number=row_number,
            cells=cells,
            blank_before=previous_row_empty,
            hidden=bool(worksheet.row_dimensions[row_number].hidden),
        ))
        previous_row_empty = not cells or all(_is_empty(value) for value in cells.values())
    return rows, merged_headers, merged_header_rows


def _table_candidates_for_worksheet(
    worksheet,
    rows: list[_SourceRow],
    *,
    header_rows: tuple[int, ...] | None,
    merged_headers: dict[tuple[int, int], Any],
    merged_header_rows: set[int],
) -> list[_TableCandidate]:
    candidates = []
    if header_rows is not None:
        return _find_candidates(
            rows,
            sheet_name=worksheet.title,
            sheet_state=worksheet.sheet_state,
            header_rows=header_rows,
            merged_headers=merged_headers,
            merged_header_rows=merged_header_rows,
        )
    table_ranges = set()
    for table in worksheet.tables.values():
        table_name = table.displayName
        bounds = range_boundaries(table.ref)
        table_ranges.add(bounds)
        candidate = _make_candidate(
            rows,
            (bounds[1],),
            sheet_name=worksheet.title,
            sheet_state=worksheet.sheet_state,
            table_name=table_name,
            table_bounds=bounds,
            merged_headers=merged_headers,
            explicit_table=True,
        )
        if candidate:
            candidates.append(candidate)

    auto_candidates = _find_candidates(
        rows,
        sheet_name=worksheet.title,
        sheet_state=worksheet.sheet_state,
        merged_headers=merged_headers,
        merged_header_rows=merged_header_rows,
    )
    for candidate in auto_candidates:
        if any(
            candidate.min_row <= max_row
            and candidate.max_row >= min_row
            and candidate.min_col <= max_col
            and candidate.max_col >= min_col
            for min_col, min_row, max_col, max_row in table_ranges
        ):
            continue
        candidates.append(candidate)
    return candidates


def _extract_xlsx(
    file_content: bytes,
    *,
    filename: str | None = None,
    sheet_name: str | None = None,
    table_name: str | None = None,
    header_rows: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    _xlsx_preflight(file_content)
    workbook = None
    formula_workbook = None
    try:
        workbook = load_workbook(
            io.BytesIO(file_content),
            read_only=False,
            data_only=True,
            keep_links=False,
        )
        formula_workbook = load_workbook(
            io.BytesIO(file_content),
            read_only=False,
            data_only=False,
            keep_links=False,
        )
        if not workbook.worksheets:
            raise FileExtractionError("The XLSX file does not contain a worksheet.")
        if sheet_name is not None and sheet_name not in workbook.sheetnames:
            raise FileExtractionError(f"Worksheet {sheet_name!r} was not found.")

        worksheet_rows = {}
        all_candidates = []
        warnings = []
        formula_cells: set[tuple[str, int, int]] = set()
        error_cells: set[tuple[str, int, int]] = set()
        worksheet_states = {}
        total_cells = 0
        number_formats: dict[tuple[str, int, int], str] = {}
        for worksheet in workbook.worksheets:
            worksheet_states[worksheet.title] = worksheet.sheet_state
            if sheet_name is not None and worksheet.title != sheet_name:
                continue
            formula_sheet = formula_workbook[worksheet.title]
            rows, merged_headers, merged_header_rows = _worksheet_source_rows(
                worksheet,
                formula_sheet,
            )
            worksheet_rows[worksheet.title] = rows
            if not any(not _row_is_empty(row) for row in rows):
                warnings.append(f"Worksheet {worksheet.title!r} is empty.")
            total_cells += sum(len(row.cells) for row in rows)
            if total_cells > MAX_SOURCE_CELLS:
                raise FileExtractionError(
                    f"XLSX exceeds the {MAX_SOURCE_CELLS:,}-cell extraction limit."
                )
            all_candidates.extend(_table_candidates_for_worksheet(
                worksheet,
                rows,
                header_rows=header_rows,
                merged_headers=merged_headers,
                merged_header_rows=merged_header_rows,
            ))
            for cell in formula_sheet._cells.values():
                if cell.data_type == "f":
                    formula_cells.add((worksheet.title, cell.row, cell.column))
                    if worksheet.cell(cell.row, cell.column).value is None:
                        warnings.append(
                            f"Formula at {worksheet.title}!{cell.coordinate} has no cached result."
                        )
            for cell in worksheet._cells.values():
                if cell.data_type == "e":
                    error_cells.add((worksheet.title, cell.row, cell.column))
                if cell.value is not None:
                    number_formats[(worksheet.title, cell.row, cell.column)] = (
                        cell.number_format
                    )

        if not all_candidates:
            return _ambiguous_result(
                file_format="XLSX",
                filename=filename,
                message="No unambiguous table/header candidate was found in the workbook.",
                warnings=warnings,
            )
        selected = _choose_candidate(
            all_candidates,
            file_format="XLSX",
            filename=filename,
            requested_sheet=sheet_name,
            requested_table=table_name,
            warnings=warnings,
        )
        if isinstance(selected, dict):
            selected["diagnostics"]["worksheet_states"] = worksheet_states
            return selected

        rows = worksheet_rows[selected.sheet_name]
        header_names, excluded = _headers_with_unique_names(selected, warnings)
        if not header_names:
            return _ambiguous_result(
                file_format="XLSX",
                filename=filename,
                message="The candidate header does not contain usable column names.",
                candidates=[selected],
                warnings=warnings,
            )
        for row in rows:
            if row.hidden and row.row_number > max(selected.header_rows):
                warnings.append(
                    f"Hidden worksheet row {row.row_number} was retained as source data."
                )
        worksheet = workbook[selected.sheet_name]
        for dimension in worksheet.column_dimensions.values():
            if dimension.hidden:
                warnings.append(
                    f"Hidden worksheet column {dimension.min}:{dimension.max} was retained."
                )
        result = _extract_candidate_records(
            rows,
            selected,
            header_names,
            file_format="XLSX",
            filename=filename,
            warnings=warnings,
            ignored_rows=[],
            ignored_row_count=0,
            record_row_numbers=[],
            original_headers=selected.original_headers,
            excluded_columns=excluded,
            formula_cells=formula_cells,
            error_cells=error_cells,
            number_formats=number_formats,
        )
        result["diagnostics"]["worksheet_states"] = worksheet_states
        return result
    except FileExtractionError:
        raise
    except Exception as exc:
        raise FileExtractionError(f"Unable to read XLSX file: {exc}") from exc
    finally:
        if workbook is not None:
            workbook.close()
        if formula_workbook is not None:
            formula_workbook.close()


def require_unambiguous_extraction(extracted: dict[str, Any]) -> None:
    """Block downstream schema or persistence work on unresolved candidates."""
    if extracted.get("extraction_status") == "ambiguous":
        diagnostics = extracted.get("diagnostics", {})
        raise AmbiguousFileExtractionError(
            "File extraction is ambiguous and requires an explicit table/header selection.",
            diagnostics,
        )


async def extract_file_data(
    file_content: bytes,
    file_format: str,
    *,
    filename: str | None = None,
    delimiter: str | None = None,
    sheet_name: str | None = None,
    table_name: str | None = None,
    header_rows: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Extract a selected table; existing callers retain the original result keys."""
    if not file_content:
        raise FileExtractionError("Uploaded file is empty.")
    if len(file_content) > MAX_SOURCE_BYTES:
        raise FileExtractionError(
            f"File exceeds the {MAX_SOURCE_BYTES // (1024 * 1024)} MB extraction limit."
        )

    extension = Path(file_format).suffix.lower()
    if not extension:
        extension = f".{file_format.lower().lstrip('.')}"
    normalized_header_rows = tuple(header_rows) if header_rows is not None else None
    if normalized_header_rows is not None and (
        not normalized_header_rows
        or any(row < 1 for row in normalized_header_rows)
        or len(set(normalized_header_rows)) != len(normalized_header_rows)
        or tuple(sorted(normalized_header_rows)) != normalized_header_rows
    ):
        raise FileExtractionError(
            "header_rows must contain unique, increasing, 1-based source row numbers."
        )

    if extension == ".csv":
        if (
            filename is None
            and delimiter is None
            and normalized_header_rows is None
        ):
            return await asyncio.to_thread(_extract_csv, file_content)
        return await asyncio.to_thread(
            _extract_csv,
            file_content,
            filename=filename,
            delimiter=delimiter,
            header_rows=normalized_header_rows,
        )
    if extension == ".xlsx":
        if delimiter is not None:
            raise FileExtractionError("delimiter is only valid for CSV files.")
        if (
            filename is None
            and sheet_name is None
            and table_name is None
            and normalized_header_rows is None
        ):
            return await asyncio.to_thread(_extract_xlsx, file_content)
        return await asyncio.to_thread(
            _extract_xlsx,
            file_content,
            filename=filename,
            sheet_name=sheet_name,
            table_name=table_name,
            header_rows=normalized_header_rows,
        )
    raise FileExtractionError(
        f"Unsupported file format: {extension}. Only CSV and XLSX are supported."
    )
