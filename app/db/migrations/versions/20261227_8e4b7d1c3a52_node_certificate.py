"""Remember the certificate of each node and one that waits for approval."""

import sqlalchemy as sa
from alembic import op

revision = "8e4b7d1c3a52"
down_revision = "5d2a8c6e9f13"
branch_labels = None
depends_on = None

COLUMNS = ("certificate_fingerprint", "refused_fingerprint")


def upgrade():
    # Both start empty: the next connection stores the certificate it sees.
    for name in COLUMNS:
        op.add_column("nodes", sa.Column(name, sa.String(64)))


def downgrade():
    with op.batch_alter_table("nodes") as batch_op:
        for name in COLUMNS:
            batch_op.drop_column(name)
