import pytest

from backend.access_control.permissions import ROLE_PERMISSIONS, has_permission
from backend.access_control.roles import RoleName


EXPECTED_PERMISSIONS = {
    RoleName.ADMIN: {
        "clients:read_all",
        "clients:edit",
        "clients:delete",
        "files:upload_own",
        "files:read_own",
        "files:read_file",
        "files:read_pending",
        "files:read_pending_content",
        "files:download",
        "validations:run",
        "validations:read",
        "reviews:read",
        "reviews:decide",
        "audit:read",
        "standards:activate",
        "files:read_metadata_all",
        "files:delete_all",
        "users:manage",
    },
    RoleName.REVIEWER: {
        "clients:read_all",
        "files:read_pending",
        "files:read_pending_content",
        "files:approve",
        "files:reject",
        "files:read_file",
        "files:download",
        "validations:run",
        "validations:read",
        "reviews:read",
        "reviews:decide",
    },
    RoleName.VIEWER: {
        "clients:read_all",
        "files:read_pending",
        "reviews:read",
        "validations:read",
    },
    RoleName.CLIENT: {
        "files:read_own",
        "files:read_file",
        "files:download",
        "files:upload_own",
        "files:delete_own",
        "validations:run",
        "validations:read",
    },
}


@pytest.mark.parametrize(("role", "expected"), EXPECTED_PERMISSIONS.items())
def test_role_permission_matrix(role: RoleName, expected: set[str]) -> None:
    assert ROLE_PERMISSIONS[role] == expected
    assert all(has_permission(role, permission) for permission in expected)


@pytest.mark.parametrize(("role", "expected"), EXPECTED_PERMISSIONS.items())
def test_permissions_outside_role_matrix_are_denied(
    role: RoleName, expected: set[str]
) -> None:
    all_permissions = set().union(*EXPECTED_PERMISSIONS.values())

    assert all(
        not has_permission(role, permission)
        for permission in all_permissions - expected
    )


@pytest.mark.parametrize("role", ["UNKNOWN", "ADMINISTRATOR", ""])
def test_unknown_roles_are_denied(role: str) -> None:
    assert not has_permission(role, "clients:read_all")
    assert not has_permission(role, "files:read_own")
