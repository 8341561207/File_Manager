"""Align Member 1 primary-key columns with shared contracts."""
from alembic import op

revision = "20261224_0002"
down_revision = "20261224_0001"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.alter_column("clients", "id", new_column_name="client_id")
    op.alter_column("files", "id", new_column_name="file_id")
    op.alter_column("standard_file_versions", "id", new_column_name="standard_version_id")
    op.alter_column("client_records", "id", new_column_name="record_id")
    op.alter_column("files", "uploaded_by", nullable=False)

def downgrade() -> None:
    op.alter_column("files", "uploaded_by", nullable=True)
    op.alter_column("client_records", "record_id", new_column_name="id")
    op.alter_column("standard_file_versions", "standard_version_id", new_column_name="id")
    op.alter_column("files", "file_id", new_column_name="id")
    op.alter_column("clients", "client_id", new_column_name="id")
