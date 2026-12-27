"""Clear the support link that new installations started with.

It belongs to nobody here, yet clients show it as the panel's support. A link
that an admin has set stays.
"""

import sqlalchemy as sa
from alembic import op

revision = "c71f0a9d5e28"
down_revision = "8e4b7d1c3a52"
branch_labels = None
depends_on = None

SEEDED = "t.me/support"

settings = sa.table(
    "settings",
    sa.column("id", sa.Integer),
    sa.column("subscription", sa.JSON),
)


def upgrade():
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(settings.c.id, settings.c.subscription)
    ).all()
    for row in rows:
        subscription = row.subscription
        if (
            isinstance(subscription, dict)
            and subscription.get("support_link") == SEEDED
        ):
            connection.execute(
                settings.update()
                .where(settings.c.id == row.id)
                .values(subscription={**subscription, "support_link": ""})
            )


def downgrade():
    # Older panels accept an empty link too.
    pass
