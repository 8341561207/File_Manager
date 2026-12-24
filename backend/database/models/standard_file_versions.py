"""Immutable references to standard uploads."""
import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import event
from backend.database.base import Base

class StandardFileVersion(Base):
    __tablename__ = "standard_file_versions"
    __table_args__ = (UniqueConstraint("client_id", "version_no", name="uq_standard_version_client_number"),)
    standard_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("clients.client_id", ondelete="RESTRICT"), nullable=False, index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("files.file_id", ondelete="RESTRICT"), nullable=False, unique=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_REVIEW")
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    client = relationship("Client", back_populates="standard_versions")
    file = relationship("File")

@event.listens_for(StandardFileVersion, "before_update")
def _reject_standard_version_mutation(mapper, connection, target):
    raise ValueError("Standard file versions are immutable.")
