from unittest.mock import AsyncMock, MagicMock
import threading

import pytest

from backend.validation.schemas import (
    ColumnDefinition,
    ColumnMatchResponse,
    FileSchema,
    IngestionSchemaAnalysis,
    SchemaColumnMatch,
)
from backend.validation.semantic_matcher import (
    _find_candidate_pairs,
    analyze_ingestion_schema,
    suggest_semantic_matches,
)


def make_schema(client_prefix, columns):
    """Create a FileSchema for testing."""

    return FileSchema(
        client_prefix=client_prefix,
        columns=[
            ColumnDefinition(
                name=item[0],
                data_type=item[1],
                position=position,
                description=item[2] if len(item) > 2 else None,
            )
            for position, item in enumerate(columns)
        ],
    )


# --------------------------------------------------
# Candidate filtering tests (Python logic)
# --------------------------------------------------

def test_finds_similar_names_with_same_data_type():
    standard = make_schema(
        "ABC",
        [("Employee_ID", "string")],
    )
    uploaded = make_schema(
        "ABC",
        [("Emp_ID", "string")],
    )

    pairs = _find_candidate_pairs(
        standard,
        uploaded,
        similarity_threshold=0.60,
    )

    assert len(pairs) == 1
    assert pairs[0][0].name == "Employee_ID"
    assert pairs[0][1].name == "Emp_ID"


def test_ignores_exact_column_names():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Employee_ID", "string")])

    pairs = _find_candidate_pairs(standard, uploaded, 0.60)

    assert pairs == []


def test_ignores_different_data_types():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Employee_ID", "integer")])

    pairs = _find_candidate_pairs(standard, uploaded, 0.60)

    assert pairs == []


def test_ignores_unknown_data_types():
    standard = make_schema("ABC", [("Employee_ID", "unknown")])
    uploaded = make_schema("ABC", [("Emp_ID", "unknown")])

    pairs = _find_candidate_pairs(standard, uploaded, 0.60)

    assert pairs == []


def test_rejects_different_client_prefixes():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("XYZ", [("Emp_ID", "string")])

    with pytest.raises(ValueError, match="different clients"):
        _find_candidate_pairs(standard, uploaded, 0.60)


def test_rejects_invalid_similarity_threshold():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Emp_ID", "string")])

    with pytest.raises(ValueError, match="between 0 and 1"):
        _find_candidate_pairs(standard, uploaded, 1.5)


# --------------------------------------------------
# Mock LLM tests
# --------------------------------------------------

@pytest.mark.asyncio
async def test_returns_semantic_suggestion():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Emp_ID", "string")])

    expected_response = ColumnMatchResponse(
        standard_column="Employee_ID",
        uploaded_column="Emp_ID",
        is_equivalent=True,
        confidence="High",
        explanation="Both columns represent the employee identifier.",
    )

    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=expected_response)

    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await suggest_semantic_matches(
        standard,
        uploaded,
        similarity_threshold=0.60,
        llm=mock_llm,
    )

    assert result.status == "completed"
    assert len(result.suggestions) == 1
    assert result.suggestions[0].is_equivalent is True
    structured_llm.ainvoke.assert_awaited_once()


@pytest.mark.asyncio
async def test_returns_completed_when_no_candidate_exists():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Employee_ID", "integer")])

    mock_llm = MagicMock()

    result = await suggest_semantic_matches(
        standard,
        uploaded,
        llm=mock_llm,
    )

    assert result.status == "completed"
    assert result.suggestions == []
    mock_llm.with_structured_output.assert_not_called()


@pytest.mark.asyncio
async def test_handles_llm_initialization_failure():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Emp_ID", "string")])

    mock_llm = MagicMock()
    mock_llm.with_structured_output.side_effect = RuntimeError(
        "LLM initialization failed"
    )

    result = await suggest_semantic_matches(
        standard,
        uploaded,
        similarity_threshold=0.60,
        llm=mock_llm,
    )

    assert result.status == "unavailable"
    assert result.suggestions == []
    assert len(result.errors) == 1


@pytest.mark.asyncio
async def test_handles_llm_call_failure():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Emp_ID", "string")])

    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(
        side_effect=RuntimeError("API request failed")
    )

    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await suggest_semantic_matches(
        standard,
        uploaded,
        similarity_threshold=0.60,
        llm=mock_llm,
    )

    assert result.status == "unavailable"
    assert result.suggestions == []
    assert len(result.errors) == 1


@pytest.mark.asyncio
async def test_rejects_llm_response_with_changed_column_names():
    standard = make_schema("ABC", [("Employee_ID", "string")])
    uploaded = make_schema("ABC", [("Emp_ID", "string")])

    invalid_response = ColumnMatchResponse(
        standard_column="Wrong_Name",
        uploaded_column="Emp_ID",
        is_equivalent=True,
        confidence="High",
        explanation="Test response.",
    )

    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=invalid_response)

    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await suggest_semantic_matches(
        standard,
        uploaded,
        similarity_threshold=0.60,
        llm=mock_llm,
    )

    assert result.status == "unavailable"
    assert result.suggestions == []
    assert "different from the input" in result.errors[0]


@pytest.mark.asyncio
async def test_candidate_filtering_runs_in_worker_thread(monkeypatch):
    loop_thread_id = threading.get_ident()
    candidate_thread_ids = []

    def find_candidates(*_args, **_kwargs):
        candidate_thread_ids.append(threading.get_ident())
        return []

    monkeypatch.setattr(
        "backend.validation.semantic_matcher._find_candidate_pairs",
        find_candidates,
    )
    result = await suggest_semantic_matches(
        make_schema("ABC", [("Employee_ID", "string")]),
        make_schema("ABC", [("Employee_ID", "string")]),
    )

    assert result.status == "completed"
    assert candidate_thread_ids[0] != loop_thread_id


@pytest.mark.asyncio
async def test_ingestion_analysis_receives_only_column_metadata_and_accepts_type_change():
    previous = make_schema("ABC", [("Customer", "string")])
    uploaded = make_schema("ABC", [("Client", "integer")])
    response = IngestionSchemaAnalysis(
        semantic_matches=[
            SchemaColumnMatch(previous_column="Customer", uploaded_column="Client")
        ],
        summary=(
            "Data type changed for **Customer** and **Client** from string to integer."
        ),
    )
    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=response)
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await analyze_ingestion_schema(previous, uploaded, llm=mock_llm)

    assert result.semantic_matches == response.semantic_matches
    prompt = structured_llm.ainvoke.await_args.args[0]
    metadata = prompt.split("Metadata:\n", 1)[1].rstrip()
    assert metadata == (
        '{"previous_columns": [{"name": "Customer", "data_type": "string", '
        '"position": 0}], "uploaded_columns": [{"name": "Client", '
        '"data_type": "integer", "position": 0}]}'
    )
    assert "records" not in metadata.casefold()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "matches",
    [
        [SchemaColumnMatch(previous_column="Missing", uploaded_column="Client")],
        [
            SchemaColumnMatch(previous_column="Customer", uploaded_column="Client"),
            SchemaColumnMatch(previous_column="Customer", uploaded_column="Account"),
        ],
        [SchemaColumnMatch(previous_column="Customer", uploaded_column="Customer")],
    ],
)
async def test_ingestion_analysis_rejects_invalid_or_ambiguous_matches(matches):
    previous = make_schema("ABC", [("Customer", "string")])
    uploaded = make_schema("ABC", [("Client", "string"), ("Account", "string")])
    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=IngestionSchemaAnalysis(
        semantic_matches=matches,
        summary="No column changes were found.",
    ))
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    with pytest.raises(ValueError):
        await analyze_ingestion_schema(previous, uploaded, llm=mock_llm)


@pytest.mark.asyncio
async def test_ingestion_analysis_rejects_reusing_an_exact_name_match():
    previous = make_schema("ABC", [("Customer", "string"), ("Legacy", "string")])
    uploaded = make_schema("ABC", [("Customer", "string"), ("Client", "string")])
    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=IngestionSchemaAnalysis(
        semantic_matches=[
            SchemaColumnMatch(previous_column="Customer", uploaded_column="Client")
        ],
        summary="No column changes were found.",
    ))
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    with pytest.raises(ValueError, match="reuse exact-name"):
        await analyze_ingestion_schema(previous, uploaded, llm=mock_llm)


def test_does_not_pair_unmatched_column_with_exact_match_column():
    standard = make_schema(
        "MK",
        [
            ("Customer_ID", "string"),
            ("Customer_Name", "string"),
            ("Phone", "integer"),
            ("City", "string"),
        ],
    )
    uploaded = make_schema(
        "MK",
        [
            ("Customer_ID", "string"),
            ("Full_Name", "string"),
            ("Phone", "integer"),
            ("City", "string"),
        ],
    )

    assert _find_candidate_pairs(standard, uploaded, similarity_threshold=0.60) == []


@pytest.mark.asyncio
async def test_ingestion_analysis_allows_duplicate_headers_matching_same_previous_column():
    previous = make_schema("MK", [("Customer_Name", "string")])
    uploaded = make_schema("MK", [("Name", "string"), ("Name [2]", "string")])
    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=IngestionSchemaAnalysis(
        semantic_matches=[
            SchemaColumnMatch(previous_column="Customer_Name", uploaded_column="Name"),
            SchemaColumnMatch(previous_column="Customer_Name", uploaded_column="Name [2]"),
        ],
        summary="**Customer_Name** is semantically equivalent to **Name** and **Name [2]**.",
    ))
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await analyze_ingestion_schema(previous, uploaded, llm=mock_llm)

    assert [pair.uploaded_column for pair in result.semantic_matches] == [
        "Name",
        "Name [2]",
    ]


@pytest.mark.asyncio
async def test_ingestion_analysis_allows_previous_duplicate_headers_matching_uploaded_column():
    previous = make_schema("MK", [("Name", "string"), ("Name [2]", "string")])
    uploaded = make_schema("MK", [("Customer_Name", "string")])
    structured_llm = MagicMock()
    structured_llm.ainvoke = AsyncMock(return_value=IngestionSchemaAnalysis(
        semantic_matches=[
            SchemaColumnMatch(previous_column="Name", uploaded_column="Customer_Name"),
            SchemaColumnMatch(previous_column="Name [2]", uploaded_column="Customer_Name"),
        ],
        summary="**Name** and **Name [2]** are semantically equivalent to **Customer_Name**.",
    ))
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = structured_llm

    result = await analyze_ingestion_schema(previous, uploaded, llm=mock_llm)

    assert [pair.previous_column for pair in result.semantic_matches] == [
        "Name",
        "Name [2]",
    ]
