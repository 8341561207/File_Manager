
"""Role-based permission definitions."""
from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.access_control.authentication import get_current_user
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.session import get_db
from backend.database.models.users import User
from backend.access_control.roles import RoleName


ROLE_PERMISSIONS = {
    RoleName.ADMIN: {
        "clients:read_all",
        "clients:edit",
        "clients:delete",
        "files:read_metadata_all",
        "files:delete_all",
    },
    RoleName.REVIEWER: {
        "clients:read_all",
        "files:read_pending",
        "files:read_pending_content",
        "files:approve",
        "files:reject",
    },
    RoleName.VIEWER: {
        "clients:read_all",
        "files:read_pending",
    },
    RoleName.CLIENT: {
        "files:read_own",
        "files:upload_own",
        "files:delete_own",
    },
}


def has_permission(role: RoleName | str, permission: str) -> bool:
    """Check whether a role has a specific permission."""
    return permission in ROLE_PERMISSIONS.get(role, set())

def require_permission(permission: str):
    """Create a dependency that checks the current user's permissions."""

    async def permission_checker(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        statement = (
            select(Role.role_name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == current_user.id)
        )

        user_roles = (await db.scalars(statement)).all()

        allowed = any(
            has_permission(RoleName(role_name), permission)
            for role_name in user_roles
            if role_name in RoleName._value2member_map_
        )

        if not allowed:
            try:
                from backend.audit.audit_service import record_audit_event

                await record_audit_event(
                    db,
                    actor_id=current_user.id,
                    actor_role=None,
                    action="authorization.denied",
                    entity_type="permission",
                    entity_id=None,
                    details={
                        "permission": permission,
                        "roles": [
                            role_name
                            for role_name in user_roles
                            if isinstance(role_name, str)
                        ],
                    },
                )
                await db.commit()
            except Exception:
                await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action",
            )

        return current_user

    return permission_checker
