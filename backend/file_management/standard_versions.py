"""Approved-standard activation and explicit rollback services."""
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.exceptions import (
    StaleFileVersionError,
    StandardNotApprovedError,
    StandardVersionNotFoundError,
)
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.validation_runs import ValidationRun
from backend.contracts.common import ReviewDecisionType

async def activate_approved_standard(
    db: AsyncSession,
    *,
    client_id: UUID,
    file_id: UUID,
    expected_current_file_id: UUID | None,
    expected_current_version_id: UUID | None,
    approval_decision_id: UUID,
) -> StandardFileVersion:
    """Call only after Member 3 has authorized and recorded approval."""
    client = await db.scalar(
        select(Client)
        .where(Client.client_id == client_id)
        .with_for_update()
    )
    if client is None:
        raise StandardVersionNotFoundError(
            "Standard file was not found for this client."
        )

    approval = await db.scalar(
        select(ReviewDecision)
        .join(
            ValidationRun,
            ValidationRun.validation_run_id
            == ReviewDecision.validation_run_id,
        )
        .where(
            ReviewDecision.decision_id == approval_decision_id,
            ReviewDecision.decision == ReviewDecisionType.APPROVED,
            ValidationRun.client_id == client_id,
            ValidationRun.file_id == file_id,
        )
    )
    if approval is None:
        raise StandardNotApprovedError(
            "Approval decision does not reference this approved candidate."
        )

    current = await db.scalar(
        select(ClientCurrentStandard)
        .where(ClientCurrentStandard.client_id == client_id)
        .with_for_update()
    )
    current_file_id = None
    current_version_id = None
    if current is not None:
        current_version_id = current.standard_version_id
        current_version = await db.get(
            StandardFileVersion,
            current.standard_version_id,
        )
        if current_version is not None:
            current_file_id = current_version.file_id

    if (
        current_file_id != expected_current_file_id
        or current_version_id != expected_current_version_id
    ):
        raise StaleFileVersionError(
            "The active standard changed since review began."
        )

    file = await db.get(File, file_id)
    if (
        file is None
        or file.client_id != client_id
        or file.file_type != "STANDARD"
    ):
        raise StandardVersionNotFoundError(
            "Standard file was not found for this client."
        )

    if current is not None:
        current_version = await db.get(
            StandardFileVersion,
            current.standard_version_id,
        )
        if (
            current_version is not None
            and current_version.file_id == file_id
        ):
            return current_version

    existing = await db.scalar(
        select(StandardFileVersion).where(
            StandardFileVersion.file_id == file_id,
            StandardFileVersion.client_id == client_id,
        )
    )
    if existing:
        version = existing
    else:
        last = await db.scalar(
            select(func.max(StandardFileVersion.version_no)).where(
                StandardFileVersion.client_id == client_id
            )
        ) or 0
        version = StandardFileVersion(
            client_id=client_id,
            file_id=file_id,
            version_no=last + 1,
            status="APPROVED",
            created_by=None,
        )
        db.add(version)
        await db.flush()

    if version.status != "APPROVED":
        raise StandardNotApprovedError(
            "Only an approved standard can be activated."
        )

    if current is None:
        current = ClientCurrentStandard(
            client_id=client_id,
            standard_version_id=version.standard_version_id,
        )
        db.add(current)
    else:
        current.standard_version_id = version.standard_version_id

    mirror = await db.get(CurrentStandardFile, client_id)
    if mirror is None:
        mirror = CurrentStandardFile(
            client_id=client_id,
            standard_version_id=version.standard_version_id,
            file_id=file_id,
        )
        db.add(mirror)
    else:
        mirror.standard_version_id = version.standard_version_id
        mirror.file_id = file_id

    await db.flush()
    await db.refresh(version)
    return version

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
        await db.commit()
        return version
    except Exception:
        await db.rollback()
        raise
