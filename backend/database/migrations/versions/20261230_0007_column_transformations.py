"""Add stored per-column transformations to client_schemas and reviews."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261230_0007"
down_revision = "20261228_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "client_schemas",
        sa.Column(
            "transformations_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "reviews",
        sa.Column(
            "proposed_transformations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("reviews", "proposed_transformations")
    op.drop_column("client_schemas", "transformations_json")
