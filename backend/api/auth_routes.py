
"""Authentication API routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.authentication import get_current_user
from backend.contracts.auth_contracts import (
    LoginRequest,
    LoginResponse,
    CurrentUserResponse,
)
from backend.core.config import settings
from backend.core.security import verify_password, create_access_token
from backend.database.models.users import User
from backend.database.session import get_db

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.get("/me", response_model=CurrentUserResponse)
async def current_user(user: User = Depends(get_current_user)):
    return CurrentUserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        client_id=user.client_id,
    )


@router.post("/login", response_model=LoginResponse)
async def login(
    credentials: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate a user and return a JWT access token."""

    email = credentials.email.strip().casefold()
    statement = select(User).where(func.lower(func.trim(User.email)) == email)
    user = await db.scalar(statement)

    # Use the same error for unknown email and incorrect password.
    if user is None or not verify_password(
        credentials.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive",
        )

    token = create_access_token(user.id)

    return LoginResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=CurrentUserResponse(
            id=user.id,
            username=user.username,
            email=user.email,
            client_id=user.client_id,
        ),
    )
