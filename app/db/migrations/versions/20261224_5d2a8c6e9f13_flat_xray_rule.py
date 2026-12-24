"""Send v2rayNG 2.4.8 and newer the flat Xray format.

That release ships an Xray core without settings.vnext and settings.servers.
Only the untouched stock v2rayNG rule is handled; custom rules stay as the
admin wrote them.
"""

import sqlalchemy as sa
from alembic import op

revision = "5d2a8c6e9f13"
down_revision = "3c9e1f7a2b64"
branch_labels = None
depends_on = None

STOCK_PATTERN = r"^v2rayNG/([2-9]|1\.(9|\d{2,})|1\.8\.(1[7-9]|[2-9]\d|\d{3,}))"
NEW_RULE = {
    "pattern": "^v2rayNG/",
    "result": "xray",
    "min_version": "2.4.8",
    "template_id": None,
    "xray_format": "flat",
}
NEW_KEYS = ("min_version", "template_id", "xray_format")

settings = sa.table(
    "settings",
    sa.column("id", sa.Integer),
    sa.column("subscription", sa.JSON),
)


def _rewrite_rules(change):
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(settings.c.id, settings.c.subscription)
    ).all()
    for row in rows:
        subscription = row.subscription
        if not isinstance(subscription, dict) or not isinstance(
            subscription.get("rules"), list
        ):
            continue
        rules = change(subscription["rules"])
        if rules != subscription["rules"]:
            connection.execute(
                settings.update()
                .where(settings.c.id == row.id)
                .values(subscription={**subscription, "rules": rules})
            )


def upgrade():
    def add(rules):
        for index, rule in enumerate(rules):
            if (
                rule.get("pattern") == STOCK_PATTERN
                and rule.get("result") == "xray"
            ):
                return [*rules[:index], dict(NEW_RULE), *rules[index:]]
        return rules

    _rewrite_rules(add)


def downgrade():
    # Older panels ignore min_version, so such a rule would match every
    # version of its app: drop it instead of widening it.
    _rewrite_rules(
        lambda rules: [
            {k: v for k, v in rule.items() if k not in NEW_KEYS}
            for rule in rules
            if not rule.get("min_version")
        ]
    )
