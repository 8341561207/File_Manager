"""Create Member 3 review and audit tables."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect


revision = "20261224_0004"
down_revision = "20261224_0003"
branch_labels = None
depends_on = None


review_decision_type = postgresql.ENUM(
    "APPROVED",
    "REJECTED",
    name="review_decision_type_enum",
    create_type=False,
)

AUTH_TABLE_NAMES = {"users", "roles", "user_roles"}
AUTH_OWNERSHIP_TABLE = "member3_migration_auth_tables"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    created_auth_tables: list[str] = []

    op.create_table(
        AUTH_OWNERSHIP_TABLE,
        sa.Column("table_name", sa.String(length=50), primary_key=True, nullable=False),
    )

    if not inspector.has_table("roles"):
        op.create_table(
            "roles",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("role_name", sa.String(length=50), nullable=False),
            sa.UniqueConstraint("role_name", name="uq_roles_role_name"),
        )
        op.create_index("ix_roles_role_name", "roles", ["role_name"], unique=True)
        created_auth_tables.append("roles")

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("username", sa.String(length=100), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint("email", name="uq_users_email"),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        created_auth_tables.append("users")

    if not inspector.has_table("user_roles"):
        op.create_table(
            "user_roles",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
            sa.UniqueConstraint("user_id", "role_id", name="uq_user_role"),
        )
        created_auth_tables.append("user_roles")

    if created_auth_tables:
        op.bulk_insert(
            sa.table(
                AUTH_OWNERSHIP_TABLE,
                sa.column("table_name", sa.String()),
            ),
            [{"table_name": name} for name in created_auth_tables],
        )

    review_decision_type.create(bind)

    op.create_table(
        "review_decisions",
        sa.Column(
            "decision_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "validation_run_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision", review_decision_type, nullable=False),
        sa.Column("reason", sa.String(length=2000), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["validation_run_id"],
            ["validation_runs.validation_run_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_review_decisions_validation_run_id",
        "review_decisions",
        ["validation_run_id"],
    )
    op.create_index(
        "ix_review_decisions_reviewer_id",
        "review_decisions",
        ["reviewer_id"],
    )
    op.create_index(
        "ix_review_decisions_run_decided",
        "review_decisions",
        ["validation_run_id", "decided_at"],
    )

    op.create_table(
        "audit_logs",
        sa.Column(
            "audit_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_role", sa.String(length=50), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "review_decision_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "activation_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["clients.client_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["review_decision_id"],
            ["review_decisions.decision_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["activation_version_id"],
            ["standard_file_versions.standard_version_id"],
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_client_id", "audit_logs", ["client_id"])
    op.create_index(
        "ix_audit_logs_entity",
        "audit_logs",
        ["entity_type", "entity_id"],
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_index(
        "ix_audit_logs_review_decision_id",
        "audit_logs",
        ["review_decision_id"],
    )
    op.create_index(
        "ix_audit_logs_activation_version_id",
        "audit_logs",
        ["activation_version_id"],
    )


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("review_decisions")
    review_decision_type.drop(op.get_bind())
    inspector = inspect(op.get_bind())
    created_auth_tables: list[str] = []
    if inspector.has_table(AUTH_OWNERSHIP_TABLE):
        rows = op.get_bind().execute(
            sa.text(
                f"SELECT table_name FROM {AUTH_OWNERSHIP_TABLE}"
            )
        )
        created_auth_tables = [row[0] for row in rows]
    if "user_roles" in created_auth_tables and inspector.has_table("user_roles"):
        op.drop_table("user_roles")
    if "users" in created_auth_tables and inspector.has_table("users"):
        op.drop_table("users")
    if "roles" in created_auth_tables and inspector.has_table("roles"):
        op.drop_index("ix_roles_role_name", table_name="roles")
        op.drop_table("roles")
    if inspector.has_table(AUTH_OWNERSHIP_TABLE):
        op.drop_table(AUTH_OWNERSHIP_TABLE)
