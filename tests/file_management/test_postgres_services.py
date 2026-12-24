"""DB service tests use savepoints so their rows are always rolled back."""
import uuid
from io import BytesIO
import pytest
from sqlalchemy.orm import Session
from backend.database.session import engine
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.file_management.standard_versions import activate_approved_standard, rollback_standard
from backend.file_management.retrieval import get_current_standard_version, get_standard_file, get_validation_context
from backend.file_management.storage import LocalStorage

@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()

def test_standard_activation_physical_table_rollback_and_exact_retrieval(db, tmp_path):
    client = Client(client_name="test", client_prefix=f"T{uuid.uuid4().hex[:12]}")
    db.add(client)
    db.flush()
    storage = LocalStorage(tmp_path)
    standards = []
    for body in (b"first", b"second"):
        file_id = uuid.uuid4()
        key = f"clients/{client.id}/{file_id.hex}.csv"
        storage.upload(key, BytesIO(body), "text/csv")
        file = File(id=file_id, client_id=client.id, filename="standard.csv", file_hash=uuid.uuid4().hex,
                    file_format="CSV", storage_key=key, file_type="STANDARD", file_size=len(body), file_status="UPLOADED")
        db.add(file)
        db.flush()
        standards.append(activate_approved_standard(db, file_id=file.id, client_id=client.id))
    current = get_current_standard_version(db, client.id)
    assert current.id == standards[1].id
    assert db.get(ClientCurrentStandard, client.id).standard_version_id == standards[1].id
    mirror = db.get(CurrentStandardFile, client.id)
    assert mirror.standard_version_id == standards[1].id
    assert mirror.file_id == standards[1].file_id
    with get_standard_file(db, standards[0].id, client.id, storage=storage).content as stream:
        assert stream.read() == b"first"
    rollback_standard(db, client_id=client.id, standard_version_id=standards[0].id)
    assert get_current_standard_version(db, client.id).id == standards[0].id
    context = get_validation_context(db, file_id=standards[1].file_id, client_id=client.id,
                                     standard_version_id=standards[0].id)
    assert context.standard_version_id == standards[0].id
