"""PROPOSAL ONLY: do not place in Alembic versions or execute yet.

Move to backend/database/migrations/versions only after migration 0002 is
approved and present in the repository. This creates validation persistence
tables only; it does not change Member 1's tables or uploaded_by.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261224_0003"
down_revision = "20261224_0002"
branch_labels = None
depends_on = None


validation_status = postgresql.ENUM(
    "PASSED",
    "ISSUES_FOUND",
    "FAILED",
    name="validation_status_enum",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    # Fail if this name already exists so the migration never silently adopts
    # an enum it does not own. Verify the live type catalog before approval.
    validation_status.create(bind)

    op.create_table(
        "validation_runs",
        sa.Column(
            "validation_run_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "standard_version_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("status", validation_status, nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"]),
        sa.ForeignKeyConstraint(["file_id"], ["files.file_id"]),
        sa.ForeignKeyConstraint(
            ["standard_version_id"],
            ["standard_file_versions.standard_version_id"],
        ),
    )
    op.create_index(
        "ix_validation_runs_client_id", "validation_runs", ["client_id"]
    )
    op.create_index("ix_validation_runs_file_id", "validation_runs", ["file_id"])
    op.create_index(
        "ix_validation_runs_standard_version_id",
        "validation_runs",
        ["standard_version_id"],
    )

    op.create_table(
        "validation_issues",
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("validation_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("issue_type", sa.String(length=100), nullable=False),
        sa.Column("expected_column", sa.String(length=255), nullable=True),
        sa.Column("actual_column", sa.String(length=255), nullable=True),
        sa.Column("expected_data_type", sa.String(length=50), nullable=True),
        sa.Column("actual_data_type", sa.String(length=50), nullable=True),
        sa.Column("column_position", sa.Integer(), nullable=True),
        sa.Column("semantic_suggestion", sa.String(length=255), nullable=True),
        sa.Column("confidence", sa.String(length=20), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column(
            "requires_review",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "llm_analysis", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["validation_run_id"],
            ["validation_runs.validation_run_id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_validation_issues_validation_run_id",
        "validation_issues",
        ["validation_run_id"],
    )


def downgrade() -> None:
    op.drop_table("validation_issues")
    op.drop_table("validation_runs")
    validation_status.drop(op.get_bind())
