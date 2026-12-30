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


@pytest.mark.asyncio
async def test_reject_review_deletes_stored_object_from_bucket(monkeypatch):
    client_id, file_id, standard_id, user_id, run_id, review_id = (uuid4() for _ in range(6))
    storage_key = f"clients/{client_id}/{file_id.hex}.csv"
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None, status=ReviewStatus.PENDING_REVIEW.value,
    )
    file = SimpleNamespace(
        file_id=file_id,
        client_id=client_id,
        file_status="PENDING_REVIEW",
        storage_key=storage_key,
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, None]),
        get=AsyncMock(return_value=file),
        add=Mock(),
        flush=AsyncMock(),
    )
    reject_version = AsyncMock()
    storage = Mock()
    audit = AsyncMock()
    monkeypatch.setattr(review_service, "reject_file_version", reject_version)
    monkeypatch.setattr(review_service, "get_storage", lambda: storage)
    monkeypatch.setattr(review_service, "record_audit_event", audit)

    request = ReviewDecisionRequest(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None, decision=ReviewDecisionType.REJECTED,
        decision_reason="Schema mismatch rejected.",
    )

    result = await review_service.decide_review(db, request, reviewed_by=user_id)

    assert result.review_status == ReviewStatus.REJECTED
    assert review.status == ReviewStatus.REJECTED.value
    assert file.file_status == "REJECTED"
    reject_version.assert_awaited_once_with(db, client_id=client_id, file_id=file_id)
    storage.delete.assert_called_once_with(storage_key)
    audit.assert_awaited_once()
    assert audit.call_args.kwargs["details"]["storage_object_deleted"] is True


@pytest.mark.asyncio
async def test_list_review_queue_includes_client_metadata():
    client_id, file_id, run_id, review_id = (uuid4() for _ in range(4))
    now = datetime.now(timezone.utc)
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=None, expected_current_file_id=None,
        status=ReviewStatus.PENDING_REVIEW.value, created_at=now,
    )
    client = SimpleNamespace(client_id=client_id, client_name="Acme Corp", client_prefix="ACME")
    file = SimpleNamespace(file_id=file_id, filename="ACME_customers.csv")
    db = SimpleNamespace(
        scalars=AsyncMock(side_effect=[
            SimpleNamespace(all=lambda: [review]),
            SimpleNamespace(all=lambda: [client]),
            SimpleNamespace(all=lambda: [file]),
            SimpleNamespace(all=lambda: []),
        ]),
    )

    items = await review_service.list_review_queue(db, client_id=client_id)

    assert len(items) == 1
    assert items[0].client_name == "Acme Corp"
    assert items[0].client_prefix == "ACME"
    assert items[0].filename == "ACME_customers.csv"
