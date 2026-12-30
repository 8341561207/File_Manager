"""Database models registered on the shared metadata."""
from backend.database.models.clients import Client
from backend.database.models.files import File
from backend.database.models.standard_file_versions import StandardFileVersion
from backend.database.models.client_current_standard import ClientCurrentStandard
from backend.database.models.current_standard_files import CurrentStandardFile
from backend.database.models.client_records import ClientRecord
from backend.database.models.client_schemas import ClientSchema
from backend.database.models.validation_runs import ValidationRun
from backend.database.models.validation_issues import ValidationIssue as ValidationIssueModel
from backend.database.models.users import User
from backend.database.models.roles import Role
from backend.database.models.user_roles import UserRole
from backend.database.models.logical_files import LogicalFile, LogicalFileVersion
from backend.database.models.reviews import Review
from backend.database.models.review_decisions import ReviewDecision
from backend.database.models.audit_logs import AuditLog

__all__ = [
    "Client",
    "File",
    "StandardFileVersion",
    "ClientCurrentStandard",
    "CurrentStandardFile",
    "ClientRecord",
    "ClientSchema",
    "ValidationRun",
    "ValidationIssueModel",
    "User",
    "Role",
    "UserRole",
    "LogicalFile",
    "LogicalFileVersion",
    "Review",
    "ReviewDecision",
    "AuditLog",
]
