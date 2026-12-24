
"""Database model for individual validation findings."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base
from backend.contracts.common import utc_now


class ValidationIssue(Base):
    __tablename__ = "validation_issues"

    issue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    validation_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("validation_runs.validation_run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    issue_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    expected_column: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    actual_column: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    expected_data_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    actual_data_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    column_position: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    semantic_suggestion: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    confidence: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    explanation: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    requires_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    llm_analysis: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
