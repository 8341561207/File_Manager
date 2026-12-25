"""Append-only review decisions linked to validation runs."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.contracts.common import ReviewDecisionType, utc_now
from backend.database.base import Base


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    __table_args__ = (
        Index(
            "ix_review_decisions_run_decided",
            "validation_run_id",
            "decided_at",
        ),
        Index("ix_review_decisions_reviewer_id", "reviewer_id"),
    )

    decision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    validation_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "validation_runs.validation_run_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decision: Mapped[ReviewDecisionType] = mapped_column(
        Enum(
            ReviewDecisionType,
            name="review_decision_type_enum",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    validation_run = relationship("ValidationRun", back_populates="review_decisions")