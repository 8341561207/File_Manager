"""Client-level ownership checks for authenticated API callers."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.roles import RoleName, INTERNAL_ROLES
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.models.users import User


async def enforce_client_scope(db: AsyncSession, user: User, client_id) -> None:
    role_names = (await db.scalars(select(Role.role_name).join(
        UserRole, UserRole.role_id == Role.id
    ).where(UserRole.user_id == user.id))).all()
    roles = {RoleName(name) for name in role_names if name in RoleName._value2member_map_}
    if roles.intersection(INTERNAL_ROLES):
        return
    if RoleName.CLIENT in roles and user.client_id == client_id:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client access is not allowed.")
