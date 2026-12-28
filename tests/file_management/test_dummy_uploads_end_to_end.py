from io import BytesIO
from pathlib import Path
import uuid

import pytest
from sqlalchemy import select

from backend.contracts.common import ValidationStatus
from backend.database.models.reviews import Review
from backend.file_management import retrieval
from backend.file_management.client_service import register_client
from backend.file_management.standard_versions import activate_approved_standard
from backend.file_management.storage import LocalStorage
from backend.file_management.upload import upload_file
from backend.validation.service import validate_file


@pytest.mark.asyncio
async def test_dummy_csv_and_xlsx_uploads_validate_end_to_end(db, tmp_path, monkeypatch):
    client = await register_client(db, "Dummy upload verification", f"D{uuid.uuid4().hex[:12]}")
    storage = LocalStorage(tmp_path)
    monkeypatch.setattr(retrieval, "get_storage", lambda: storage)
    fixtures = Path(__file__).parents[1] / "fixtures" / "dummy_uploads"

    for extension in ("csv", "xlsx"):
        standard_path = fixtures / f"standard.{extension}"
        submission_path = fixtures / f"submission.{extension}"
        standard = await upload_file(
            db, client_id=client.client_id, filename=f"{client.client_prefix}_{standard_path.name}",
            content=BytesIO(standard_path.read_bytes()), file_type="STANDARD",
            uploaded_by=uuid.uuid4(), storage=storage,
        )
        current_standard = await activate_approved_standard(
            db, file_id=standard.file.file_id, client_id=client.client_id,
        )
        assert current_standard.file_id == standard.file.file_id

        submission = await upload_file(
            db, client_id=client.client_id, filename=f"{client.client_prefix}_{submission_path.name}",
            content=BytesIO(submission_path.read_bytes()), file_type="SUBMISSION",
            uploaded_by=uuid.uuid4(), storage=storage,
        )
        result = await validate_file(
            db, file_id=submission.file.file_id, client_id=client.client_id,
        )
        assert result.overall_status == ValidationStatus.PASSED
        assert result.issues == []

        review = await db.scalar(select(Review).where(Review.file_id == submission.file.file_id))
        assert review is not None
        assert review.standard_version_id == current_standard.standard_version_id
        assert review.status == "PENDING_REVIEW"
