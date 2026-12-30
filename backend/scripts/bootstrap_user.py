"""Create the first administrator or an explicitly assigned backend user.

Run: ``uv run python -m backend.scripts.bootstrap_user --email ... --username ... --role ADMIN``
The password is read interactively and is never accepted on the command line.
"""

import argparse
import asyncio
import sys
from getpass import getpass
from uuid import UUID

from sqlalchemy import select

from backend.access_control.roles import RoleName
from backend.core.security import hash_password
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.models.users import User
from backend.database.session import AsyncSessionLocal


async def create_user(email: str, username: str, role_name: RoleName, password: str, client_id: UUID | None) -> None:
    async with AsyncSessionLocal() as db:
        existing = await db.scalar(select(User).where(User.email == email))
        if existing is not None:
            raise ValueError("A user with this email already exists.")
        role = await db.scalar(select(Role).where(Role.role_name == role_name.value))
        if role is None:
            raise RuntimeError("Role seed data is missing; run Alembic migrations first.")
        user = User(username=username, email=email, password_hash=hash_password(password),
                    client_id=client_id, is_active=True)
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role_id=role.id))
        await db.commit()
        print(f"Created {role_name.value} user {email} (id={user.id}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a backend user and assign one role.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", choices=[role.value for role in RoleName], required=True)
    parser.add_argument("--client-id", type=UUID)
    args = parser.parse_args()
    role_name = RoleName(args.role)
    if role_name == RoleName.CLIENT and args.client_id is None:
        parser.error("--client-id is required for a CLIENT user.")
    if role_name != RoleName.CLIENT and args.client_id is not None:
        parser.error("--client-id can only be assigned to a CLIENT user.")
    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12 or password != confirmation:
        parser.error("Passwords must match and contain at least 12 characters.")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(create_user(args.email, args.username, role_name, password, args.client_id))


if __name__ == "__main__":
    main()
