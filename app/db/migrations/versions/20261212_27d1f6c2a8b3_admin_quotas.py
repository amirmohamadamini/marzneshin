"""Optional reseller limits and owner-level traffic counters."""

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "27d1f6c2a8b3"
down_revision = "bc728ddc061e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_quotas",
        sa.Column(
            "admin_id",
            sa.Integer(),
            sa.ForeignKey("admins.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("traffic_limit", sa.BigInteger()),
        sa.Column("user_limit", sa.Integer()),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("monthly", sa.Boolean(), nullable=False),
        sa.Column("warning_percent", sa.Integer(), nullable=False),
        sa.Column("used_traffic", sa.BigInteger(), nullable=False),
        sa.Column("lifetime_used_traffic", sa.BigInteger(), nullable=False),
        sa.Column("reset_at", sa.DateTime(), nullable=False),
        sa.Column("last_notified", sa.Boolean(), nullable=False),
    )


def downgrade():
    pending = sa.table("pending_usage", sa.column("node_id"))
    if op.get_bind().execute(sa.select(pending.c.node_id).limit(1)).first():
        raise RuntimeError("Drain pending traffic before downgrade")
    # The older panel sends users with activated=True to nodes. Restore
    # access only where the user's own eligibility permits it.
    op.get_bind().execute(
        sa.text(
            """UPDATE users SET activated = TRUE
               WHERE admin_id IN (SELECT admin_id FROM admin_quotas)
               AND activated = FALSE AND enabled = TRUE AND removed = FALSE
               AND (expire_strategy <> 'FIXED_DATE' OR expire_date >= :now)
               AND (data_limit IS NULL OR used_traffic < data_limit)"""
        ),
        {"now": datetime.utcnow()},
    )
    op.drop_table("admin_quotas")
