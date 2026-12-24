"""Create Member 1 client, file, record, and standard tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261224_0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("clients",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("client_name", sa.String(150), nullable=False),
        sa.Column("client_prefix", sa.String(30), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    op.create_index("ix_clients_client_prefix", "clients", ["client_prefix"], unique=True)
    op.create_table("files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("file_format", sa.String(8), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("file_type", sa.String(16), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("file_status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("storage_key", name="uq_files_storage_key"),
        sa.CheckConstraint("file_format IN ('CSV', 'XLSX')", name="ck_files_format"),
        sa.CheckConstraint("file_type IN ('STANDARD', 'SUBMISSION')", name="ck_files_type"),
        sa.CheckConstraint("file_size >= 0", name="ck_files_size"))
    op.create_index("ix_files_client_id", "files", ["client_id"])
    op.create_index("ix_files_file_hash", "files", ["file_hash"])
    op.create_index("ix_files_file_type", "files", ["file_type"])
    op.create_index("ix_files_client_hash", "files", ["client_id", "file_hash"])
    op.create_table("standard_file_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("file_id", name="uq_standard_file_versions_file_id"),
        sa.UniqueConstraint("client_id", "version_no", name="uq_standard_version_client_number"),
        sa.CheckConstraint("version_no > 0", name="ck_standard_version_positive"))
    op.create_index("ix_standard_file_versions_client_id", "standard_file_versions", ["client_id"])
    op.create_table("client_current_standard",
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("standard_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("standard_file_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("standard_version_id", name="uq_client_current_standard_version"))
    op.create_table("current_standard_files",
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("standard_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("standard_file_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("standard_version_id", name="uq_current_standard_files_version"),
        sa.UniqueConstraint("file_id", name="uq_current_standard_files_file"))
    op.create_table("client_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("record_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_client_records_client_id", "client_records", ["client_id"])
    op.create_index("ix_client_records_file_id", "client_records", ["file_id"])
    op.create_index("ix_client_records_data_gin", "client_records", ["record_data"], postgresql_using="gin")

def downgrade() -> None:
    op.drop_table("client_records")
    op.drop_table("current_standard_files")
    op.drop_table("client_current_standard")
    op.drop_table("standard_file_versions")
    op.drop_table("files")
    op.drop_index("ix_clients_client_prefix", table_name="clients")
    op.drop_table("clients")
