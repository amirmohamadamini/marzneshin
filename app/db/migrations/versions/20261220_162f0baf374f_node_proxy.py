"""Add an optional outbound proxy for each node connection."""

import sqlalchemy as sa
from alembic import op

revision = "162f0baf374f"
down_revision = "61b7ca2de5f4"
branch_labels = None
depends_on = None


def upgrade():
    # Existing nodes keep connecting directly.
    op.add_column("nodes", sa.Column("proxy_url", sa.String(512)))


def downgrade():
    with op.batch_alter_table("nodes") as batch_op:
        batch_op.drop_column("proxy_url")
