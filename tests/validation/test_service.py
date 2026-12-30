import asyncio
import threading
import time
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.contracts.common import FileType, ValidationStatus
from backend.contracts.file_contracts import FileContext
from backend.contracts.validation_contracts import ValidationIssue, ValidationResult
from backend.core.exceptions import (
    ClientNotFoundError,
    FileNotFoundError,
    FileUnavailableError,
    StandardVersionNotFoundError,
)
from backend.database.models.validation_issues import (
    ValidationIssue as ValidationIssueModel,
)
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.retrieval import RetrievedFile
from backend.validation import service
from backend.validation.extractor import FileExtractionError
from backend.validation.schemas import ColumnMatchResponse, ColumnDefinition, FileSchema
from backend.validation.semantic_matcher import SemanticMatchResult


def _db():
    db = Mock()
    db.scalar = AsyncMock(return_value=None)
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def _context(client_id, file_id, standard_version_id):
    return FileContext(
        client_id=client_id,
        file_id=file_id,
        filename="ACME_submission.csv",
        file_format="CSV",
        file_hash="a" * 64,
        file_type=FileType.SUBMISSION,
        standard_version_id=standard_version_id,
        storage_key="internal/key.csv",
        uploaded_by=uuid4(),
        uploaded_at=datetime.now(timezone.utc),
    )


def _retrieved(file_id, client_id, filename, file_type, body):
    return RetrievedFile(
        file_id=file_id,
        client_id=client_id,
        filename=filename,
        file_format="CSV",
        file_hash="b" * 64,
        file_type=file_type,
        content=BytesIO(body),
    )


def _issue(issue_type="MISSING_COLUMN"):
    return ValidationIssue(
        issue_id=uuid4(),
        issue_type=issue_type,
        explanation="Test finding.",
        requires_review=True,
    )


def _configure_pipeline(monkeypatch, *, structural_issues, semantic_result):
    client_id = uuid4()
    file_id = uuid4()
    standard_version_id = uuid4()
    context = _context(client_id, file_id, standard_version_id)
    submission = _retrieved(
        file_id, client_id, "ACME_submission.csv", "SUBMISSION", b"submission"
    )
    standard = _retrieved(
        uuid4(), client_id, "ACME_standard.csv", "STANDARD", b"standard"
    )

    monkeypatch.setattr(
        service, "get_client", AsyncMock(return_value=SimpleNamespace(client_prefix="ACME"))
    )
    monkeypatch.setattr(
        service,
        "get_current_standard_version",
        AsyncMock(return_value=SimpleNamespace(standard_version_id=standard_version_id)),
    )
    context_lookup = AsyncMock(return_value=context)
    standard_retrieval = AsyncMock(return_value=standard)
    monkeypatch.setattr(service, "get_validation_context", context_lookup)
    monkeypatch.setattr(service, "get_file", AsyncMock(return_value=submission))
    monkeypatch.setattr(service, "get_standard_file", standard_retrieval)

    async def extract(data, file_format, **_options):
        return {"source": data.decode(), "columns": [], "records": []}

    async def build(data, client_prefix):
        return FileSchema(
            client_prefix=client_prefix,
            columns=[ColumnDefinition(name="Name", data_type="string", position=0)],
        )

    monkeypatch.setattr(service, "extract_file_data", extract)
    monkeypatch.setattr(service, "build_file_schema", build)
    monkeypatch.setattr(
        service,
        "compare_schemas",
        AsyncMock(return_value=structural_issues),
    )
    semantic_match = AsyncMock(return_value=semantic_result)
    monkeypatch.setattr(
        service,
        "suggest_semantic_matches",
        semantic_match,
    )
    return (
        client_id,
        file_id,
        standard_version_id,
        submission,
        standard,
        context_lookup,
        standard_retrieval,
        semantic_match,
    )


@pytest.mark.asyncio
async def test_validate_file_preserves_structural_findings_and_semantic_suggestions(
    monkeypatch,
):
    structural = _issue()
    suggestion = ColumnMatchResponse(
        standard_column="Customer name",
        uploaded_column="Client name",
        is_equivalent=False,
        confidence="Low",
        explanation="The meaning is uncertain.",
    )
    semantic = SemanticMatchResult(
        status="partial",
        suggestions=[suggestion],
        errors=["One candidate could not be evaluated."],
    )
    (
        client_id,
        file_id,
        standard_id,
        submission,
        standard,
        context_lookup,
        standard_retrieval,
        _,
    ) = _configure_pipeline(
        monkeypatch, structural_issues=[structural], semantic_result=semantic
    )
    started_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    completed_at = datetime(2026, 1, 1, 0, 0, 5, tzinfo=timezone.utc)
    timestamps = iter((started_at, completed_at))

    class FakeDatetime:
        @staticmethod
        def now(tz=None):
            return next(timestamps)

    monkeypatch.setattr(service, "datetime", FakeDatetime)
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.ISSUES_FOUND
    assert result.standard_version_id == standard_id
    assert result.issues[0] == structural
    assert result.issues[1].issue_type == "SEMANTIC_MATCH_SUGGESTION"
    assert result.issues[1].confidence.value == "Low"
    assert "Suggested equivalence: False" in result.issues[1].explanation
    assert result.issues[2].issue_type == "SEMANTIC_MATCHER_ERROR"
    assert result.issues[2].explanation == (
        "Semantic matching could not evaluate a candidate column pair."
    )
    assert submission.content.closed and standard.content.closed
    context_lookup.assert_awaited_once_with(
        db,
        file_id=file_id,
        client_id=client_id,
        standard_version_id=standard_id,
    )
    standard_retrieval.assert_awaited_once_with(db, standard_id, client_id)

    run = db.add.call_args.args[0]
    assert isinstance(run, ValidationRun)
    assert run.validation_run_id == result.validation_run_id
    assert run.client_id == client_id
    assert run.file_id == file_id
    assert run.standard_version_id == standard_id
    assert run.status == ValidationStatus.ISSUES_FOUND
    assert run.started_at == started_at
    assert run.completed_at == completed_at
    assert run.started_at <= run.completed_at
    assert "1 structural finding(s)" in run.summary
    assert "2 semantic item(s)" in run.summary

    issue_rows = db.add_all.call_args.args[0]
    assert len(issue_rows) == 3
    assert all(isinstance(row, ValidationIssueModel) for row in issue_rows)
    assert issue_rows[0].issue_id == structural.issue_id
    assert issue_rows[0].issue_type == "MISSING_COLUMN"
    assert issue_rows[1].issue_type == "SEMANTIC_MATCH_SUGGESTION"
    assert issue_rows[1].actual_column == "Client name"
    assert issue_rows[1].confidence == "Low"
    assert issue_rows[2].issue_type == "SEMANTIC_MATCHER_ERROR"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_semantic_matcher_failure_is_preserved_without_changing_status(
    monkeypatch,
):
    client_id, file_id, _, _, _, _, _, _ = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(
            status="unavailable", errors=["Groq is unavailable."]
        ),
    )
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.PASSED
    assert len(result.issues) == 1
    assert result.issues[0].issue_type == "SEMANTIC_MATCHER_ERROR"
    assert result.issues[0].explanation == (
        "Semantic matching could not evaluate a candidate column pair."
    )
    run = db.add.call_args.args[0]
    assert run.started_at <= run.completed_at
    assert run.status == ValidationStatus.PASSED


@pytest.mark.asyncio
async def test_operational_pipeline_error_returns_and_persists_failed_result(
    monkeypatch,
):
    client_id, file_id, standard_id, submission, standard, *_ = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(status="completed"),
    )

    async def fail_extract(data, file_format, **_options):
        raise FileExtractionError("Bad uploaded data.")

    monkeypatch.setattr(service, "extract_file_data", fail_extract)
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.FAILED
    assert result.standard_version_id == standard_id
    assert result.issues[0].issue_type == "VALIDATION_ERROR"
    assert result.issues[0].explanation == (
        "Validation could not complete due to an operational error."
    )
    assert submission.content.closed and standard.content.closed
    run = db.add.call_args.args[0]
    assert run.started_at <= run.completed_at
    assert "0 structural finding(s)" in run.summary
    assert "1 operational error(s)" in run.summary
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ambiguous_extraction_stops_validation_before_schema_building(
    monkeypatch,
):
    client_id, file_id, _, submission, standard, _, _, semantic_match = (
        _configure_pipeline(
            monkeypatch,
            structural_issues=[],
            semantic_result=SemanticMatchResult(status="completed"),
        )
    )
    monkeypatch.setattr(
        service,
        "extract_file_data",
        AsyncMock(return_value={
            "extraction_status": "ambiguous",
            "diagnostics": {"candidates": [{"sheet_name": "Data"}]},
            "columns": [],
            "records": [],
        }),
    )
    build_schema = AsyncMock()
    monkeypatch.setattr(service, "build_file_schema", build_schema)
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.FAILED
    assert result.issues[0].issue_type == "EXTRACTION_AMBIGUOUS"
    assert "Data" in result.issues[0].explanation
    assert "1 extraction decision(s)" in db.add.call_args.args[0].summary
    build_schema.assert_not_awaited()
    semantic_match.assert_not_awaited()
    assert submission.content.closed and standard.content.closed


@pytest.mark.asyncio
async def test_standard_retrieval_failure_closes_submitted_stream(monkeypatch):
    client_id, file_id, _, submission, _, *_ = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(status="completed"),
    )
    monkeypatch.setattr(
        service,
        "get_standard_file",
        AsyncMock(side_effect=FileUnavailableError("unavailable")),
    )
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.FAILED
    assert submission.content.closed
    assert result.issues[0].issue_type == "VALIDATION_ERROR"
    assert db.commit.await_count == 1


@pytest.mark.asyncio
async def test_missing_active_standard_is_preserved_as_precondition(monkeypatch):
    monkeypatch.setattr(
        service, "get_client", AsyncMock(return_value=SimpleNamespace(client_prefix="ACME"))
    )
    current_standard = AsyncMock(
        side_effect=StandardVersionNotFoundError("missing standard")
    )
    monkeypatch.setattr(service, "get_current_standard_version", current_standard)
    db = _db()

    with pytest.raises(StandardVersionNotFoundError):
        await service.validate_file(db, file_id=uuid4(), client_id=uuid4())

    current_standard.assert_awaited_once()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_or_inactive_client_is_preserved_as_precondition(monkeypatch):
    client_lookup = AsyncMock(side_effect=ClientNotFoundError("inactive client"))
    monkeypatch.setattr(service, "get_client", client_lookup)
    current_standard = AsyncMock()
    monkeypatch.setattr(service, "get_current_standard_version", current_standard)
    db = _db()

    with pytest.raises(ClientNotFoundError):
        await service.validate_file(db, file_id=uuid4(), client_id=uuid4())

    client_lookup.assert_awaited_once()
    current_standard.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_submission_file_fails_and_closes_both_streams(monkeypatch):
    client_id, file_id, _, submission, standard, _, _, semantic_match = (
        _configure_pipeline(
            monkeypatch,
            structural_issues=[],
            semantic_result=SemanticMatchResult(status="completed"),
        )
    )
    submission.file_type = "STANDARD"
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.FAILED
    assert submission.content.closed and standard.content.closed
    assert result.issues[0].issue_type == "VALIDATION_ERROR"
    semantic_match.assert_not_awaited()


@pytest.mark.asyncio
async def test_unexpected_semantic_exception_is_logged_and_not_exposed(
    monkeypatch, caplog
):
    client_id, file_id, _, _, _, _, _, semantic_match = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(status="completed"),
    )
    semantic_match.side_effect = RuntimeError("private internal detail")
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.PASSED
    assert result.issues[0].issue_type == "SEMANTIC_MATCHER_ERROR"
    assert "private internal detail" not in result.issues[0].explanation
    assert "Unexpected semantic matcher failure" in caplog.text


@pytest.mark.asyncio
async def test_file_stream_reads_run_off_event_loop_thread(monkeypatch):
    client_id, file_id, _, submission, standard, *_ = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(status="completed"),
    )

    class SlowTrackingStream(BytesIO):
        def read(self, *args, **kwargs):
            self.reader_thread_id = threading.get_ident()
            time.sleep(0.03)
            return super().read(*args, **kwargs)

    submission.content = SlowTrackingStream(b"submission")
    standard.content = SlowTrackingStream(b"standard")
    event_loop_thread_id = threading.get_ident()
    db = _db()

    async def heartbeat():
        await asyncio.sleep(0.005)
        return True

    validation_task = asyncio.create_task(
        service.validate_file(db, file_id=file_id, client_id=client_id)
    )
    heartbeat_task = asyncio.create_task(heartbeat())
    result, heartbeat_ran = await asyncio.gather(validation_task, heartbeat_task)

    assert result.overall_status == ValidationStatus.PASSED
    assert heartbeat_ran
    assert submission.content.reader_thread_id != event_loop_thread_id
    assert standard.content.reader_thread_id != event_loop_thread_id
    assert submission.content.closed and standard.content.closed


@pytest.mark.asyncio
async def test_stream_read_failure_returns_failed_and_closes_streams(monkeypatch):
    client_id, file_id, _, submission, standard, *_ = _configure_pipeline(
        monkeypatch,
        structural_issues=[],
        semantic_result=SemanticMatchResult(status="completed"),
    )

    class FailingReadStream(BytesIO):
        def read(self, *args, **kwargs):
            raise OSError("private stream detail")

    submission.content = FailingReadStream(b"submission")
    db = _db()

    result = await service.validate_file(db, file_id=file_id, client_id=client_id)

    assert result.overall_status == ValidationStatus.FAILED
    assert result.issues[0].issue_type == "VALIDATION_ERROR"
    assert "private stream detail" not in result.issues[0].explanation
    assert submission.content.closed and standard.content.closed


@pytest.mark.asyncio
async def test_missing_file_precondition_is_raised_without_persisting(monkeypatch):
    client_id = uuid4()
    standard_version_id = uuid4()
    monkeypatch.setattr(
        service, "get_client", AsyncMock(return_value=SimpleNamespace(client_prefix="ACME"))
    )
    monkeypatch.setattr(
        service,
        "get_current_standard_version",
        AsyncMock(return_value=SimpleNamespace(standard_version_id=standard_version_id)),
    )
    monkeypatch.setattr(
        service,
        "get_validation_context",
        AsyncMock(side_effect=FileNotFoundError("missing")),
    )
    db = _db()

    with pytest.raises(FileNotFoundError):
        await service.validate_file(db, file_id=uuid4(), client_id=client_id)

    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_persistence_failure_rolls_back_and_propagates():
    db = _db()
    db.commit.side_effect = RuntimeError("database unavailable")
    result = ValidationResult(
        validation_run_id=uuid4(),
        client_id=uuid4(),
        file_id=uuid4(),
        standard_version_id=uuid4(),
        overall_status=ValidationStatus.PASSED,
        issues=[],
        created_at=datetime.now(timezone.utc),
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.persist_validation_result(
            db, result, started_at=result.created_at
        )

    db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_persistence_adds_run_and_issue_rows():
    db = _db()
    issue = _issue("ADDED_COLUMN")
    result = ValidationResult(
        validation_run_id=uuid4(),
        client_id=uuid4(),
        file_id=uuid4(),
        standard_version_id=uuid4(),
        overall_status=ValidationStatus.ISSUES_FOUND,
        issues=[issue],
        created_at=datetime.now(timezone.utc),
    )

    await service.persist_validation_result(db, result, started_at=result.created_at)

    run = db.add.call_args.args[0]
    rows = db.add_all.call_args.args[0]
    assert isinstance(run, ValidationRun)
    assert run.status == ValidationStatus.ISSUES_FOUND
    assert run.validation_run_id == result.validation_run_id
    assert run.client_id == result.client_id
    assert run.file_id == result.file_id
    assert run.standard_version_id == result.standard_version_id
    assert run.started_at == result.created_at
    assert run.completed_at == result.created_at
    assert "1 structural finding(s)" in run.summary
    assert len(rows) == 1
    assert isinstance(rows[0], ValidationIssueModel)
    assert rows[0].issue_id == issue.issue_id
    assert rows[0].validation_run_id == result.validation_run_id
    assert rows[0].issue_type == "ADDED_COLUMN"
    assert rows[0].explanation == issue.explanation
    assert db.flush.await_count == 2
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_flush_failure_rolls_back_and_does_not_commit():
    db = _db()
    db.flush.side_effect = RuntimeError("flush failed")
    result = ValidationResult(
        validation_run_id=uuid4(),
        client_id=uuid4(),
        file_id=uuid4(),
        standard_version_id=uuid4(),
        overall_status=ValidationStatus.PASSED,
        issues=[],
        created_at=datetime.now(timezone.utc),
    )

    with pytest.raises(RuntimeError, match="flush failed"):
        await service.persist_validation_result(
            db, result, started_at=result.created_at
        )

    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()
