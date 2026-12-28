
"""Shared authentication API contracts."""

from uuid import UUID

from backend.contracts.common import SharedContract


class LoginRequest(SharedContract):
    """Credentials submitted during login."""

    email: str
    password: str


class CurrentUserResponse(SharedContract):
    """Basic information about the authenticated user."""

    id: UUID
    username: str
    email: str
    client_id: UUID | None = None


class LoginResponse(SharedContract):
    """JWT token returned after successful login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: CurrentUserResponse
