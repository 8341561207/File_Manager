from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.database.models.validation_issues import (
    ValidationIssue as ValidationIssueModel,
)
from backend.file_management import ingestion_workflow
from backend.validation.extractor import AmbiguousFileExtractionError
from backend.validation.schemas import (
    ColumnDefinition,
    FileSchema,
    IngestionSchemaAnalysis,
    SchemaColumnMatch,
)


@pytest.mark.asyncio
async def test_ambiguous_upload_stops_before_schema_building(monkeypatch):
    uploaded = SimpleNamespace(
        content=BytesIO(b"source"),
        file_format="CSV",
        filename="upload.csv",
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "get_file",
        AsyncMock(return_value=uploaded),
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "extract_file_data",
        AsyncMock(return_value={
            "extraction_status": "ambiguous",
            "diagnostics": {"candidates": [{"cell_range": "A1:B3"}]},
            "columns": [],
            "records": [],
        }),
    )
    build_schema = AsyncMock()
    monkeypatch.setattr(ingestion_workflow, "build_file_schema", build_schema)

    with pytest.raises(AmbiguousFileExtractionError):
        await ingestion_workflow._extract(
            SimpleNamespace(),
            file_id=uuid4(),
            client_id=uuid4(),
            client_prefix="ACME",
        )

    assert uploaded.content.closed
    build_schema.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("matcher_fails", [False, True])
async def test_schema_change_queues_review_with_semantic_findings(
    monkeypatch, matcher_fails
):
    client_id, file_id = uuid4(), uuid4()
    client = SimpleNamespace(client_prefix="ACME")
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        file_status="UPLOADED",
    )
    logical = SimpleNamespace(logical_file_id=uuid4(), current_file_id=None)
    version = SimpleNamespace(status="PENDING")
    current_schema = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Customer Name", data_type="string", position=0)],
    )
    submitted_schema = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Client Name", data_type="string", position=0)],
    )
    accepted = SimpleNamespace(
        schema_json=current_schema.model_dump(mode="json"),
        version=1,
    )
    analysis = IngestionSchemaAnalysis(
        semantic_matches=[
            SchemaColumnMatch(
                previous_column="Customer Name",
                uploaded_column="Client Name",
            )
        ],
        summary=(
            "**Customer Name** is semantically equivalent to **Client Name**."
        ),
    )

    monkeypatch.setattr(
        "backend.file_management.client_service.get_client",
        AsyncMock(return_value=client),
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "_extract",
        AsyncMock(return_value=(submitted_schema, [{"Client Name": "A"}])),
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "compare_schemas",
        AsyncMock(return_value=[SimpleNamespace(issue_type="COLUMN_NAME_MISMATCH")]),
    )
    schema_analyzer = AsyncMock(
        side_effect=RuntimeError("Groq unavailable")
        if matcher_fails
        else None
    )
    if not matcher_fails:
        schema_analyzer.return_value = analysis
    monkeypatch.setattr(
        ingestion_workflow,
        "analyze_ingestion_schema",
        schema_analyzer,
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "record_audit_event",
        AsyncMock(),
    )

    db = SimpleNamespace(
        execute=AsyncMock(),
        scalar=AsyncMock(side_effect=[file, logical, version, accepted]),
        add=Mock(),
        add_all=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    )

    outcome = await ingestion_workflow.process_partner_upload(
        db,
        client_id=client_id,
        file_id=file_id,
        uploaded_by=uuid4(),
    )

    assert outcome.file_status == "PENDING_REVIEW"
    assert file.file_status == "PENDING_REVIEW"
    schema_analyzer.assert_awaited_once_with(current_schema, submitted_schema)
    db.commit.assert_awaited_once()
    issue_rows = db.add_all.call_args.args[0]
    assert all(isinstance(row, ValidationIssueModel) for row in issue_rows)
    issue_types = [row.issue_type for row in issue_rows]
    if matcher_fails:
        assert "SEMANTIC_MATCHER_ERROR" in issue_types
        summary_row = next(
            row for row in issue_rows if row.issue_type == "SCHEMA_CHANGE_SUMMARY"
        )
        assert "unavailable" in summary_row.explanation
    else:
        assert "SEMANTIC_COLUMN_MATCH" in issue_types
        summary_row = next(
            row for row in issue_rows if row.issue_type == "SCHEMA_CHANGE_SUMMARY"
        )
        assert "semantically equivalent" in summary_row.explanation
    validation_run = next(
        row for row in db.add.call_args_list[0].args
        if hasattr(row, "summary")
    )
    assert "1 column difference(s)" in validation_run.summary


def test_semantic_type_change_is_not_reported_as_missing_or_additional():
    previous = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Customer", data_type="string", position=0)],
    )
    uploaded = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Client", data_type="integer", position=0)],
    )

    issues = ingestion_workflow._schema_change_issues(
        previous,
        uploaded,
        [SchemaColumnMatch(previous_column="Customer", uploaded_column="Client")],
        matching_available=True,
        column_order_changed=False,
    )

    assert [issue.issue_type for issue in issues] == ["DATA_TYPE_MISMATCH"]
    assert issues[0].expected_column == "Customer"
    assert issues[0].actual_column == "Client"


def test_unavailable_matching_does_not_claim_differently_named_columns_missing():
    previous = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Customer", data_type="string", position=0)],
    )
    uploaded = FileSchema(
        client_prefix="ACME",
        columns=[ColumnDefinition(name="Client", data_type="string", position=0)],
    )

    issues = ingestion_workflow._schema_change_issues(
        previous,
        uploaded,
        [],
        matching_available=False,
        column_order_changed=False,
    )

    assert issues == []
    assert "manual review" in ingestion_workflow._fallback_schema_summary(
        issues,
        matching_available=False,
    )


def test_successful_matching_classifies_remaining_columns_as_missing_and_added():
    previous = FileSchema(
        client_prefix="ACME",
        columns=[
            ColumnDefinition(name="Name", data_type="string", position=0),
            ColumnDefinition(name="Legacy ID", data_type="integer", position=1),
        ],
    )
    uploaded = FileSchema(
        client_prefix="ACME",
        columns=[
            ColumnDefinition(name="Name", data_type="string", position=0),
            ColumnDefinition(name="New ID", data_type="integer", position=1),
        ],
    )

    issues = ingestion_workflow._schema_change_issues(
        previous,
        uploaded,
        [],
        matching_available=True,
        column_order_changed=False,
    )

    assert {
        (issue.issue_type, issue.expected_column or issue.actual_column)
        for issue in issues
    } == {
        ("MISSING_COLUMN", "Legacy ID"),
        ("ADDED_COLUMN", "New ID"),
    }


def test_duplicate_columns_both_match_same_standard_column_semantically():
    previous = FileSchema(
        client_prefix="MK",
        columns=[
            ColumnDefinition(name="Customer_ID", data_type="string", position=0),
            ColumnDefinition(name="Customer_Name", data_type="string", position=1),
            ColumnDefinition(name="Phone", data_type="integer", position=2),
            ColumnDefinition(name="City", data_type="string", position=3),
        ],
    )
    uploaded = FileSchema(
        client_prefix="MK",
        columns=[
            ColumnDefinition(name="Customer_ID", data_type="string", position=0),
            ColumnDefinition(name="Name", data_type="string", position=1),
            ColumnDefinition(name="Name [2]", data_type="string", position=2),
            ColumnDefinition(name="City", data_type="string", position=3),
        ],
    )

    issues = ingestion_workflow._schema_change_issues(
        previous,
        uploaded,
        [SchemaColumnMatch(previous_column="Customer_Name", uploaded_column="Name")],
        matching_available=True,
        column_order_changed=False,
    )

    semantic = [
        (issue.expected_column, issue.actual_column)
        for issue in issues
        if issue.issue_type == "SEMANTIC_COLUMN_MATCH"
    ]
    assert semantic == [
        ("Customer_Name", "Name"),
        ("Customer_Name", "Name [2]"),
    ]
    assert [i for i in issues if i.issue_type == "ADDED_COLUMN"] == []
    assert [i.expected_column for i in issues if i.issue_type == "MISSING_COLUMN"] == ["Phone"]
    summary = ingestion_workflow._fallback_schema_summary(
        issues,
        matching_available=True,
    )
    assert "**Customer_Name** is semantically equivalent to **Name** and **Name [2]**." in summary
    assert ingestion_workflow._summary_matches_findings(summary, issues) is True


@pytest.mark.asyncio
async def test_skips_llm_when_all_uploaded_columns_match_existing_names(monkeypatch):
    client_id, file_id = uuid4(), uuid4()
    client = SimpleNamespace(client_prefix="MK")
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        file_status="UPLOADED",
    )
    logical = SimpleNamespace(logical_file_id=uuid4(), current_file_id=None)
    version = SimpleNamespace(status="PENDING")
    current_schema = FileSchema(
        client_prefix="MK",
        columns=[
            ColumnDefinition(name="Customer_ID", data_type="string", position=0),
            ColumnDefinition(name="Customer_Name", data_type="string", position=1),
            ColumnDefinition(name="Phone", data_type="integer", position=2),
            ColumnDefinition(name="City", data_type="string", position=3),
        ],
    )
    submitted_schema = FileSchema(
        client_prefix="MK",
        columns=[
            ColumnDefinition(name="Customer_ID", data_type="string", position=0),
            ColumnDefinition(name="Customer_Name", data_type="string", position=1),
            ColumnDefinition(name="City", data_type="string", position=2),
        ],
    )
    accepted = SimpleNamespace(
        schema_json=current_schema.model_dump(mode="json"),
        version=1,
    )

    monkeypatch.setattr(
        "backend.file_management.client_service.get_client",
        AsyncMock(return_value=client),
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "_extract",
        AsyncMock(return_value=(submitted_schema, [{"Customer_ID": "001501"}])),
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "compare_schemas",
        AsyncMock(return_value=[SimpleNamespace(issue_type="MISSING_COLUMN")]),
    )
    schema_analyzer = AsyncMock()
    monkeypatch.setattr(
        ingestion_workflow,
        "analyze_ingestion_schema",
        schema_analyzer,
    )
    monkeypatch.setattr(
        ingestion_workflow,
        "record_audit_event",
        AsyncMock(),
    )

    db = SimpleNamespace(
        execute=AsyncMock(),
        scalar=AsyncMock(side_effect=[file, logical, version, accepted]),
        add=Mock(),
        add_all=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    )

    outcome = await ingestion_workflow.process_partner_upload(
        db,
        client_id=client_id,
        file_id=file_id,
        uploaded_by=uuid4(),
    )

    assert outcome.file_status == "PENDING_REVIEW"
    schema_analyzer.assert_not_awaited()
    issue_rows = db.add_all.call_args.args[0]
    issue_types = [row.issue_type for row in issue_rows]
    assert "SEMANTIC_MATCHER_ERROR" not in issue_types
    assert "MISSING_COLUMN" in issue_types
    summary_row = next(row for row in issue_rows if row.issue_type == "SCHEMA_CHANGE_SUMMARY")
    assert "Missing column - **Phone**." in summary_row.explanation
