"""Allow permanent user deletion while retaining anonymized review history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261225_0005"
down_revision = "20261224_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "review_decisions_reviewed_by_fkey", "review_decisions", type_="foreignkey"
    )
    op.alter_column(
        "review_decisions", "reviewed_by",
        existing_type=postgresql.UUID(as_uuid=True), nullable=True,
    )
    op.create_foreign_key(
        "fk_review_decisions_reviewed_by_users", "review_decisions", "users",
        ["reviewed_by"], ["id"], ondelete="SET NULL",
    )
    op.drop_constraint(
        "audit_logs_actor_user_id_fkey", "audit_logs", type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_audit_logs_actor_user_id_users", "audit_logs", "users",
        ["actor_user_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM review_decisions WHERE reviewed_by IS NULL)"
    )).scalar():
        raise RuntimeError(
            "Cannot downgrade after a permanently deleted reviewer's attribution was anonymized."
        )
    op.drop_constraint(
        "fk_audit_logs_actor_user_id_users", "audit_logs", type_="foreignkey"
    )
    op.create_foreign_key(
        "audit_logs_actor_user_id_fkey", "audit_logs", "users",
        ["actor_user_id"], ["id"], ondelete="RESTRICT",
    )
    op.drop_constraint(
        "fk_review_decisions_reviewed_by_users", "review_decisions", type_="foreignkey"
    )
    op.alter_column(
        "review_decisions", "reviewed_by",
        existing_type=postgresql.UUID(as_uuid=True), nullable=False,
    )
    op.create_foreign_key(
        "review_decisions_reviewed_by_fkey", "review_decisions", "users",
        ["reviewed_by"], ["id"], ondelete="RESTRICT",
    )
