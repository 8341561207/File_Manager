"""Review queue and append-only approval/rejection workflow."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.roles import RoleName
from backend.audit.audit_service import record_audit_event
from backend.contracts.common import ReviewDecisionType
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.files import File
from backend.database.models.roles import Role
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.user_roles import UserRole
from backend.database.models.validation_runs import ValidationRun
from backend.file_management.standard_versions import activate_approved_standard
from backend.core.exceptions import StaleFileVersionError
from backend.review.decisions import (
    ReviewConflictError,
    ReviewInvalidTransitionError,
    ReviewNotFoundError,
    ReviewReconsiderationNotAllowedError,
)


async def _actor_role(db: AsyncSession, actor_id: UUID) -> str | None:
    role_names = await db.scalars(
        select(Role.role_name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == actor_id)
    )
    for role_name in role_names.all():
        if role_name in RoleName._value2member_map_:
            return role_name
    return None


async def _get_run(db: AsyncSession, validation_run_id: UUID) -> ValidationRun:
    run = await db.scalar(
        select(ValidationRun)
        .where(ValidationRun.validation_run_id == validation_run_id)
        .with_for_update()
    )
    if run is None:
        raise ReviewNotFoundError("ValidationRun was not found.")
    return run


async def _effective_decision(
    db: AsyncSession,
    validation_run_id: UUID,
) -> ReviewDecision | None:
    return await db.scalar(
        select(ReviewDecision)
        .where(ReviewDecision.validation_run_id == validation_run_id)
        .order_by(
            ReviewDecision.decided_at.desc(),
            ReviewDecision.decision_id.desc(),
        )
        .limit(1)
    )


async def _newer_run_exists(db: AsyncSession, run: ValidationRun) -> bool:
    newer = await db.scalar(
        select(ValidationRun.validation_run_id)
        .where(
            ValidationRun.file_id == run.file_id,
            ValidationRun.started_at > run.started_at,
        )
        .limit(1)
    )
    if newer is not None:
        return True
    return await db.scalar(
        select(ValidationRun.validation_run_id)
        .where(
            ValidationRun.file_id == run.file_id,
            ValidationRun.started_at == run.started_at,
            ValidationRun.validation_run_id != run.validation_run_id,
        )
        .limit(1)
    ) is not None


async def _get_reviewable_file(db: AsyncSession, run: ValidationRun) -> File:
    file = await db.scalar(
        select(File)
        .where(File.file_id == run.file_id, File.client_id == run.client_id)
        .with_for_update()
    )
    if file is None:
        raise ReviewNotFoundError("The ValidationRun file was not found.")
    return file


async def _capture_current_standard(
    db: AsyncSession,
    client_id: UUID,
) -> tuple[UUID | None, UUID | None]:
    current = await db.get(ClientCurrentStandard, client_id)
    if current is None:
        return None, None
    version = await db.get(StandardFileVersion, current.standard_version_id)
    if version is None:
        return None, current.standard_version_id
    return version.file_id, current.standard_version_id


async def list_reviewable_items(db: AsyncSession) -> list[ValidationRun]:
    statement = (
        select(ValidationRun)
        .join(File, File.file_id == ValidationRun.file_id)
        .where(
            File.file_status == "PENDING_REVIEW",
            ValidationRun.status.in_(("PASSED", "ISSUES_FOUND")),
        )
        .order_by(ValidationRun.started_at.asc())
    )
    runs = list(await db.scalars(statement))
    eligible: list[ValidationRun] = []
    for run in runs:
        effective = await _effective_decision(db, run.validation_run_id)
        if effective is None or effective.decision != ReviewDecisionType.APPROVED:
            eligible.append(run)
    return eligible


async def get_review_item(db: AsyncSession, validation_run_id: UUID) -> ValidationRun:
    run = await _get_run(db, validation_run_id)
    file = await _get_reviewable_file(db, run)
    if run.status not in ("PASSED", "ISSUES_FOUND"):
        raise ReviewInvalidTransitionError(
            "The ValidationRun is not eligible for review."
        )
    if file.file_status != "PENDING_REVIEW":
        raise ReviewInvalidTransitionError("The file is not pending review.")
    return run


async def get_decision_history(
    db: AsyncSession,
    validation_run_id: UUID,
) -> list[ReviewDecision]:
    await _get_run(db, validation_run_id)
    result = await db.scalars(
        select(ReviewDecision)
        .where(ReviewDecision.validation_run_id == validation_run_id)
        .order_by(ReviewDecision.decided_at.asc(), ReviewDecision.decision_id.asc())
    )
    return list(result.all())


async def get_effective_decision(
    db: AsyncSession,
    validation_run_id: UUID,
) -> ReviewDecision | None:
    await _get_run(db, validation_run_id)
    return await _effective_decision(db, validation_run_id)


async def reject_validation_run(
    db: AsyncSession,
    *,
    validation_run_id: UUID,
    reviewer,
    reason: str | None,
) -> ReviewDecision:
    if reason is None or not reason.strip():
        raise ReviewInvalidTransitionError("A rejection reason is required.")

    run = await _get_run(db, validation_run_id)
    if run.status not in ("PASSED", "ISSUES_FOUND"):
        raise ReviewInvalidTransitionError(
            "The ValidationRun is not eligible for review."
        )
    file = await _get_reviewable_file(db, run)
    if file.file_status != "PENDING_REVIEW":
        raise ReviewInvalidTransitionError("The file is not pending review.")

    effective = await _effective_decision(db, validation_run_id)
    if effective is not None:
        if (
            effective.decision == ReviewDecisionType.REJECTED
            and effective.reviewer_id == reviewer.id
        ):
            return effective
        raise ReviewConflictError(
            "A conflicting or subsequent decision already exists."
        )

    decision = ReviewDecision(
        validation_run_id=run.validation_run_id,
        reviewer_id=reviewer.id,
        decision=ReviewDecisionType.REJECTED,
        reason=reason.strip(),
    )
    db.add(decision)
    await db.flush()
    file.file_status = "REJECTED"
    role = await _actor_role(db, reviewer.id)
    await record_audit_event(
        db,
        actor_id=reviewer.id,
        actor_role=role,
        action="review.rejected",
        entity_type="validation_run",
        entity_id=run.validation_run_id,
        client_id=run.client_id,
        review_decision_id=decision.decision_id,
        details={
            "file_id": str(run.file_id),
            "standard_version_id": str(run.standard_version_id),
            "outcome": "rejected",
        },
    )
    await db.commit()
    return decision


async def approve_validation_run(
    db: AsyncSession,
    *,
    validation_run_id: UUID,
    reviewer,
    reason: str | None = None,
    allow_reconsidered: bool = False,
) -> tuple[ReviewDecision, StandardFileVersion]:
    run = await _get_run(db, validation_run_id)
    if run.status not in ("PASSED", "ISSUES_FOUND"):
        raise ReviewInvalidTransitionError(
            "The ValidationRun is not eligible for review."
        )
    file = await _get_reviewable_file(db, run)
    if file.file_status != "PENDING_REVIEW":
        raise ReviewInvalidTransitionError("The file is not pending review.")

    effective = await _effective_decision(db, validation_run_id)
    if effective is not None:
        if effective.decision == ReviewDecisionType.APPROVED:
            expected_file_id, expected_version_id = (
                await _capture_current_standard(db, run.client_id)
            )
            role = await _actor_role(db, reviewer.id)
            try:
                async with db.begin_nested():
                    version = await activate_approved_standard(
                        db,
                        client_id=run.client_id,
                        file_id=run.file_id,
                        expected_current_file_id=expected_file_id,
                        expected_current_version_id=expected_version_id,
                        approval_decision_id=effective.decision_id,
                    )
            except StaleFileVersionError as exc:
                await record_audit_event(
                    db,
                    actor_id=reviewer.id,
                    actor_role=role,
                    action="review.activation_failed",
                    entity_type="validation_run",
                    entity_id=run.validation_run_id,
                    client_id=run.client_id,
                    review_decision_id=effective.decision_id,
                    details={
                        "file_id": str(run.file_id),
                        "error_code": "STALE_FILE_VERSION",
                    },
                )
                await db.commit()
                raise ReviewConflictError(
                    "The active standard changed since review began."
                ) from exc
            except Exception as exc:
                await record_audit_event(
                    db,
                    actor_id=reviewer.id,
                    actor_role=role,
                    action="review.activation_failed",
                    entity_type="validation_run",
                    entity_id=run.validation_run_id,
                    client_id=run.client_id,
                    review_decision_id=effective.decision_id,
                    details={
                        "file_id": str(run.file_id),
                        "error_code": "ACTIVATION_FAILED",
                    },
                )
                await db.commit()
                raise ReviewConflictError(
                    "Activation failed unexpectedly."
                ) from exc

            file.file_status = "APPROVED"
            await record_audit_event(
                db,
                actor_id=reviewer.id,
                actor_role=role,
                action="review.activation_succeeded",
                entity_type="validation_run",
                entity_id=run.validation_run_id,
                client_id=run.client_id,
                review_decision_id=effective.decision_id,
                activation_version_id=version.standard_version_id,
                details={
                    "file_id": str(run.file_id),
                    "activated_standard_version_id": str(
                        version.standard_version_id
                    ),
                },
            )
            await db.commit()
            return effective, version
        if not allow_reconsidered:
            raise ReviewConflictError(
                "A rejection must be reconsidered before approval."
            )

    expected_file_id, expected_version_id = await _capture_current_standard(
        db,
        run.client_id,
    )
    decision = ReviewDecision(
        validation_run_id=run.validation_run_id,
        reviewer_id=reviewer.id,
        decision=ReviewDecisionType.APPROVED,
        reason=reason.strip() if reason and reason.strip() else None,
    )
    db.add(decision)
    await db.flush()
    role = await _actor_role(db, reviewer.id)
    await record_audit_event(
        db,
        actor_id=reviewer.id,
        actor_role=role,
        action="review.approved",
        entity_type="validation_run",
        entity_id=run.validation_run_id,
        client_id=run.client_id,
        review_decision_id=decision.decision_id,
        details={
            "file_id": str(run.file_id),
            "standard_version_id": str(run.standard_version_id),
            "expected_current_file_id": (
                str(expected_file_id) if expected_file_id else None
            ),
            "expected_current_version_id": (
                str(expected_version_id) if expected_version_id else None
            ),
            "activation_outcome": "attempted",
        },
    )

    try:
        async with db.begin_nested():
            version = await activate_approved_standard(
                db,
                client_id=run.client_id,
                file_id=run.file_id,
                expected_current_file_id=expected_file_id,
                expected_current_version_id=expected_version_id,
                approval_decision_id=decision.decision_id,
            )
    except Exception as exc:
        await record_audit_event(
            db,
            actor_id=reviewer.id,
            actor_role=role,
            action="review.activation_failed",
            entity_type="validation_run",
            entity_id=run.validation_run_id,
            client_id=run.client_id,
            details={
                "file_id": str(run.file_id),
                "error_code": (
                    "STALE_FILE_VERSION"
                    if isinstance(exc, StaleFileVersionError)
                    else "ACTIVATION_FAILED"
                ),
            },
        )
        await db.commit()
        if isinstance(exc, StaleFileVersionError):
            raise ReviewConflictError(
                "The active standard changed since review began."
            ) from exc
        if isinstance(exc, ReviewConflictError):
            raise
        raise ReviewConflictError(
            "Activation failed unexpectedly."
        ) from exc

    file.file_status = "APPROVED"
    await record_audit_event(
        db,
        actor_id=reviewer.id,
        actor_role=role,
        action="review.activation_succeeded",
        entity_type="validation_run",
        entity_id=run.validation_run_id,
        client_id=run.client_id,
        review_decision_id=decision.decision_id,
        activation_version_id=version.standard_version_id,
        details={
            "file_id": str(run.file_id),
            "activated_standard_version_id": str(version.standard_version_id),
        },
    )
    await db.commit()
    return decision, version


async def reconsider_validation_run(
    db: AsyncSession,
    *,
    validation_run_id: UUID,
    reviewer,
    decision_type: ReviewDecisionType,
    reason: str | None = None,
) -> tuple[ReviewDecision, StandardFileVersion | None]:
    if decision_type == ReviewDecisionType.REJECTED and (
        reason is None or not reason.strip()
    ):
        raise ReviewInvalidTransitionError("A rejection reason is required.")

    run = await _get_run(db, validation_run_id)
    if run.status not in ("PASSED", "ISSUES_FOUND"):
        raise ReviewInvalidTransitionError(
            "The ValidationRun is not eligible for reconsideration."
        )
    file = await _get_reviewable_file(db, run)
    effective = await _effective_decision(db, validation_run_id)
    if (
        effective is None
        or effective.decision != ReviewDecisionType.REJECTED
        or file.file_status != "REJECTED"
        or await _newer_run_exists(db, run)
    ):
        raise ReviewReconsiderationNotAllowedError(
            "This rejected ValidationRun is not eligible for reconsideration."
        )

    if decision_type == ReviewDecisionType.REJECTED:
        decision = ReviewDecision(
            validation_run_id=run.validation_run_id,
            reviewer_id=reviewer.id,
            decision=ReviewDecisionType.REJECTED,
            reason=reason.strip(),
        )
        db.add(decision)
        await db.flush()
        role = await _actor_role(db, reviewer.id)
        await record_audit_event(
            db,
            actor_id=reviewer.id,
            actor_role=role,
            action="review.reconsideration_rejected",
            entity_type="validation_run",
            entity_id=run.validation_run_id,
            client_id=run.client_id,
            review_decision_id=decision.decision_id,
            details={"file_id": str(run.file_id), "outcome": "reconsidered_rejected"},
        )
        await db.commit()
        return decision, None

    file.file_status = "PENDING_REVIEW"
    await db.flush()
    return await approve_validation_run(
        db,
        validation_run_id=validation_run_id,
        reviewer=reviewer,
        reason=reason,
        allow_reconsidered=True,
    )
