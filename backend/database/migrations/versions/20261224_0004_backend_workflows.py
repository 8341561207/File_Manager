"""Add file versioning, users/RBAC, review workflow, and audit events."""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261224_0004"
down_revision = "20261224_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("username", sa.String(100), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("role_name", sa.String(50), nullable=False),
    )
    op.create_index("ix_roles_role_name", "roles", ["role_name"], unique=True)
    role_table = sa.table("roles", sa.column("id", postgresql.UUID(as_uuid=True)), sa.column("role_name", sa.String(50)))
    op.bulk_insert(role_table, [
        {"id": uuid4(), "role_name": "ADMIN"},
        {"id": uuid4(), "role_name": "REVIEWER"},
        {"id": uuid4(), "role_name": "VIEWER"},
        {"id": uuid4(), "role_name": "CLIENT"},
    ])
    op.create_table(
        "user_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_role"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    op.create_index("ix_user_roles_role_id", "user_roles", ["role_id"])

    op.create_table(
        "logical_files",
        sa.Column("logical_file_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_type", sa.String(16), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("current_file_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["current_file_id"], ["files.file_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("client_id", "file_type", "filename", name="uq_logical_file_identity"),
        sa.UniqueConstraint("current_file_id", name="uq_logical_files_current_file"),
    )
    op.create_index("ix_logical_files_client_id", "logical_files", ["client_id"])
    op.create_table(
        "logical_file_versions",
        sa.Column("logical_file_version_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("logical_file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["logical_file_id"], ["logical_files.logical_file_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["file_id"], ["files.file_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("logical_file_id", "version_no", name="uq_logical_file_version_number"),
        sa.UniqueConstraint("file_id", name="uq_logical_file_version_file"),
        sa.CheckConstraint("version_no > 0", name="ck_logical_file_version_positive"),
        sa.CheckConstraint("status IN ('PENDING', 'ACTIVE', 'SUPERSEDED', 'REJECTED')", name="ck_logical_file_version_status"),
    )
    op.create_index("ix_logical_file_versions_logical_file_id", "logical_file_versions", ["logical_file_id"])
    op.create_index("ix_logical_file_versions_file_id", "logical_file_versions", ["file_id"])

    # Backfill legacy files by exact (client, type, filename) identity. The
    # currently selected standard is retained as current; other groups use the
    # newest row because legacy ordinary files had no current-version pointer.
    op.execute("""
        INSERT INTO logical_files
            (logical_file_id, client_id, file_type, filename, current_file_id)
        SELECT gen_random_uuid(), grouped.client_id, grouped.file_type, grouped.filename,
               COALESCE(
                   (SELECT standard_file.file_id
                    FROM current_standard_files AS current_standard
                    JOIN files AS standard_file ON standard_file.file_id = current_standard.file_id
                    WHERE standard_file.client_id = grouped.client_id
                      AND standard_file.file_type = grouped.file_type
                      AND standard_file.filename = grouped.filename
                    ORDER BY current_standard.updated_at DESC
                    LIMIT 1),
                   (SELECT latest.file_id
                    FROM files AS latest
                    WHERE latest.client_id = grouped.client_id
                      AND latest.file_type = grouped.file_type
                      AND latest.filename = grouped.filename
                    ORDER BY latest.created_at DESC, latest.file_id DESC
                    LIMIT 1))
        FROM (SELECT DISTINCT client_id, file_type, filename FROM files) AS grouped
    """)
    op.execute("""
        INSERT INTO logical_file_versions
            (logical_file_version_id, logical_file_id, file_id, version_no, status)
        SELECT gen_random_uuid(), logical.logical_file_id, file.file_id,
               row_number() OVER (
                   PARTITION BY logical.logical_file_id
                   ORDER BY file.created_at, file.file_id
               )::integer,
               CASE WHEN logical.current_file_id = file.file_id THEN 'ACTIVE' ELSE 'SUPERSEDED' END
        FROM logical_files AS logical
        JOIN files AS file
          ON file.client_id = logical.client_id
         AND file.file_type = logical.file_type
         AND file.filename = logical.filename
    """)

    op.create_table(
        "reviews",
        sa.Column("review_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("validation_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("standard_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expected_current_file_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["validation_run_id"], ["validation_runs.validation_run_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["file_id"], ["files.file_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["standard_version_id"], ["standard_file_versions.standard_version_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["expected_current_file_id"], ["files.file_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("validation_run_id", name="uq_reviews_validation_run"),
        sa.CheckConstraint("status IN ('PENDING_REVIEW', 'APPROVED_PENDING_ACTIVATION', 'ACTIVATED', 'REJECTED', 'ACTIVATION_FAILED', 'STALE_CONFLICT')", name="ck_reviews_status"),
    )
    op.create_index("ix_reviews_client_id", "reviews", ["client_id"])
    op.create_index("ix_reviews_file_id", "reviews", ["file_id"])
    op.create_index(
        "uq_reviews_active_candidate_file", "reviews", ["file_id"], unique=True,
        postgresql_where=sa.text("status IN ('PENDING_REVIEW', 'APPROVED_PENDING_ACTIVATION', 'ACTIVATION_FAILED')"),
    )

    op.create_table(
        "review_decisions",
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("review_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["review_id"], ["reviews.review_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("review_id", name="uq_review_decisions_review"),
        sa.CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="ck_review_decision_value"),
    )
    op.create_index("ix_review_decisions_reviewed_by", "review_decisions", ["reviewed_by"])

    op.create_table(
        "audit_logs",
        sa.Column("audit_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"], ondelete="RESTRICT"),
    )
    for column in ("actor_user_id", "client_id", "action", "entity_id"):
        op.create_index(f"ix_audit_logs_{column}", "audit_logs", [column])
    op.execute("""
        CREATE FUNCTION reject_append_only_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'append-only data cannot be modified';
        END;
        $$ LANGUAGE plpgsql
    """)
    op.execute("CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION reject_append_only_mutation()")
    op.execute("CREATE TRIGGER trg_review_decisions_append_only BEFORE UPDATE OR DELETE ON review_decisions FOR EACH ROW EXECUTE FUNCTION reject_append_only_mutation()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS trg_review_decisions_append_only ON review_decisions")
    op.execute("DROP FUNCTION IF EXISTS reject_append_only_mutation()")
    op.drop_table("audit_logs")
    op.drop_table("review_decisions")
    op.drop_table("reviews")
    op.drop_table("logical_file_versions")
    op.drop_table("logical_files")
    op.drop_table("user_roles")
    op.drop_table("roles")
    op.drop_table("users")
