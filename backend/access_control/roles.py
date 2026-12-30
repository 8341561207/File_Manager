
"""Application role definitions."""

from enum import Enum


class RoleName(str, Enum):
    ADMIN = "ADMIN"
    REVIEWER = "REVIEWER"
    VIEWER = "VIEWER"
    CLIENT = "CLIENT"


INTERNAL_ROLES = {
    RoleName.ADMIN,
    RoleName.REVIEWER,
    RoleName.VIEWER,
}

ALL_ROLES = {
    *INTERNAL_ROLES,
    RoleName.CLIENT,
}
