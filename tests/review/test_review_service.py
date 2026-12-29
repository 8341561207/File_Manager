from io import BytesIO
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.validation.extractor import AmbiguousFileExtractionError
from backend.contracts.common import ReviewDecisionType, ReviewStatus
from backend.contracts.review_contracts import ReviewDecisionRequest
from backend.review import review_service


@pytest.mark.asyncio
async def test_approve_records_separate_decision_and_leaves_activation_retryable(monkeypatch):
    client_id, file_id, standard_id, user_id, run_id, review_id = (uuid4() for _ in range(6))
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None, status=ReviewStatus.PENDING_REVIEW.value,
    )
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[review, None]), add=Mock(), flush=AsyncMock())
    audit = AsyncMock()
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    request = ReviewDecisionRequest(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None, decision=ReviewDecisionType.APPROVED,
        decision_reason="Reviewed and accepted.",
    )

    result = await review_service.decide_review(db, request, reviewed_by=user_id)

    decision = db.add.call_args.args[0]
    assert decision.decision == ReviewDecisionType.APPROVED.value
    assert decision.review_id == review_id
    assert decision.reviewed_by == user_id
    assert decision.decision_id == result.decision_id
    assert review.status == ReviewStatus.APPROVED_PENDING_ACTIVATION.value
    assert result.review_status == ReviewStatus.APPROVED_PENDING_ACTIVATION
    audit.assert_awaited_once()


@pytest.mark.asyncio
async def test_activation_service_marks_review_activated_and_is_idempotent(monkeypatch):
    review_id, client_id, file_id, decision_id, user_id = (uuid4() for _ in range(5))
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=uuid4(), client_id=client_id,
        file_id=file_id, standard_version_id=uuid4(), expected_current_file_id=None,
        proposed_schema=None, status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[review, decision]), flush=AsyncMock())
    activate = AsyncMock()
    audit = AsyncMock()
    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "record_audit_event", audit)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    activate.assert_awaited_once_with(
        db, client_id=client_id, candidate_file_id=file_id,
        expected_current_file_id=None, approval_decision_id=decision_id,
    )
    audit.assert_awaited_once()


@pytest.mark.asyncio
async def test_already_activated_review_retry_does_not_duplicate_audit(monkeypatch):
    review = SimpleNamespace(review_id=uuid4(), status=ReviewStatus.ACTIVATED.value)
    decision = SimpleNamespace(decision="APPROVED")
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[review, decision]))
    activate = AsyncMock()
    audit = AsyncMock()
    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "record_audit_event", audit)

    result = await review_service.activate_review(db, review.review_id, activated_by=uuid4())

    assert result is review
    activate.assert_not_awaited()
    audit.assert_not_awaited()


@pytest.mark.asyncio
async def test_ambiguous_review_activation_does_not_persist_or_activate(monkeypatch):
    review_id, client_id, file_id, decision_id, user_id = (uuid4() for _ in range(5))
    review = SimpleNamespace(
        review_id=review_id,
        validation_run_id=uuid4(),
        client_id=client_id,
        file_id=file_id,
        standard_version_id=uuid4(),
        expected_current_file_id=None,
        expected_schema_version=1,
        proposed_schema={"client_prefix": "ACME", "columns": []},
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(
        decision_id=decision_id,
        decision=ReviewDecisionType.APPROVED.value,
    )
    accepted = SimpleNamespace(version=1)
    uploaded = SimpleNamespace(
        content=BytesIO(b"source"),
        file_format="CSV",
        filename="upload.csv",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
    )
    monkeypatch.setattr(
        review_service,
        "get_file",
        AsyncMock(return_value=uploaded),
    )
    monkeypatch.setattr(
        review_service,
        "extract_file_data",
        AsyncMock(return_value={
            "extraction_status": "ambiguous",
            "diagnostics": {"candidates": [{"cell_range": "A1:B3"}]},
            "columns": [],
            "records": [],
        }),
    )
    activate = AsyncMock()
    persist = AsyncMock()
    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)

    with pytest.raises(AmbiguousFileExtractionError):
        await review_service.activate_review(
            db,
            review_id,
            activated_by=user_id,
        )

    assert uploaded.content.closed
    activate.assert_not_awaited()
    persist.assert_not_awaited()
