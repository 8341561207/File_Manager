"""DB service tests use savepoints so their rows are always rolled back."""
import uuid
from io import BytesIO
import pytest
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.contracts.common import ValidationStatus, ReviewDecisionType
from backend.database.models.validation_runs import ValidationRun
from backend.database.models.review_decisions import ReviewDecision
from backend.file_management.standard_versions import activate_approved_standard, rollback_standard
from backend.file_management.retrieval import get_current_standard_version, get_standard_file, get_validation_context
from backend.file_management.storage import LocalStorage
from backend.file_management.client_service import register_client
from backend.file_management.upload import upload_file
from backend.file_management.retrieval import get_file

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
        candidate_version = StandardFileVersion(
            client_id=client.client_id,
            file_id=file.file_id,
            version_no=len(standards) + 1,
            status="APPROVED",
            created_by=uuid.uuid4(),
        )
        db.add(candidate_version)
        await db.flush()
        run = ValidationRun(
            client_id=client.client_id,
            file_id=file.file_id,
            standard_version_id=candidate_version.standard_version_id,
            status=ValidationStatus.PASSED,
        )
        db.add(run)
        await db.flush()
        approval = ReviewDecision(
            validation_run_id=run.validation_run_id,
            decision=ReviewDecisionType.APPROVED,
        )
        db.add(approval)
        await db.flush()
        expected = await db.get(
            ClientCurrentStandard,
            client.client_id,
        )
        expected_file_id = None
        expected_version_id = None
        if expected is not None:
            expected_version = await db.get(
                StandardFileVersion,
                expected.standard_version_id,
            )
            expected_file_id = (
                expected_version.file_id
                if expected_version is not None
                else None
            )
            expected_version_id = expected.standard_version_id
        standards.append(
            await activate_approved_standard(
                db,
                client_id=client.client_id,
                file_id=file.file_id,
                expected_current_file_id=expected_file_id,
                expected_current_version_id=expected_version_id,
                approval_decision_id=approval.decision_id,
            )
        )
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
                                  content=BytesIO(b"Name\nRavi\n"), file_type="SUBMISSION",
                                  uploaded_by=uuid.uuid4(), storage=storage)
    assert duplicate.duplicate is not None
