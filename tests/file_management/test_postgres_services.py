"""DB service tests use savepoints so their rows are always rolled back."""
import os
import uuid
from io import BytesIO
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine
from backend.core.config import settings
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
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a separate PostgreSQL test database.")
    test_target = make_url(test_url)
    app_target = make_url(settings.database_url)
    if test_target.host == app_target.host and test_target.database == app_target.database:
        pytest.fail("TEST_DATABASE_URL resolves to the application database; refusing to write test rows.")

    engine = create_async_engine(test_url, pool_pre_ping=True)
    connection = await engine.connect()
    try:
        revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        await connection.rollback()
        if revision not in {"20261224_0002", "20261224_0003"}:
            pytest.fail("The isolated TEST_DATABASE_URL database must be migrated through revision 20261224_0002.")
        transaction = await connection.begin()
        session = AsyncSession(bind=connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            if transaction.is_active:
                await transaction.rollback()
    finally:
        await connection.close()
        await engine.dispose()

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
