from io import BytesIO
import hashlib
from unittest.mock import AsyncMock, MagicMock
import pytest
from backend.core.exceptions import FileSizeExceededError, InvalidFileContentError, UnsupportedFileError
from backend.file_management.duplicate import find_duplicate
from backend.file_management.upload import extract_records, hash_and_validate, upload_file

def test_hash_validate_csv_and_extract_utf8_bom_unicode():
    data = "Name,City\nRavi,दिल्ली\n".encode("utf-8-sig")
    digest, size, fmt = hash_and_validate(BytesIO(data), "ACME_data.csv")
    assert digest == hashlib.sha256(data).hexdigest()
    assert size == len(data) and fmt == "CSV"
    rows = extract_records(BytesIO(data), fmt)
    assert rows[0].values == {"Name": "Ravi", "City": "दिल्ली"}

def test_rejects_extension_content_and_size():
    with pytest.raises(UnsupportedFileError): hash_and_validate(BytesIO(b"x"), "file.txt")
    with pytest.raises(InvalidFileContentError): hash_and_validate(BytesIO(b"not a workbook"), "file.xlsx")
    with pytest.raises(FileSizeExceededError): hash_and_validate(BytesIO(b"too large"), "file.csv", max_size=2)

@pytest.mark.asyncio
async def test_upload_rejects_overlong_filename_before_storage():
    with pytest.raises(ValueError, match="1 to 255 characters"):
        await upload_file(None, client_id="client", filename="x" * 256, content=BytesIO(b"Name\nRavi\n"),
                          file_type="SUBMISSION", uploaded_by="user")

def test_xlsx_extract_keeps_sheet_names_and_missing_values(tmp_path):
    pd = pytest.importorskip("pandas")
    path = tmp_path / "sheets.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame({"Name": ["Ravi"], "Count": [None]}).to_excel(writer, sheet_name="People", index=False)
        pd.DataFrame({"Dept": ["Sales"]}).to_excel(writer, sheet_name="Teams", index=False)
    with path.open("rb") as f:
        rows = extract_records(f, "XLSX")
    assert rows[0].values["_sheet_name"] == "People"
    assert rows[0].values["Count"] is None
    assert rows[1].values["_sheet_name"] == "Teams"


@pytest.mark.asyncio
async def test_find_duplicate_excludes_deleted_rejected_and_failed_files():
    db = AsyncMock()
    scalars_result = MagicMock()
    scalars_result.first.return_value = None
    db.scalars.return_value = scalars_result

    result = await find_duplicate(db, "abc123", client_id="client-1")

    assert result is None
    query_sql = str(db.scalars.call_args.args[0])
    assert "NOT IN" in query_sql
    compiled_params = db.scalars.call_args.args[0].compile().params
    excluded = next(v for v in compiled_params.values() if isinstance(v, (list, tuple, set)))
    assert set(excluded) == {"DELETED", "REJECTED", "FAILED"}
