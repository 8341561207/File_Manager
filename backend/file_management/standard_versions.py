"""Approved-standard activation and explicit rollback services."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from backend.core.exceptions import StandardNotApprovedError, StandardVersionNotFoundError
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile

def activate_approved_standard(db: Session, *, file_id, client_id, approved_by=None) -> StandardFileVersion:
    """Call only after Member 3 has authorized and recorded approval."""
    try:
        client = db.scalar(select(Client).where(Client.id == client_id).with_for_update())
        file = db.get(File, file_id)
        if client is None or file is None or file.client_id != client_id or file.file_type != "STANDARD":
            raise StandardVersionNotFoundError("Standard file was not found for this client.")
        current = db.get(ClientCurrentStandard, client_id)
        if current and current.standard_version_id:
            current_version = db.get(StandardFileVersion, current.standard_version_id)
            if current_version and current_version.file_id == file_id:
                return current_version
        existing = db.scalar(select(StandardFileVersion).where(StandardFileVersion.file_id == file_id))
        if existing:
            version = existing
        else:
            last = db.scalar(select(func.max(StandardFileVersion.version_no)).where(StandardFileVersion.client_id == client_id)) or 0
            version = StandardFileVersion(client_id=client_id, file_id=file_id, version_no=last + 1,
                                          status="APPROVED", created_by=approved_by)
            db.add(version)
            db.flush()
        if version.status != "APPROVED":
            raise StandardNotApprovedError("Only an approved standard can be activated.")
        if current is None:
            current = ClientCurrentStandard(client_id=client_id, standard_version_id=version.id)
            db.add(current)
        else:
            current.standard_version_id = version.id
        mirror = db.get(CurrentStandardFile, client_id)
        if mirror is None:
            mirror = CurrentStandardFile(client_id=client_id, standard_version_id=version.id, file_id=file_id)
            db.add(mirror)
        else:
            mirror.standard_version_id = version.id
            mirror.file_id = file_id
        db.commit()
        db.refresh(version)
        return version
    except Exception:
        db.rollback()
        raise

def rollback_standard(db: Session, *, client_id, standard_version_id) -> StandardFileVersion:
    """Move both current-standard representations to an exact earlier version."""
    try:
        db.scalar(select(Client).where(Client.id == client_id).with_for_update())
        version = db.scalar(select(StandardFileVersion).where(
            StandardFileVersion.id == standard_version_id,
            StandardFileVersion.client_id == client_id,
        ))
        if version is None:
            raise StandardVersionNotFoundError("Standard version was not found for this client.")
        if version.status != "APPROVED":
            raise StandardNotApprovedError("Only an approved standard can be made current.")
        current = db.get(ClientCurrentStandard, client_id)
        if current is None:
            current = ClientCurrentStandard(client_id=client_id, standard_version_id=version.id)
            db.add(current)
        else:
            current.standard_version_id = version.id
        mirror = db.get(CurrentStandardFile, client_id)
        if mirror is None:
            mirror = CurrentStandardFile(client_id=client_id, standard_version_id=version.id, file_id=version.file_id)
            db.add(mirror)
        else:
            mirror.standard_version_id = version.id
            mirror.file_id = version.file_id
        db.commit()
        return version
    except Exception:
        db.rollback()
        raise
