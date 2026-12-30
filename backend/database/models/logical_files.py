"""Logical documents and their uploaded file versions."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base


class LogicalFile(Base):
    __tablename__ = "logical_files"
    __table_args__ = (
        UniqueConstraint("client_id", "file_type", "filename", name="uq_logical_file_identity"),
        UniqueConstraint("current_file_id", name="uq_logical_files_current_file"),
    )

    logical_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("clients.client_id", ondelete="RESTRICT"), nullable=False, index=True)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    current_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("files.file_id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    versions = relationship("LogicalFileVersion", back_populates="logical_file", order_by="LogicalFileVersion.version_no")


class LogicalFileVersion(Base):
    __tablename__ = "logical_file_versions"
    __table_args__ = (
        UniqueConstraint("logical_file_id", "version_no", name="uq_logical_file_version_number"),
        UniqueConstraint("file_id", name="uq_logical_file_version_file"),
        CheckConstraint("version_no > 0", name="ck_logical_file_version_positive"),
        CheckConstraint("status IN ('PENDING', 'ACTIVE', 'SUPERSEDED', 'REJECTED')", name="ck_logical_file_version_status"),
    )

    logical_file_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    logical_file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("logical_files.logical_file_id", ondelete="RESTRICT"), nullable=False, index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("files.file_id", ondelete="RESTRICT"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    logical_file = relationship("LogicalFile", back_populates="versions")
