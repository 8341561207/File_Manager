"""DB service tests use savepoints so their rows are always rolled back."""
import uuid
from io import BytesIO
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from backend.database.session import engine
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.file_management.standard_versions import activate_approved_standard, rollback_standard
from backend.file_management.retrieval import get_current_standard_version, get_standard_file, get_validation_context
from backend.file_management.storage import LocalStorage
from backend.file_management.client_service import register_client
from backend.file_management.upload import upload_file
from backend.file_management.retrieval import get_file

@pytest.fixture
async def db():
    connection = await engine.connect()
    transaction = await connection.begin()
    session = AsyncSession(bind=connection, expire_on_commit=False,
                           join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()

@pytest.mark.asyncio
async def test_standard_activation_physical_table_rollback_and_exact_retrieval(db, tmp_path):
    client = Client(client_name="test", client_prefix=f"T{uuid.uuid4().hex[:12]}")
    db.add(client)
    await db.flush()
    storage = LocalStorage(tmp_path)
    standards = []
    for body in (b"first", b"second"):
        file_id = uuid.uuid4()
        key = f"clients/{client.id}/{file_id.hex}.csv"
        storage.upload(key, BytesIO(body), "text/csv")
        file = File(id=file_id, client_id=client.id, filename="standard.csv", file_hash=uuid.uuid4().hex,
                    file_format="CSV", storage_key=key, file_type="STANDARD", file_size=len(body), file_status="UPLOADED")
        db.add(file)
        await db.flush()
        standards.append(await activate_approved_standard(db, file_id=file.id, client_id=client.id))
    current = await get_current_standard_version(db, client.id)
    assert current.id == standards[1].id
    assert (await db.get(ClientCurrentStandard, client.id)).standard_version_id == standards[1].id
    mirror = await db.get(CurrentStandardFile, client.id)
    assert mirror.standard_version_id == standards[1].id
    assert mirror.file_id == standards[1].file_id
    retrieved = await get_standard_file(db, standards[0].id, client.id, storage=storage)
    with retrieved.content as stream:
        assert stream.read() == b"first"
    await rollback_standard(db, client_id=client.id, standard_version_id=standards[0].id)
    assert (await get_current_standard_version(db, client.id)).id == standards[0].id
    context = await get_validation_context(db, file_id=standards[1].file_id, client_id=client.id,
                                           standard_version_id=standards[0].id)
    assert context.standard_version_id == standards[0].id

@pytest.mark.asyncio
async def test_async_client_upload_duplicate_lookup_and_file_retrieval(db, tmp_path):
    client = await register_client(db, "upload test", f"U{uuid.uuid4().hex[:12]}")
    storage = LocalStorage(tmp_path)
    source = BytesIO(b"Name\nRavi\n")
    uploaded = await upload_file(db, client_id=client.id, filename="client_data.csv", content=source,
                                 file_type="SUBMISSION", storage=storage)
    assert uploaded.file.file_format == "CSV"
    assert uploaded.duplicate is None
    retrieved = await get_file(db, uploaded.file.id, client.id, storage=storage)
    with retrieved.content as stream:
        assert stream.read() == b"Name\nRavi\n"
    duplicate = await upload_file(db, client_id=client.id, filename="another.csv",
                                  content=BytesIO(b"Name\nRavi\n"), file_type="SUBMISSION", storage=storage)
    assert duplicate.duplicate is not None
