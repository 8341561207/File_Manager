"""Administrator-only user creation and directory endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.permissions import require_permission
from backend.audit.audit_service import record_audit_event
from backend.core.security import hash_password
from backend.database.models.clients import Client
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.models.users import User
from backend.database.session import get_db

router = APIRouter(prefix="/users", tags=["user administration"])


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["ADMIN", "REVIEWER", "VIEWER", "CLIENT"]
    client_id: UUID | None = None


class UserRoleUpdate(BaseModel):
    role: Literal["ADMIN", "REVIEWER", "VIEWER"]


class UserStatusUpdate(BaseModel):
    is_active: bool


class UserAdminItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    email: str
    client_id: UUID | None = None
    roles: list[str]
    is_active: bool
    created_at: datetime


@router.get("", response_model=list[UserAdminItem])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_permission("users:manage")),
):
    rows = (await db.execute(
        select(User, Role.role_name)
        .outerjoin(UserRole, UserRole.user_id == User.id)
        .outerjoin(Role, Role.id == UserRole.role_id)
        .order_by(User.created_at.desc(), User.username)
    )).all()
    users: dict[UUID, UserAdminItem] = {}
    for user, role_name in rows:
        item = users.get(user.id)
        if item is None:
            item = UserAdminItem(
                id=user.id,
                username=user.username,
                email=user.email,
                client_id=user.client_id,
                roles=[],
                is_active=user.is_active,
                created_at=user.created_at,
            )
            users[user.id] = item
        if role_name is not None:
            item.roles.append(role_name)
    return list(users.values())


@router.post("", response_model=UserAdminItem, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("users:manage")),
):
    username = payload.username.strip()
    email = payload.email.strip().casefold()
    if not username:
        raise HTTPException(status_code=422, detail="Username cannot be blank.")
    if payload.role == "CLIENT":
        if payload.client_id is None:
            raise HTTPException(status_code=422, detail="A client account must be assigned to a client.")
        client = await db.scalar(select(Client).where(
            Client.client_id == payload.client_id,
            Client.is_active.is_(True),
        ))
        if client is None:
            raise HTTPException(status_code=404, detail="Client was not found or is inactive.")
    elif payload.client_id is not None:
        raise HTTPException(status_code=422, detail="Only CLIENT accounts can be assigned to a client.")
    existing_username = await db.scalar(select(User.id).where(
        func.lower(func.trim(User.username)) == username.casefold(),
    ))
    if existing_username is not None:
        raise HTTPException(status_code=409, detail="A user with this username already exists.")
    existing = await db.scalar(select(User.id).where(
        func.lower(func.trim(User.email)) == email,
    ))
    if existing is not None:
        raise HTTPException(status_code=409, detail="A user with this email already exists.")
    role = await db.scalar(select(Role).where(Role.role_name == payload.role))
    if role is None:
        raise HTTPException(status_code=503, detail="Role seed data is missing. Apply the current database migrations.")

    user = User(
        id=uuid4(),
        username=username,
        email=email,
        password_hash=hash_password(payload.password),
        client_id=payload.client_id,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
        db.add(UserRole(user_id=user.id, role_id=role.id))
        await db.flush()
        await record_audit_event(
            db,
            actor_user_id=admin.id,
            action="user.created",
            entity_type="user",
            entity_id=user.id,
            details={"role": payload.role, "client_id": str(payload.client_id) if payload.client_id else None},
        )
        await db.commit()
        await db.refresh(user)
    except IntegrityError as exc:
        await db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "ix_users_email":
            raise HTTPException(status_code=409, detail="A user with this email already exists.") from exc
        raise HTTPException(
            status_code=500,
            detail=f"User creation failed on database constraint: {constraint or 'unknown'}.",
        ) from exc
    except Exception:
        await db.rollback()
        raise

    return UserAdminItem(
        id=user.id,
        username=user.username,
        email=user.email,
        client_id=user.client_id,
        roles=[payload.role],
        is_active=user.is_active,
        created_at=user.created_at,
    )

@router.delete("/{user_id}", response_model=UserAdminItem)
async def deactivate_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("users:manage")),
):
    """Deactivate an account while retaining role and audit history."""
    if user_id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot remove your own account.")
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="User was not found.")

    roles = list((await db.scalars(
        select(Role.role_name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == target.id)
    )).all())
    if target.is_active and "ADMIN" in roles:
        active_admins = await db.scalar(
            select(func.count(User.id))
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.is_active.is_(True), Role.role_name == "ADMIN")
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="The last active Admin cannot be removed.")

    if target.is_active:
        target.is_active = False
        await record_audit_event(
            db,
            actor_user_id=admin.id,
            action="user.deactivated",
            entity_type="user",
            entity_id=target.id,
            details={"roles": roles},
        )
        try:
            await db.commit()
            await db.refresh(target)
        except Exception:
            await db.rollback()
            raise

    return UserAdminItem(
        id=target.id,
        username=target.username,
        email=target.email,
        client_id=target.client_id,
        roles=roles,
        is_active=target.is_active,
        created_at=target.created_at,
    )


@router.patch("/{user_id}/status", response_model=UserAdminItem)
async def update_user_status(
    user_id: UUID,
    payload: UserStatusUpdate,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("users:manage")),
):
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="User was not found.")
    if user_id == admin.id and not payload.is_active:
        raise HTTPException(status_code=409, detail="You cannot deactivate your own account.")
    roles = list((await db.scalars(
        select(Role.role_name).join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == target.id)
    )).all())
    if target.is_active and not payload.is_active and "ADMIN" in roles:
        active_admins = await db.scalar(
            select(func.count(User.id)).join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.is_active.is_(True), Role.role_name == "ADMIN")
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="The last active Admin cannot be deactivated.")
    if target.is_active != payload.is_active:
        target.is_active = payload.is_active
        await record_audit_event(
            db, actor_user_id=admin.id,
            action="user.activated" if payload.is_active else "user.deactivated",
            entity_type="user", entity_id=target.id, details={"roles": roles},
        )
        await db.commit()
        await db.refresh(target)
    return UserAdminItem(
        id=target.id, username=target.username, email=target.email,
        client_id=target.client_id, roles=roles, is_active=target.is_active, created_at=target.created_at,
    )


@router.patch("/{user_id}/role", response_model=UserAdminItem)
async def update_user_role(
    user_id: UUID,
    payload: UserRoleUpdate,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("users:manage")),
):
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="User was not found.")
    if user_id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot change your own role.")
    role = await db.scalar(select(Role).where(Role.role_name == payload.role))
    if role is None:
        raise HTTPException(status_code=503, detail="Role seed data is missing. Apply the current database migrations.")
    assignments = list((await db.scalars(
        select(UserRole).where(UserRole.user_id == target.id)
    )).all())
    old_roles = list((await db.scalars(
        select(Role.role_name).join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == target.id)
    )).all())
    if target.is_active and "ADMIN" in old_roles and payload.role != "ADMIN":
        active_admins = await db.scalar(
            select(func.count(User.id)).join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.is_active.is_(True), Role.role_name == "ADMIN")
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="The last active Admin must keep the Admin role.")
    if set(old_roles) != {payload.role}:
        if "CLIENT" in old_roles:
            target.client_id = None
        has_selected_role = any(assignment.role_id == role.id for assignment in assignments)
        for assignment in assignments:
            if assignment.role_id != role.id:
                await db.delete(assignment)
        if not has_selected_role:
            db.add(UserRole(user_id=target.id, role_id=role.id))
        await record_audit_event(
            db, actor_user_id=admin.id, action="user.role_changed",
            entity_type="user", entity_id=target.id,
            details={"previous_roles": old_roles, "role": payload.role},
        )
        await db.commit()
    return UserAdminItem(
        id=target.id, username=target.username, email=target.email,
        client_id=target.client_id, roles=[payload.role], is_active=target.is_active, created_at=target.created_at,
    )


@router.delete("/{user_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
async def permanently_delete_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_permission("users:manage")),
):
    if user_id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot permanently delete your own account.")
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="User was not found.")
    roles = list((await db.scalars(
        select(Role.role_name).join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == target.id)
    )).all())
    if target.is_active and "ADMIN" in roles:
        active_admins = await db.scalar(
            select(func.count(User.id)).join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.is_active.is_(True), Role.role_name == "ADMIN")
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="The last active Admin cannot be permanently deleted.")

    # User-role rows cascade away; review/audit actor references are anonymized
    # by SET NULL constraints so historical decisions remain intact.
    await db.delete(target)
    await record_audit_event(
        db, actor_user_id=admin.id, action="user.permanently_deleted",
        entity_type="user", entity_id=None, details={},
    )
    await db.commit()

