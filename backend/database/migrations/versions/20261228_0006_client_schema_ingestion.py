"""Add per-client schema tracking and schema review payloads."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261228_0006"
down_revision = "20261225_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "client_schemas",
        sa.Column("client_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("schema_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_file_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["client_id"], ["clients.client_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_file_id"], ["files.file_id"], ondelete="RESTRICT"),
    )
    op.alter_column("validation_runs", "standard_version_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.alter_column("reviews", "standard_version_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.add_column("reviews", sa.Column("expected_schema_version", sa.Integer(), nullable=True))
    op.add_column("reviews", sa.Column("proposed_schema", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("reviews", "proposed_schema")
    op.drop_column("reviews", "expected_schema_version")
    op.alter_column("reviews", "standard_version_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.alter_column("validation_runs", "standard_version_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_table("client_schemas")
