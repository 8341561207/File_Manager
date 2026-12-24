
"""Tests for deterministic structural schema comparison."""

import pytest

from backend.validation.schemas import ColumnDefinition, FileSchema
from backend.validation.structural_validator import compare_schemas


def make_schema(columns):
    return FileSchema(
        client_prefix="ABC",
        columns=[
            ColumnDefinition(
                name=name,
                data_type=data_type,
                position=position,
            )
            for position, (name, data_type) in enumerate(columns)
        ],
    )


def issue_types(issues):
    return [issue.issue_type for issue in issues]


@pytest.mark.asyncio
async def test_exact_matching_schemas_have_no_issues():
    standard = make_schema([
        ("Employee_ID", "string"),
        ("Employee_Name", "string"),
        ("Salary", "decimal"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "string"),
        ("Employee_Name", "string"),
        ("Salary", "decimal"),
    ])

    assert await compare_schemas(standard, uploaded) == []


@pytest.mark.asyncio
async def test_detects_missing_column():
    standard = make_schema([
        ("Employee_ID", "string"),
        ("Department", "string"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "string"),
    ])

    issues = await compare_schemas(standard, uploaded)

    assert "MISSING_COLUMN" in issue_types(issues)
    assert issues[0].expected_column == "Department"


@pytest.mark.asyncio
async def test_detects_added_column():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "string"),
        ("Bonus", "decimal"),
    ])

    issues = await compare_schemas(standard, uploaded)

    added_issue = next(
        issue for issue in issues
        if issue.issue_type == "ADDED_COLUMN"
    )

    assert added_issue.actual_column == "Bonus"


@pytest.mark.asyncio
async def test_detects_data_type_mismatch():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "integer"),
    ])

    issues = await compare_schemas(standard, uploaded)

    type_issue = next(
        issue for issue in issues
        if issue.issue_type == "DATA_TYPE_MISMATCH"
    )

    assert type_issue.expected_data_type == "string"
    assert type_issue.actual_data_type == "integer"


@pytest.mark.asyncio
async def test_detects_column_order_change():
    standard = make_schema([
        ("Employee_ID", "string"),
        ("Name", "string"),
        ("Salary", "decimal"),
    ])

    uploaded = make_schema([
        ("Name", "string"),
        ("Employee_ID", "string"),
        ("Salary", "decimal"),
    ])

    issues = await compare_schemas(standard, uploaded)

    order_issue = next(
        issue for issue in issues
        if issue.issue_type == "COLUMN_ORDER_CHANGED"
    )

    assert order_issue.requires_review is False


@pytest.mark.asyncio
async def test_detects_likely_spelling_mismatch():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("Employe_ID", "string"),
    ])

    issues = await compare_schemas(standard, uploaded)

    assert "COLUMN_NAME_MISMATCH" in issue_types(issues)


@pytest.mark.asyncio
async def test_case_insensitive_names_match():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("employee_id", "string"),
    ])

    assert await compare_schemas(standard, uploaded) == []


@pytest.mark.asyncio
async def test_unknown_data_type_does_not_create_mismatch():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "unknown"),
    ])

    assert await compare_schemas(standard, uploaded) == []


@pytest.mark.asyncio
async def test_different_clients_cannot_be_compared():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = FileSchema(
        client_prefix="XYZ",
        columns=[
            ColumnDefinition(
                name="Employee_ID",
                data_type="string",
                position=0,
            )
        ],
    )

    with pytest.raises(ValueError, match="different clients"):
        await compare_schemas(standard, uploaded)


@pytest.mark.asyncio
async def test_invalid_similarity_threshold_is_rejected():
    standard = make_schema([
        ("Employee_ID", "string"),
    ])

    uploaded = make_schema([
        ("Employee_ID", "string"),
    ])

    with pytest.raises(ValueError, match="between 0 and 1"):
        await compare_schemas(
            standard,
            uploaded,
            name_similarity_threshold=1.5,
        )
