"""File validation, extraction helpers, and compensating upload workflow."""
from __future__ import annotations
import asyncio
import csv
import hashlib
import io
import json
import logging
import hashlib as _hashlib
import uuid
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import PurePath
from typing import Any, BinaryIO
import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, text
from backend.core.config import settings
from backend.core.exceptions import DuplicateFileError, FileSizeExceededError, InvalidFileContentError, StorageError, UnsupportedFileError
from backend.database.models.clients import Client
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.files import File
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.file_management.duplicate import find_duplicate
from backend.file_management.storage import ObjectStorage, get_storage

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class ExtractedRecord:
    sheet_name: str | None
    values: dict[str, Any]

@dataclass(frozen=True)
class UploadOutcome:
    file: File
    duplicate: File | None
    same_name_different_content: bool = False

def hash_and_validate(content: BinaryIO, filename: str, max_size: int | None = None) -> tuple[str, int, str]:
    extension = PurePath(filename).suffix.lower()
    if extension not in {".csv", ".xlsx"}:
        raise UnsupportedFileError("Only CSV and XLSX files are supported.")
    limit = max_size if max_size is not None else settings.max_upload_size_mb * 1024 * 1024
    hasher, size, first = hashlib.sha256(), 0, b""
    content.seek(0)
    while chunk := content.read(1024 * 1024):
        if not first:
            first = chunk[:8192]
        size += len(chunk)
        if size > limit:
            content.seek(0)
            raise FileSizeExceededError("Upload exceeds the configured size limit.")
        hasher.update(chunk)
    content.seek(0)
    if extension == ".xlsx":
        try:
            with zipfile.ZipFile(content) as archive:
                if "[Content_Types].xml" not in archive.namelist() or "xl/workbook.xml" not in archive.namelist():
                    raise InvalidFileContentError("File content is not a valid XLSX workbook.")
        except (zipfile.BadZipFile, OSError) as exc:
            raise InvalidFileContentError("File content is not a valid XLSX workbook.") from exc
        finally:
            content.seek(0)
    else:
        if size == 0:
            raise InvalidFileContentError("CSV file is empty.")
        try:
            first.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                first.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise InvalidFileContentError("CSV encoding is not supported.") from exc
        if b"\x00" in first:
            raise InvalidFileContentError("CSV content contains invalid binary data.")
    return hasher.hexdigest(), size, extension[1:].upper()

def _json_value(value: Any) -> Any:
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and (pd.isna(value) or value in (float("inf"), float("-inf"))):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if pd.isna(value):
        return None
    return str(value)

def extract_records(content: BinaryIO, file_format: str) -> list[ExtractedRecord]:
    """Extract basic rows while preserving worksheet identity; no schema validation."""
    content.seek(0)
    frames: list[tuple[str | None, pd.DataFrame]] = []
    try:
        if file_format.upper() == "CSV":
            raw = content.read()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
            if not rows or not rows[0]:
                return []
            frames = [(None, pd.DataFrame(rows[1:], columns=rows[0]))]
        elif file_format.upper() == "XLSX":
            workbook = pd.ExcelFile(content, engine="openpyxl")
            frames = [(name, pd.read_excel(workbook, sheet_name=name, dtype=object)) for name in workbook.sheet_names]
        else:
            raise UnsupportedFileError("Only CSV and XLSX files are supported.")
    except (UnicodeError, csv.Error, ValueError, OSError, zipfile.BadZipFile) as exc:
        raise InvalidFileContentError("File could not be parsed.") from exc
    finally:
        content.seek(0)
    records = []
    for sheet, frame in frames:
        for raw in frame.to_dict(orient="records"):
            values = {str(key): _json_value(value) for key, value in raw.items()}
            if sheet is not None:
                values["_sheet_name"] = sheet
            records.append(ExtractedRecord(sheet, values))
    json.dumps([r.values for r in records], ensure_ascii=False, allow_nan=False)
    return records

async def upload_file(db: AsyncSession, *, client_id, filename: str, content: BinaryIO, file_type: str,
                      uploaded_by: uuid.UUID, storage: ObjectStorage | None = None,
                      reject_duplicate: bool = False) -> UploadOutcome:
    if uploaded_by is None:
        raise ValueError("uploaded_by is required by the shared file contract.")
    if file_type not in {"STANDARD", "SUBMISSION"}:
        raise ValueError("file_type must be STANDARD or SUBMISSION.")
    if not filename or len(filename) > 255:
        raise ValueError("filename must contain 1 to 255 characters.")
    client = await db.scalar(select(Client).where(
        Client.client_id == client_id, Client.is_active.is_(True),
    ))
    if client is None:
        raise ValueError("Client was not found or is inactive.")
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = PurePath(basename).stem
    required_prefix = f"{client.client_prefix}_"
    if not stem.casefold().startswith(required_prefix.casefold()) or len(stem) <= len(required_prefix):
        raise ValueError(
            f"Filename must start with the registered client prefix '{required_prefix}'."
        )
    digest, size, fmt = await asyncio.to_thread(hash_and_validate, content, filename)
    lock_digest = _hashlib.blake2b(f"duplicate:{client_id}:{digest}".encode(), digest_size=8).digest()
    lock_key = int.from_bytes(lock_digest, byteorder="big", signed=True)
    await db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})

    identity_bytes = _hashlib.blake2b(f"identity:{client_id}:{filename}".encode(), digest_size=8).digest()
    identity_lock_key = int.from_bytes(identity_bytes, byteorder="big", signed=True)
    await db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": identity_lock_key})

    current_standard_name = await db.scalar(select(File.filename).join(
        CurrentStandardFile, CurrentStandardFile.file_id == File.file_id,
    ).where(CurrentStandardFile.client_id == client_id))
    if current_standard_name is None:
        # A first standard may be uploaded before Admin activates it. Keep its
        # filename as the standard identity while it is pending.
        current_standard_name = await db.scalar(select(File.filename).where(
            File.client_id == client_id,
            File.file_type == "STANDARD",
            File.file_status != "DELETED",
        ).order_by(File.created_at.desc()).limit(1))

    existing_name = await db.scalar(select(File).where(
        File.client_id == client_id,
        File.filename == filename,
        File.file_status != "DELETED",
    ).order_by(File.created_at.desc()).limit(1))
    same_name_different_content = existing_name is not None
    if current_standard_name == filename and file_type != "STANDARD":
        await db.rollback()
        raise ValueError(
            f"'{filename}' is the registered Standard filename. Select Standard to upload a new Standard version."
        )
    if file_type == "STANDARD" and current_standard_name is not None and filename != current_standard_name:
        await db.rollback()
        raise ValueError(
            f"To upload a Standard version, use the existing Standard filename '{current_standard_name}'. "
            f"If '{filename}' is a client submission, select Submission."
        )
    if existing_name is not None:
        if existing_name.file_type != file_type:
            await db.rollback()
            raise ValueError(
                f"'{filename}' is already registered as {existing_name.file_type.title()}. "
                f"Select {existing_name.file_type.title()} to upload another version."
            )
        if existing_name.file_hash == digest:
            await db.rollback()
            raise DuplicateFileError(
                "A file with this name and identical contents already exists for this client."
            )

    duplicate = await find_duplicate(db, digest, client_id=client_id)
    if duplicate:
        if reject_duplicate:
            await db.rollback()
            raise DuplicateFileError("This file already exists. No need to duplicate the data.")
        await db.commit()
        await db.refresh(duplicate)
        return UploadOutcome(duplicate, duplicate)

    logical = await db.scalar(select(LogicalFile).where(
        LogicalFile.client_id == client_id,
        LogicalFile.file_type == file_type,
        LogicalFile.filename == filename,
    ).with_for_update())
    if logical is None:
        logical = LogicalFile(client_id=client_id, file_type=file_type, filename=filename)
        db.add(logical)
        await db.flush()
    version_no = (await db.scalar(select(func.max(LogicalFileVersion.version_no)).where(
        LogicalFileVersion.logical_file_id == logical.logical_file_id,
    )) or 0) + 1

    storage = storage or get_storage()
    file_id = uuid.uuid4()
    key = f"clients/{client_id}/{file_id.hex}.{fmt.lower()}"
    content.seek(0)
    stored = False
    try:
        await asyncio.to_thread(storage.upload, key, content,
                                "text/csv" if fmt == "CSV" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        stored = True
        record = File(file_id=file_id, client_id=client_id, filename=filename, file_hash=digest,
                      file_format=fmt, storage_key=key, file_type=file_type, file_size=size,
                      uploaded_by=uploaded_by, file_status="UPLOADED")
        db.add(record)
        await db.flush()
        db.add(LogicalFileVersion(logical_file_id=logical.logical_file_id, file_id=file_id,
                                  version_no=version_no, status="PENDING"))
        await db.commit()
    except Exception:
        await db.rollback()
        if stored:
            try:
                await asyncio.to_thread(storage.delete, key)
            except Exception:
                logger.exception("Could not remove orphaned object after file metadata persistence failure; file_id=%s", file_id)
        raise
    return UploadOutcome(record, duplicate, same_name_different_content)
