
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base


class Client(Base):
    __tablename__ = "clients"

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    client_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    client_prefix: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
        index=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    files = relationship("File", back_populates="client", passive_deletes=True)
    standard_versions = relationship("StandardFileVersion", back_populates="client", passive_deletes=True)

    def __repr__(self) -> str:
        return (
            f"<Client(client_id={self.client_id}, "
            f"name={self.client_name}, "
            f"prefix={self.client_prefix})>"
        )
