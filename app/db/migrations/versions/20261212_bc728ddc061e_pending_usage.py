"""Persist unapplied node traffic across restarts."""

import sqlalchemy as sa
from alembic import op

revision = "bc728ddc061e"
down_revision = "57eba0a293f2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pending_usage",
        sa.Column(
            "node_id", sa.Integer(), primary_key=True, autoincrement=False
        ),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("raw", sa.BigInteger(), nullable=False),
        sa.Column("samples", sa.JSON(), nullable=False),
    )


def downgrade():
    pending = sa.table("pending_usage", sa.column("node_id"))
    if op.get_bind().execute(sa.select(pending.c.node_id).limit(1)).first():
        raise RuntimeError("Drain pending traffic before downgrade")
    op.drop_table("pending_usage")
