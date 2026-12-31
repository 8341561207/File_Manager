from io import BytesIO
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.validation.extractor import AmbiguousFileExtractionError
from backend.contracts.common import ReviewDecisionType, ReviewStatus
from backend.contracts.review_contracts import ReviewDecisionRequest
from backend.database.models.client_schemas import ClientSchema
from backend.review import review_service
from backend.validation.transformations import apply_transformations_to_records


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
        proposed_schema=None, proposed_transformations=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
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


@pytest.mark.asyncio
async def test_activate_schema_change_only(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema={"client_prefix": "ACME", "columns": [{"name": "City", "data_type": "string", "position": 0}]},
        proposed_transformations=None,
        expected_schema_version=1,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={}, transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"City\nchennai\n"),
        file_format="CSV", filename="test.csv",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(return_value=2)
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "City", "position": 0}],
        "records": [{"City": "chennai"}, {"City": "delhi"}],
        "total_records": 2,
    })
    model_validate = Mock(return_value=SimpleNamespace(model_dump=lambda mode: {"client_prefix": "ACME", "columns": []}))

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)
    monkeypatch.setattr(review_service.FileSchema, "model_validate", model_validate)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    activate.assert_awaited_once()
    persist.assert_awaited_once()
    assert accepted.schema_json == {"client_prefix": "ACME", "columns": []}
    assert accepted.transformations_json == {}
    assert accepted.version == 2
    assert accepted.source_file_id == file_id
    assert accepted.updated_by == user_id


@pytest.mark.asyncio
async def test_activate_transformation_change_only(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema=None,
        proposed_transformations={"City": "uppercase", "Customer_Name": "uppercase"},
        expected_schema_version=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={"client_prefix": "ACME", "columns": []},
        transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"City,Customer_Name\nchennai,tara\n"),
        file_format="CSV", filename="test.csv",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(return_value=2)
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "City", "position": 0}, {"name": "Customer_Name", "position": 1}],
        "records": [{"City": "chennai", "Customer_Name": "tara"}, {"City": "delhi", "Customer_Name": "dev"}],
        "total_records": 2,
    })

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    activate.assert_awaited_once()
    persist.assert_awaited_once()
    persisted_records = persist.call_args.kwargs["records"]
    assert persisted_records == [
        {"City": "CHENNAI", "Customer_Name": "TARA"},
        {"City": "DELHI", "Customer_Name": "DEV"},
    ]
    assert accepted.transformations_json == {"City": "uppercase", "Customer_Name": "uppercase"}
    assert accepted.schema_json == {"client_prefix": "ACME", "columns": []}
    assert accepted.version == 2


@pytest.mark.asyncio
async def test_activate_both_schema_and_transformation_changes(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema={"client_prefix": "ACME", "columns": [{"name": "City", "data_type": "string", "position": 0}]},
        proposed_transformations={"City": "uppercase"},
        expected_schema_version=1,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={}, transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"City\nchennai\n"),
        file_format="CSV", filename="test.csv",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(return_value=1)
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "City", "position": 0}],
        "records": [{"City": "chennai"}],
        "total_records": 1,
    })
    model_validate = Mock(return_value=SimpleNamespace(model_dump=lambda mode: {"client_prefix": "ACME", "columns": []}))

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)
    monkeypatch.setattr(review_service.FileSchema, "model_validate", model_validate)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    assert accepted.schema_json == {"client_prefix": "ACME", "columns": []}
    assert accepted.transformations_json == {"City": "uppercase"}
    assert accepted.version == 2


@pytest.mark.asyncio
async def test_activate_neither_change_skips_processing(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema=None,
        proposed_transformations=None,
        expected_schema_version=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision]),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock()
    audit = AsyncMock()
    get_file = AsyncMock()
    extract = AsyncMock()

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    activate.assert_awaited_once()
    persist.assert_not_awaited()
    get_file.assert_not_awaited()
    extract.assert_not_awaited()


@pytest.mark.asyncio
async def test_activate_transformation_persists_all_records(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema=None,
        proposed_transformations={"Phone": "remove_spaces"},
        expected_schema_version=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={}, transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"Phone\n9876500601\n9876500602\n"),
        file_format="CSV", filename="test.csv",
    )
    records = [
        {"Phone": "9876500601"},
        {"Phone": "9876500602"},
        {"Phone": "9876500603"},
    ]
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(return_value=3)
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "Phone", "position": 0}],
        "records": records,
        "total_records": 3,
    })

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    persisted_records = persist.call_args.kwargs["records"]
    assert len(persisted_records) == 3
    assert persisted_records == [
        {"Phone": "9876500601"},
        {"Phone": "9876500602"},
        {"Phone": "9876500603"},
    ]


@pytest.mark.asyncio
async def test_activate_transformation_leaves_original_columns_unchanged(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema=None,
        proposed_transformations={"City": "uppercase"},
        expected_schema_version=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={}, transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"City,Phone\nchennai,001101\n"),
        file_format="CSV", filename="test.csv",
    )
    records = [{"City": "chennai", "Phone": "001101"}]
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(return_value=1)
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "City", "position": 0}, {"name": "Phone", "position": 1}],
        "records": records,
        "total_records": 1,
    })

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)

    result = await review_service.activate_review(db, review_id, activated_by=user_id)

    assert result.status == ReviewStatus.ACTIVATED.value
    persisted_records = persist.call_args.kwargs["records"]
    assert persisted_records == [{"City": "CHENNAI", "Phone": "001101"}]


@pytest.mark.asyncio
async def test_activate_persistence_failure_does_not_activate_review(monkeypatch):
    client_id, file_id, review_id, decision_id, user_id = (uuid4() for _ in range(5))
    standard_id, run_id = uuid4(), uuid4()
    review = SimpleNamespace(
        review_id=review_id, validation_run_id=run_id, client_id=client_id,
        file_id=file_id, standard_version_id=standard_id,
        expected_current_file_id=None,
        proposed_schema=None,
        proposed_transformations={"City": "uppercase"},
        expected_schema_version=None,
        status=ReviewStatus.APPROVED_PENDING_ACTIVATION.value,
    )
    decision = SimpleNamespace(decision_id=decision_id, decision="APPROVED")
    accepted = SimpleNamespace(
        version=1, schema_json={}, transformations_json={}, source_file_id=None, updated_by=None
    )
    uploaded = SimpleNamespace(
        content=BytesIO(b"City\nchennai\n"),
        file_format="CSV", filename="test.csv",
    )
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[review, decision, accepted]),
        get=AsyncMock(return_value=SimpleNamespace(file_id=file_id)),
        flush=AsyncMock(),
    )
    activate = AsyncMock()
    persist = AsyncMock(side_effect=RuntimeError("storage write failed"))
    audit = AsyncMock()
    get_file = AsyncMock(return_value=uploaded)
    extract = AsyncMock(return_value={
        "extraction_status": "clean",
        "columns": [{"name": "City", "position": 0}],
        "records": [{"City": "chennai"}],
        "total_records": 1,
    })

    monkeypatch.setattr(review_service, "activate_approved_file_version", activate)
    monkeypatch.setattr(review_service, "persist_records", persist)
    monkeypatch.setattr(review_service, "record_audit_event", audit)
    monkeypatch.setattr(review_service, "get_file", get_file)
    monkeypatch.setattr(review_service, "extract_file_data", extract)

    with pytest.raises(RuntimeError, match="storage write failed"):
        await review_service.activate_review(db, review_id, activated_by=user_id)

    activate.assert_awaited_once()
    persist.assert_awaited_once()
    # Review status must not be ACTIVATED since activation happens after persist
    assert review.status != ReviewStatus.ACTIVATED.value
