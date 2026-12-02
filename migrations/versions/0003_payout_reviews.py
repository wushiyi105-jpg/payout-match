"""payout reviews: AI 回款复核单与 revision

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("payout_reviews"):
        op.create_table(
            "payout_reviews",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("batch_id", sa.String(32), sa.ForeignKey("payout_batches.id"), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="ok"),
            sa.Column("result", sa.JSON(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_payout_reviews_batch_id", "payout_reviews", ["batch_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("payout_reviews"):
        op.drop_index("ix_payout_reviews_batch_id", table_name="payout_reviews")
        op.drop_table("payout_reviews")
