"""Client ownership scope helpers for authenticated routes."""

from uuid import UUID

from fastapi import HTTPException, status

from backend.database.models.users import User


def resolve_client_scope(
    current_user: User,
    requested_client_id: UUID | None = None,
) -> UUID:
    """Return the authenticated client's ID, rejecting caller-supplied mismatches.

    This checks ownership scope only. Callers must separately enforce the
    permission required for the requested action.
    """
    owner_client_id = current_user.client_id
    if owner_client_id is None or (
        requested_client_id is not None
        and requested_client_id != owner_client_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized for this client.",
        )

    return owner_client_id
