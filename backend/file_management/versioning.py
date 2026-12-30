"""Logical file version lookups and approved activation."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import (
    FileVersionNotEligibleError,
    FileVersionNotFoundError,
    StaleFileVersionError,
)
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.reviews import Review


async def get_current_file_version(db: AsyncSession, *, client_id, filename: str, file_type: str) -> LogicalFileVersion | None:
    logical = await db.scalar(select(LogicalFile).where(
        LogicalFile.client_id == client_id,
        LogicalFile.filename == filename,
        LogicalFile.file_type == file_type,
    ))
    if logical is None or logical.current_file_id is None:
        return None
    return await db.scalar(select(LogicalFileVersion).where(
        LogicalFileVersion.logical_file_id == logical.logical_file_id,
        LogicalFileVersion.file_id == logical.current_file_id,
        LogicalFileVersion.status == "ACTIVE",
    ))


async def get_file_version(db: AsyncSession, *, client_id, file_id) -> LogicalFileVersion:
    version = await db.scalar(select(LogicalFileVersion).join(
        LogicalFile, LogicalFile.logical_file_id == LogicalFileVersion.logical_file_id
    ).where(LogicalFileVersion.file_id == file_id, LogicalFile.client_id == client_id))
    if version is None:
        raise FileVersionNotFoundError("File version was not found for this client.")
    return version


async def activate_approved_file_version(
    db: AsyncSession,
    *,
    client_id,
    candidate_file_id,
    expected_current_file_id,
    approval_decision_id,
) -> LogicalFileVersion:
    """Activate an approved candidate in the caller's transaction.

    This function flushes but does not commit. The review service owns the
    transaction so version state, the current pointer, and review status can
    be committed together. Repeating a successful call is safe.
    """
    decision = await db.scalar(select(ReviewDecision).where(
        ReviewDecision.decision_id == approval_decision_id,
        ReviewDecision.decision == "APPROVED",
    ))
    if decision is None:
        raise FileVersionNotEligibleError("An approved review decision is required.")
    review = await db.scalar(select(Review).where(
        Review.review_id == decision.review_id,
        Review.client_id == client_id,
        Review.file_id == candidate_file_id,
    ))
    if review is None:
        raise FileVersionNotEligibleError("The approval does not match this candidate file.")
    if review.status not in {"APPROVED_PENDING_ACTIVATION", "ACTIVATION_FAILED", "ACTIVATED"}:
        raise FileVersionNotEligibleError("The review is not approved for activation.")

    logical = await db.scalar(select(LogicalFile).join(
        LogicalFileVersion, LogicalFileVersion.logical_file_id == LogicalFile.logical_file_id
    ).where(
        LogicalFileVersion.file_id == candidate_file_id,
        LogicalFile.client_id == client_id,
    ).with_for_update(of=LogicalFile))
    if logical is None:
        raise FileVersionNotFoundError("Candidate file version was not found for this client.")

    candidate = await db.scalar(select(LogicalFileVersion).where(
        LogicalFileVersion.logical_file_id == logical.logical_file_id,
        LogicalFileVersion.file_id == candidate_file_id,
    ).with_for_update())
    if candidate is None:
        raise FileVersionNotFoundError("Candidate file version was not found.")
    if logical.current_file_id == candidate_file_id and candidate.status == "ACTIVE":
        return candidate
    if logical.current_file_id != expected_current_file_id:
        raise StaleFileVersionError("The current file version changed after this candidate was reviewed.")
    if review.expected_current_file_id != expected_current_file_id:
        raise FileVersionNotEligibleError("The supplied expected version does not match the review snapshot.")
    if candidate.status != "PENDING":
        raise FileVersionNotEligibleError("Only a pending candidate can be activated.")

    if logical.current_file_id is not None:
        previous = await db.scalar(select(LogicalFileVersion).where(
            LogicalFileVersion.logical_file_id == logical.logical_file_id,
            LogicalFileVersion.file_id == logical.current_file_id,
        ).with_for_update())
        if previous is not None:
            previous.status = "SUPERSEDED"
    candidate.status = "ACTIVE"
    logical.current_file_id = candidate_file_id
    await db.flush()
    return candidate


async def reject_file_version(db: AsyncSession, *, client_id, file_id) -> LogicalFileVersion:
    version = await get_file_version(db, client_id=client_id, file_id=file_id)
    if version.status != "PENDING":
        raise FileVersionNotEligibleError("Only a pending candidate can be rejected.")
    version.status = "REJECTED"
    await db.flush()
    return version
