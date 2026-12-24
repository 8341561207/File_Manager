
"""Deterministic structural comparison of two file schemas."""

import asyncio
from difflib import SequenceMatcher
from uuid import uuid4

from backend.contracts.validation_contracts import ValidationIssue
from backend.validation.schemas import FileSchema


def _normalize_name(name: str) -> str:
    """Normalize column names for case-insensitive comparison."""
    return name.strip().casefold()


def _name_similarity(first: str, second: str) -> float:
    """Calculate similarity between two normalized column names."""
    return SequenceMatcher(
        None,
        _normalize_name(first),
        _normalize_name(second),
    ).ratio()


def _create_issue(
    issue_type: str,
    explanation: str,
    expected_column: str | None = None,
    actual_column: str | None = None,
    expected_data_type: str | None = None,
    actual_data_type: str | None = None,
    column_position: int | None = None,
    requires_review: bool = True,
) -> ValidationIssue:
    """Create an issue using the shared validation contract."""
    return ValidationIssue(
        issue_id=str(uuid4()),
        issue_type=issue_type,
        expected_column=expected_column,
        actual_column=actual_column,
        expected_data_type=expected_data_type,
        actual_data_type=actual_data_type,
        column_position=column_position,
        explanation=explanation,
        requires_review=requires_review,
    )


def _compare_schemas(
    standard_schema: FileSchema,
    uploaded_schema: FileSchema,
    name_similarity_threshold: float = 0.80,
) -> list[ValidationIssue]:
    """Compare an uploaded schema against the standard schema."""

    if not 0 <= name_similarity_threshold <= 1:
        raise ValueError(
            "name_similarity_threshold must be between 0 and 1."
        )

    if (
        standard_schema.client_prefix.casefold()
        != uploaded_schema.client_prefix.casefold()
    ):
        raise ValueError(
            "Cannot compare schemas belonging to different clients."
        )

    issues: list[ValidationIssue] = []

    standard_columns = standard_schema.columns
    uploaded_columns = uploaded_schema.columns

    standard_by_name = {
        _normalize_name(column.name): column
        for column in standard_columns
    }

    uploaded_by_name = {
        _normalize_name(column.name): column
        for column in uploaded_columns
    }

    matched_names = set(standard_by_name) & set(uploaded_by_name)

    missing_columns = [
        column
        for column in standard_columns
        if _normalize_name(column.name) not in uploaded_by_name
    ]

    added_columns = [
        column
        for column in uploaded_columns
        if _normalize_name(column.name) not in standard_by_name
    ]

    # Find likely spelling mismatches.
    candidate_pairs = []

    for standard_column in missing_columns:
        candidates = [
            (
                _name_similarity(
                    standard_column.name,
                    uploaded_column.name,
                ),
                uploaded_column,
            )
            for uploaded_column in added_columns
        ]

        candidates = [
            candidate
            for candidate in candidates
            if candidate[0] >= name_similarity_threshold
        ]

        candidates.sort(key=lambda item: item[0], reverse=True)

        if candidates:
            best_score = candidates[0][0]

            tied_candidates = [
                item
                for item in candidates
                if item[0] == best_score
            ]

            if len(tied_candidates) == 1:
                candidate_pairs.append(
                    (
                        standard_column,
                        tied_candidates[0][1],
                        best_score,
                    )
                )

    # Keep only mutual unique best matches.
    selected_pairs = []

    for standard_column, uploaded_column, score in candidate_pairs:
        reverse_candidates = [
            (
                _name_similarity(
                    candidate.name,
                    uploaded_column.name,
                ),
                candidate,
            )
            for candidate in missing_columns
        ]

        reverse_candidates.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        if reverse_candidates:
            best_score = reverse_candidates[0][0]

            tied_candidates = [
                item
                for item in reverse_candidates
                if item[0] == best_score
            ]

            if (
                len(tied_candidates) == 1
                and tied_candidates[0][1] == standard_column
                and best_score == score
            ):
                selected_pairs.append(
                    (standard_column, uploaded_column)
                )

    paired_standard_names = {
        _normalize_name(standard.name)
        for standard, _ in selected_pairs
    }

    paired_uploaded_names = {
        _normalize_name(uploaded.name)
        for _, uploaded in selected_pairs
    }

    # Report column-name mismatches.
    for standard_column, uploaded_column in selected_pairs:
        issues.append(
            _create_issue(
                issue_type="COLUMN_NAME_MISMATCH",
                expected_column=standard_column.name,
                actual_column=uploaded_column.name,
                expected_data_type=standard_column.data_type,
                actual_data_type=uploaded_column.data_type,
                column_position=uploaded_column.position,
                explanation=(
                    f"Expected column '{standard_column.name}' but found "
                    f"'{uploaded_column.name}'. The names appear similar; "
                    "semantic equivalence has not yet been confirmed."
                ),
            )
        )

    # Report remaining missing columns.
    for column in missing_columns:
        if _normalize_name(column.name) not in paired_standard_names:
            issues.append(
                _create_issue(
                    issue_type="MISSING_COLUMN",
                    expected_column=column.name,
                    expected_data_type=column.data_type,
                    column_position=column.position,
                    explanation=(
                        f"Expected column '{column.name}' was not found "
                        "in the uploaded file."
                    ),
                )
            )

    # Report remaining added columns.
    for column in added_columns:
        if _normalize_name(column.name) not in paired_uploaded_names:
            issues.append(
                _create_issue(
                    issue_type="ADDED_COLUMN",
                    actual_column=column.name,
                    actual_data_type=column.data_type,
                    column_position=column.position,
                    explanation=(
                        f"Unexpected column '{column.name}' was found "
                        "in the uploaded file."
                    ),
                )
            )

    # Check data types for exact name matches.
    for normalized_name in matched_names:
        standard_column = standard_by_name[normalized_name]
        uploaded_column = uploaded_by_name[normalized_name]

        if (
            standard_column.data_type != uploaded_column.data_type
            and standard_column.data_type != "unknown"
            and uploaded_column.data_type != "unknown"
        ):
            issues.append(
                _create_issue(
                    issue_type="DATA_TYPE_MISMATCH",
                    expected_column=standard_column.name,
                    actual_column=uploaded_column.name,
                    expected_data_type=standard_column.data_type,
                    actual_data_type=uploaded_column.data_type,
                    column_position=uploaded_column.position,
                    explanation=(
                        f"Column '{standard_column.name}' has expected "
                        f"type '{standard_column.data_type}' but the "
                        f"uploaded file has type "
                        f"'{uploaded_column.data_type}'."
                    ),
                )
            )

    # Compare relative order of exact matching columns.
    standard_order = [
        _normalize_name(column.name)
        for column in standard_columns
        if _normalize_name(column.name) in matched_names
    ]

    uploaded_order = [
        _normalize_name(column.name)
        for column in uploaded_columns
        if _normalize_name(column.name) in matched_names
    ]

    if standard_order != uploaded_order:
        issues.append(
            _create_issue(
                issue_type="COLUMN_ORDER_CHANGED",
                explanation=(
                    "The relative order of matching columns differs "
                    "from the standard file. Review the order policy."
                ),
                requires_review=False,
            )
        )

    return issues


async def compare_schemas(
    standard_schema: FileSchema,
    uploaded_schema: FileSchema,
    name_similarity_threshold: float = 0.80,
) -> list[ValidationIssue]:
    """Asynchronously compare two file schemas."""

    return await asyncio.to_thread(
        _compare_schemas,
        standard_schema,
        uploaded_schema,
        name_similarity_threshold,
    )
