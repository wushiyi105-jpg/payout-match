"""payout workbench: batches, lines, bank entries, decisions, assistant drafts

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("payout_batches"):
        op.create_table(
            "payout_batches",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("label", sa.String(120), nullable=False),
            sa.Column("platform", sa.String(80), nullable=False),
            sa.Column("account", sa.String(120), nullable=False),
            sa.Column("bank_account", sa.String(120), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("timezone", sa.String(40), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("platform_source", sa.String(160), nullable=False),
            sa.Column("bank_source", sa.String(160), nullable=False),
            sa.Column("platform_sha256", sa.String(64), nullable=False),
            sa.Column("bank_sha256", sa.String(64), nullable=False),
            sa.Column("import_key", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_payout_batches_import_key", "payout_batches", ["import_key"], unique=True)

    if not inspector.has_table("payout_lines"):
        op.create_table(
            "payout_lines",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("batch_id", sa.String(32), sa.ForeignKey("payout_batches.id"), nullable=False),
            sa.Column("order_ref", sa.String(80), nullable=False),
            sa.Column("gross_minor", sa.Integer(), nullable=False),
            sa.Column("fee_minor", sa.Integer(), nullable=False),
            sa.Column("refund_minor", sa.Integer(), nullable=False),
            sa.Column("net_minor", sa.Integer(), nullable=False),
            sa.Column("occurred_on", sa.String(10), nullable=False),
            sa.Column("source_row", sa.Integer(), nullable=False),
            sa.Column("raw", sa.JSON(), nullable=False),
            sa.UniqueConstraint("batch_id", "order_ref", name="uq_batch_order"),
        )
        op.create_index("ix_payout_lines_batch_id", "payout_lines", ["batch_id"])
        op.create_index("ix_payout_lines_order_ref", "payout_lines", ["order_ref"])

    if not inspector.has_table("bank_entries"):
        op.create_table(
            "bank_entries",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("batch_id", sa.String(32), sa.ForeignKey("payout_batches.id"), nullable=False),
            sa.Column("bank_ref", sa.String(120), nullable=False),
            sa.Column("amount_minor", sa.Integer(), nullable=False),
            sa.Column("occurred_on", sa.String(10), nullable=False),
            sa.Column("source_row", sa.Integer(), nullable=False),
            sa.Column("raw", sa.JSON(), nullable=False),
        )
        op.create_index("ix_bank_entries_batch_id", "bank_entries", ["batch_id"])
        op.create_index("ix_bank_entries_bank_ref", "bank_entries", ["bank_ref"])

    if not inspector.has_table("match_decisions"):
        op.create_table(
            "match_decisions",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("batch_id", sa.String(32), sa.ForeignKey("payout_batches.id"), nullable=False),
            sa.Column("target_type", sa.String(8), nullable=False),
            sa.Column("target_id", sa.String(32), nullable=False),
            sa.Column("counterpart_id", sa.String(32), nullable=False, server_default=""),
            sa.Column("state", sa.String(16), nullable=False),
            sa.Column("note", sa.String(240), nullable=False, server_default=""),
            sa.Column("decided_by", sa.String(80), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("batch_id", "target_type", "target_id", name="uq_decision_target"),
        )
        op.create_index("ix_match_decisions_batch_id", "match_decisions", ["batch_id"])

    if not inspector.has_table("assistant_drafts"):
        op.create_table(
            "assistant_drafts",
            sa.Column("id", sa.String(24), primary_key=True),
            sa.Column("fields", sa.JSON(), nullable=False),
            sa.Column("result", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("assistant_drafts", "match_decisions", "bank_entries", "payout_lines", "payout_batches"):
        if inspector.has_table(table):
            op.drop_table(table)
