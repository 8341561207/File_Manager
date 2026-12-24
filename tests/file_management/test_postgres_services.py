"""DB service tests use savepoints so their rows are always rolled back."""
import os
import uuid
from io import BytesIO
import pytest
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.file_management.standard_versions import activate_approved_standard, rollback_standard
from backend.file_management.retrieval import get_current_standard_version, get_standard_file, get_validation_context
from backend.file_management.storage import LocalStorage
from backend.file_management.client_service import register_client
from backend.file_management.upload import upload_file
from backend.file_management.retrieval import get_file, list_files
from backend.contracts.common import ReviewDecisionType, ValidationStatus
from backend.contracts.review_contracts import ReviewDecisionRequest
from backend.database.models.users import User
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.versioning import get_current_file_version, get_file_version
from backend.review.review_service import activate_review, create_review_for_validation, decide_review

@pytest.mark.asyncio
async def test_standard_activation_physical_table_rollback_and_exact_retrieval(db, tmp_path):
    client = Client(client_name="test", client_prefix=f"T{uuid.uuid4().hex[:12]}")
    db.add(client)
    await db.flush()
    storage = LocalStorage(tmp_path)
    standards = []
    for body in (b"first", b"second"):
        file_id = uuid.uuid4()
        key = f"clients/{client.client_id}/{file_id.hex}.csv"
        storage.upload(key, BytesIO(body), "text/csv")
        file = File(file_id=file_id, client_id=client.client_id, filename="standard.csv", file_hash=uuid.uuid4().hex,
                    file_format="CSV", storage_key=key, file_type="STANDARD", file_size=len(body),
                    uploaded_by=uuid.uuid4(), file_status="UPLOADED")
        db.add(file)
        await db.flush()
        standards.append(await activate_approved_standard(db, file_id=file.file_id, client_id=client.client_id))
    current = await get_current_standard_version(db, client.client_id)
    assert current.standard_version_id == standards[1].standard_version_id
    assert (await db.get(ClientCurrentStandard, client.client_id)).standard_version_id == standards[1].standard_version_id
    mirror = await db.get(CurrentStandardFile, client.client_id)
    assert mirror.standard_version_id == standards[1].standard_version_id
    assert mirror.file_id == standards[1].file_id
    retrieved = await get_standard_file(db, standards[0].standard_version_id, client.client_id, storage=storage)
    with retrieved.content as stream:
        assert stream.read() == b"first"
    await rollback_standard(db, client_id=client.client_id, standard_version_id=standards[0].standard_version_id)
    assert (await get_current_standard_version(db, client.client_id)).standard_version_id == standards[0].standard_version_id
    context = await get_validation_context(db, file_id=standards[1].file_id, client_id=client.client_id,
                                           standard_version_id=standards[0].standard_version_id)
    assert context.standard_version_id == standards[0].standard_version_id

@pytest.mark.asyncio
async def test_async_client_upload_duplicate_lookup_and_file_retrieval(db, tmp_path):
    client = await register_client(db, "upload test", f"U{uuid.uuid4().hex[:12]}")
    storage = LocalStorage(tmp_path)
    source = BytesIO(b"Name\nRavi\n")
    uploaded = await upload_file(db, client_id=client.client_id, filename="client_data.csv", content=source,
                                 file_type="SUBMISSION", uploaded_by=uuid.uuid4(), storage=storage)
    assert uploaded.file.file_format == "CSV"
    assert uploaded.duplicate is None
    retrieved = await get_file(db, uploaded.file.file_id, client.client_id, storage=storage)
    with retrieved.content as stream:
        assert stream.read() == b"Name\nRavi\n"
    duplicate = await upload_file(db, client_id=client.client_id, filename="another.csv",
                                  content=BytesIO(b"Name\nRavi\n"), file_type="STANDARD",
                                  uploaded_by=uuid.uuid4(), storage=storage)
    assert duplicate.duplicate is not None
    assert duplicate.file.file_id == uploaded.file.file_id
    assert duplicate.file.filename == "client_data.csv"
    assert len(list(tmp_path.rglob("*.csv"))) == 1


@pytest.mark.asyncio
async def test_pending_versions_stay_inactive_and_stale_approval_is_rejected(db, tmp_path):
    client = await register_client(db, "version test", f"V{uuid.uuid4().hex[:12]}")
    reviewer = User(username="reviewer", email=f"{uuid.uuid4().hex}@example.test",
                    password_hash="test-hash", is_active=True)
    db.add(reviewer)
    await db.flush()
    storage = LocalStorage(tmp_path)
    standard_file_id = uuid.uuid4()
    standard_key = f"clients/{client.client_id}/{standard_file_id.hex}.csv"
    storage.upload(standard_key, BytesIO(b"Name\n"), "text/csv")
    standard_file = File(file_id=standard_file_id, client_id=client.client_id, filename="standard.csv",
                         file_hash=uuid.uuid4().hex, file_format="CSV", storage_key=standard_key,
                         file_type="STANDARD", file_size=5, uploaded_by=reviewer.id, file_status="UPLOADED")
    db.add(standard_file)
    await db.flush()
    standard = await activate_approved_standard(db, file_id=standard_file.file_id, client_id=client.client_id)

    first = await upload_file(db, client_id=client.client_id, filename="records.csv",
                              content=BytesIO(b"Name\nFirst\n"), file_type="SUBMISSION",
                              uploaded_by=reviewer.id, storage=storage)
    first_version = await get_file_version(db, client_id=client.client_id, file_id=first.file.file_id)
    assert first_version.status == "PENDING"
    assert all(item.file_id != first.file.file_id for item in await list_files(db, client.client_id))

    second = await upload_file(db, client_id=client.client_id, filename="records.csv",
                               content=BytesIO(b"Name\nSecond\n"), file_type="SUBMISSION",
                               uploaded_by=reviewer.id, storage=storage)
    assert second.file.file_id != first.file.file_id
    assert second.file.filename == first.file.filename

    runs = []
    reviews = []
    for candidate in (first.file, second.file):
        run = ValidationRun(client_id=client.client_id, file_id=candidate.file_id,
                            standard_version_id=standard.standard_version_id,
                            status=ValidationStatus.PASSED, started_at=client.created_at,
                            completed_at=client.created_at)
        db.add(run)
        await db.flush()
        review = await create_review_for_validation(db, run)
        assert review is not None
        runs.append(run)
        reviews.append(review)

    first_decision = await decide_review(db, ReviewDecisionRequest(
        review_id=reviews[0].review_id, validation_run_id=runs[0].validation_run_id,
        client_id=client.client_id, file_id=first.file.file_id,
        standard_version_id=standard.standard_version_id,
        expected_current_file_id=None, decision=ReviewDecisionType.APPROVED,
    ), reviewed_by=reviewer.id)
    await db.commit()
    await activate_review(db, reviews[0].review_id, activated_by=reviewer.id)
    await db.commit()
    current = await get_current_file_version(db, client_id=client.client_id,
                                             filename="records.csv", file_type="SUBMISSION")
    assert current is not None and current.file_id == first.file.file_id
    assert first_decision.review_status == "APPROVED_PENDING_ACTIVATION"

    await decide_review(db, ReviewDecisionRequest(
        review_id=reviews[1].review_id, validation_run_id=runs[1].validation_run_id,
        client_id=client.client_id, file_id=second.file.file_id,
        standard_version_id=standard.standard_version_id,
        expected_current_file_id=None, decision=ReviewDecisionType.APPROVED,
    ), reviewed_by=reviewer.id)
    await db.commit()
    from backend.core.exceptions import StaleFileVersionError
    with pytest.raises(StaleFileVersionError):
        await activate_review(db, reviews[1].review_id, activated_by=reviewer.id)
    await db.rollback()
