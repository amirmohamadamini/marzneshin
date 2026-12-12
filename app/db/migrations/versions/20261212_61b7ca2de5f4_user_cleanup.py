"""Track user state transitions and exclusions for cleanup."""

import sqlalchemy as sa
from alembic import op

revision = "61b7ca2de5f4"
down_revision = "27d1f6c2a8b3"
branch_labels = None
depends_on = None


def upgrade():
    # Earlier records have no reliable time of entry into either state.
    op.add_column("users", sa.Column("disabled_since", sa.DateTime()))
    op.add_column("users", sa.Column("limited_since", sa.DateTime()))
    op.add_column(
        "users",
        sa.Column(
            "protected_from_cleanup",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade():
    pending = sa.table("pending_usage", sa.column("node_id"))
    if op.get_bind().execute(sa.select(pending.c.node_id).limit(1)).first():
        raise RuntimeError("Drain pending traffic before downgrade")
    op.drop_column("users", "protected_from_cleanup")
    op.drop_column("users", "limited_since")
    op.drop_column("users", "disabled_since")
