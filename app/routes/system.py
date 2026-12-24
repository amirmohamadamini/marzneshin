from fastapi import APIRouter, HTTPException

from app.db import crud, quotas
from app.db.models import Admin as DBAdmin, Settings, SubscriptionTemplate
from app.db.models import Node
from app.dependencies import (
    DBDep,
    AdminDep,
    SudoAdminDep,
    EndDateDep,
    StartDateDep,
)
from app.models.node import NodeStatus
from app.models.admin import QuotaSummary
from app.models.settings import SubscriptionSettings, TelegramSettings
from app.models.system import (
    UsersStats,
    NodesStats,
    AdminsStats,
    OverviewDays,
    SystemStatsOverview,
    TrafficUsageSeries,
)
from app.utils.subscription_templates import template_format_for

router = APIRouter(tags=["System"], prefix="/system")


@router.get("/settings/subscription", response_model=SubscriptionSettings)
def get_subscription_settings(db: DBDep, admin: SudoAdminDep):
    return db.query(Settings.subscription).first()[0]


def _check_rule_templates(db, settings: SubscriptionSettings):
    """Each rule's template must exist and be of the rule's format."""
    ids = {r.template_id for r in settings.rules if r.template_id is not None}
    if not ids:
        return
    formats = dict(
        db.query(SubscriptionTemplate.id, SubscriptionTemplate.format)
        .filter(SubscriptionTemplate.id.in_(ids))
        .all()
    )
    for number, rule in enumerate(settings.rules, 1):
        if rule.template_id is None:
            continue
        expected = template_format_for(rule.result.value)
        if expected is None or formats.get(rule.template_id) != expected:
            raise HTTPException(
                status_code=422,
                detail=f"Rule {number}: template_id is not a "
                f"{rule.result.value} template",
            )


@router.put("/settings/subscription", response_model=SubscriptionSettings)
def update_subscription_settings(
    db: DBDep, modifications: SubscriptionSettings, admin: SudoAdminDep
):
    # The lock keeps a template from being deleted between the check and the
    # save (see delete_template).
    settings = db.query(Settings).with_for_update().first()
    _check_rule_templates(db, modifications)
    settings.subscription = modifications.model_dump(mode="json")
    db.commit()
    return settings.subscription


@router.get("/settings/telegram", response_model=TelegramSettings | None)
def get_telegram_settings(db: DBDep, admin: SudoAdminDep):
    return db.query(Settings.telegram).first().telegram


@router.put("/settings/telegram", response_model=TelegramSettings | None)
def update_telegram_settings(
    db: DBDep, new_telegram: TelegramSettings | None, admin: SudoAdminDep
):
    settings = db.query(Settings.telegram).first()
    settings.telegram = new_telegram
    db.commit()
    return settings.telegram


@router.get("/stats/admins", response_model=AdminsStats)
def get_admins_stats(db: DBDep, admin: SudoAdminDep):
    return AdminsStats(total=db.query(DBAdmin).count())


@router.get("/stats/nodes", response_model=NodesStats)
def get_nodes_stats(db: DBDep, admin: SudoAdminDep):
    return NodesStats(
        total=db.query(Node).count(),
        healthy=db.query(Node)
        .filter(Node.status == NodeStatus.healthy)
        .count(),
        unhealthy=db.query(Node)
        .filter(Node.status == NodeStatus.unhealthy)
        .count(),
    )


@router.get("/stats/traffic", response_model=TrafficUsageSeries)
def get_total_traffic_stats(
    db: DBDep, admin: AdminDep, start_date: StartDateDep, end_date: EndDateDep
):
    return crud.get_total_usages(db, admin, start_date, end_date)


@router.get("/stats/overview", response_model=SystemStatsOverview)
def get_stats_overview(
    db: DBDep,
    admin: AdminDep,
    days: OverviewDays = OverviewDays.WEEK,
    admin_id: int | None = None,
):
    if not admin.is_sudo:
        if admin.id is None or admin_id not in (None, admin.id):
            raise HTTPException(status_code=403, detail="Access Denied")
        admin_id = admin.id

    overview = crud.get_stats_overview(db, days, admin.is_sudo, admin_id)
    if overview is None:
        raise HTTPException(status_code=404, detail="Admin not found")
    overview.quota = _account_quota(db, admin_id)
    return overview


@router.get("/stats/users", response_model=UsersStats)
def get_users_stats(db: DBDep, admin: AdminDep):
    stats = crud.get_users_stats(db, admin.is_sudo, admin.id)
    if not admin.is_sudo:
        stats.quota = _account_quota(db, admin.id)
    return stats


def _account_quota(db, admin_id):
    account = db.get(DBAdmin, admin_id) if admin_id is not None else None
    if account and not account.is_sudo and account.quota:
        return QuotaSummary.model_validate(quotas.summary(db, account))
    return None
