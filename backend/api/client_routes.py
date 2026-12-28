"""Client registration and directory endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.authentication import get_current_user
from backend.access_control.permissions import require_permission
from backend.access_control.roles import RoleName
from backend.contracts.common import SharedContract
from backend.database.models.clients import Client
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.session import get_db
from backend.file_management.client_service import register_client
from backend.core.exceptions import DuplicateClientError, InvalidClientPrefixError


router = APIRouter(prefix="/clients", tags=["clients"])


class ClientCreate(SharedContract):
    client_name: str = Field(min_length=1, max_length=150)
    client_prefix: str = Field(min_length=1, max_length=30)


class ClientResponse(SharedContract):
    client_id: UUID
    client_name: str
    client_prefix: str
    is_active: bool


@router.get("", response_model=list[ClientResponse])
async def list_clients(db: AsyncSession = Depends(get_db), _user=Depends(require_permission("clients:read_all"))):
    rows = (await db.scalars(select(Client).where(Client.is_active.is_(True)).order_by(Client.client_name))).all()
    return rows


@router.get("/mine", response_model=list[ClientResponse])
async def list_assigned_client(
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    roles = (await db.scalars(
        select(Role.role_name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id)
    )).all()
    if RoleName.CLIENT.value not in roles or user.client_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client access is not allowed.")
    client = await db.scalar(select(Client).where(
        Client.client_id == user.client_id,
        Client.is_active.is_(True),
    ))
    return [client] if client is not None else []


@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
async def create_client(payload: ClientCreate, db: AsyncSession = Depends(get_db), _user=Depends(require_permission("clients:edit"))):
    try:
        client = await register_client(db, payload.client_name, payload.client_prefix)
        await db.commit()
        await db.refresh(client)
        return client
    except (DuplicateClientError, InvalidClientPrefixError) as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
