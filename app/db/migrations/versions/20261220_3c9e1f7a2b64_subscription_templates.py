"""Panel-managed subscription templates and per-host client overrides."""

import sqlalchemy as sa
from alembic import op

revision = "3c9e1f7a2b64"
down_revision = "162f0baf374f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "subscription_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    # Batch mode rebuilds the table on SQLite, which cannot add a foreign
    # key with ALTER TABLE; MySQL and PostgreSQL alter it in place.
    with op.batch_alter_table("hosts") as batch:
        batch.add_column(
            sa.Column("xray_template_id", sa.Integer(), nullable=True)
        )
        batch.add_column(sa.Column("sing_box_override", sa.JSON()))
        batch.add_column(sa.Column("clash_override", sa.JSON()))
        batch.create_foreign_key(
            "fk_hosts_xray_template_id",
            "subscription_templates",
            ["xray_template_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade():
    with op.batch_alter_table("hosts") as batch:
        batch.drop_constraint("fk_hosts_xray_template_id", type_="foreignkey")
        batch.drop_column("clash_override")
        batch.drop_column("sing_box_override")
        batch.drop_column("xray_template_id")
    op.drop_table("subscription_templates")
