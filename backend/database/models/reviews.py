"""Review queue entries tied to immutable validation runs."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("validation_run_id", name="uq_reviews_validation_run"),
        CheckConstraint("status IN ('PENDING_REVIEW', 'APPROVED_PENDING_ACTIVATION', 'ACTIVATED', 'REJECTED', 'ACTIVATION_FAILED', 'STALE_CONFLICT')", name="ck_reviews_status"),
        Index("uq_reviews_active_candidate_file", "file_id", unique=True,
              postgresql_where=text("status IN ('PENDING_REVIEW', 'APPROVED_PENDING_ACTIVATION', 'ACTIVATION_FAILED')")),
    )

    review_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    validation_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("validation_runs.validation_run_id", ondelete="RESTRICT"), nullable=False)
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("clients.client_id", ondelete="RESTRICT"), nullable=False, index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("files.file_id", ondelete="RESTRICT"), nullable=False, index=True)
    standard_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("standard_file_versions.standard_version_id", ondelete="RESTRICT"), nullable=True)
    expected_current_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("files.file_id", ondelete="RESTRICT"), nullable=True)
    expected_schema_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposed_schema: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    proposed_transformations: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_REVIEW")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    decision = relationship("ReviewDecision", back_populates="review", uselist=False)
