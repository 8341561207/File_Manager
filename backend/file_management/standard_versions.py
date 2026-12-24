"""Approved-standard activation and explicit rollback services."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.exceptions import StandardNotApprovedError, StandardVersionNotFoundError
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion

async def activate_approved_standard(db: AsyncSession, *, file_id, client_id, approved_by=None) -> StandardFileVersion:
    """Call only after Member 3 has authorized and recorded approval."""
    try:
        client = await db.scalar(select(Client).where(Client.client_id == client_id).with_for_update())
        file = await db.get(File, file_id)
        if client is None or file is None or file.client_id != client_id or file.file_type != "STANDARD":
            raise StandardVersionNotFoundError("Standard file was not found for this client.")
        current = await db.get(ClientCurrentStandard, client_id)
        if current and current.standard_version_id:
            current_version = await db.get(StandardFileVersion, current.standard_version_id)
            if current_version and current_version.file_id == file_id:
                return current_version
        existing = await db.scalar(select(StandardFileVersion).where(StandardFileVersion.file_id == file_id))
        if existing:
            version = existing
        else:
            last = await db.scalar(select(func.max(StandardFileVersion.version_no)).where(StandardFileVersion.client_id == client_id)) or 0
            version = StandardFileVersion(client_id=client_id, file_id=file_id, version_no=last + 1,
                                          status="APPROVED", created_by=approved_by)
            db.add(version)
            await db.flush()
        if version.status != "APPROVED":
            raise StandardNotApprovedError("Only an approved standard can be activated.")
        if current is None:
            current = ClientCurrentStandard(client_id=client_id, standard_version_id=version.standard_version_id)
            db.add(current)
        else:
            current.standard_version_id = version.standard_version_id
        mirror = await db.get(CurrentStandardFile, client_id)
        if mirror is None:
            mirror = CurrentStandardFile(client_id=client_id, standard_version_id=version.standard_version_id, file_id=file_id)
            db.add(mirror)
        else:
            mirror.standard_version_id = version.standard_version_id
            mirror.file_id = file_id
        logical_version = await db.scalar(select(LogicalFileVersion).join(
            LogicalFile, LogicalFile.logical_file_id == LogicalFileVersion.logical_file_id
        ).where(LogicalFileVersion.file_id == file_id, LogicalFile.client_id == client_id).with_for_update())
        if logical_version is not None:
            logical = await db.scalar(select(LogicalFile).where(
                LogicalFile.logical_file_id == logical_version.logical_file_id
            ).with_for_update())
            if logical is not None and logical.current_file_id != file_id:
                if logical.current_file_id is not None:
                    previous = await db.scalar(select(LogicalFileVersion).where(
                        LogicalFileVersion.logical_file_id == logical.logical_file_id,
                        LogicalFileVersion.file_id == logical.current_file_id,
                    ).with_for_update())
                    if previous is not None:
                        previous.status = "SUPERSEDED"
                logical.current_file_id = file_id
                logical_version.status = "ACTIVE"
        await db.commit()
        await db.refresh(version)
        return version
    except Exception:
        await db.rollback()
        raise

async def rollback_standard(db: AsyncSession, *, client_id, standard_version_id) -> StandardFileVersion:
    """Move both current-standard representations to an exact earlier version."""
    try:
        await db.scalar(select(Client).where(Client.client_id == client_id).with_for_update())
        version = await db.scalar(select(StandardFileVersion).where(
            StandardFileVersion.standard_version_id == standard_version_id,
            StandardFileVersion.client_id == client_id,
        ))
        if version is None:
            raise StandardVersionNotFoundError("Standard version was not found for this client.")
        if version.status != "APPROVED":
            raise StandardNotApprovedError("Only an approved standard can be made current.")
        current = await db.get(ClientCurrentStandard, client_id)
        if current is None:
            current = ClientCurrentStandard(client_id=client_id, standard_version_id=version.standard_version_id)
            db.add(current)
        else:
            current.standard_version_id = version.standard_version_id
        mirror = await db.get(CurrentStandardFile, client_id)
        if mirror is None:
            mirror = CurrentStandardFile(client_id=client_id, standard_version_id=version.standard_version_id, file_id=version.file_id)
            db.add(mirror)
        else:
            mirror.standard_version_id = version.standard_version_id
            mirror.file_id = version.file_id
        logical_version = await db.scalar(select(LogicalFileVersion).join(
            LogicalFile, LogicalFile.logical_file_id == LogicalFileVersion.logical_file_id
        ).where(LogicalFileVersion.file_id == version.file_id, LogicalFile.client_id == client_id).with_for_update())
        if logical_version is not None:
            logical = await db.scalar(select(LogicalFile).where(
                LogicalFile.logical_file_id == logical_version.logical_file_id
            ).with_for_update())
            if logical is not None:
                if logical.current_file_id is not None and logical.current_file_id != version.file_id:
                    previous = await db.scalar(select(LogicalFileVersion).where(
                        LogicalFileVersion.logical_file_id == logical.logical_file_id,
                        LogicalFileVersion.file_id == logical.current_file_id,
                    ).with_for_update())
                    if previous is not None:
                        previous.status = "SUPERSEDED"
                logical.current_file_id = version.file_id
                logical_version.status = "ACTIVE"
        await db.commit()
        return version
    except Exception:
        await db.rollback()
        raise
