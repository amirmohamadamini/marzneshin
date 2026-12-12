from enum import IntEnum

from pydantic import BaseModel

from app.models.admin import QuotaSummary


class SystemStats(BaseModel):
    version: str

    total_users: int
    active_users: int
    on_hold_users: int
    expired_users: int
    limited_users: int
    online_users: int

    recent_subscription_update_usernames: list[str]

    total_admins: int

    total_nodes: int
    healthy_nodes: int
    unhealthy_nodes: int


class UsersStats(BaseModel):
    quota: QuotaSummary | None = None
    total: int
    active: int
    on_hold: int
    expired: int
    limited: int
    online: int


class AdminsStats(BaseModel):
    total: int


class NodesStats(BaseModel):
    total: int
    healthy: int
    unhealthy: int


class TrafficUsageSeries(BaseModel):
    step: int = 3600
    total: int = 0
    usages: list[tuple[int, int]]
    total: int


class OverviewDays(IntEnum):
    DAY = 1
    WEEK = 7
    MONTH = 30
    QUARTER = 90


class AdminOverviewStats(BaseModel):
    id: int | None
    username: str | None
    total: int = 0
    active: int = 0
    online: int = 0
    expired: int = 0
    limited: int = 0
    traffic: int = 0


class UserOverviewTraffic(BaseModel):
    username: str
    traffic: int


class NodeOverviewTraffic(BaseModel):
    id: int | None
    name: str | None
    traffic: int


class OverviewTrafficBucket(BaseModel):
    timestamp: int
    traffic: int


class SystemStatsOverview(BaseModel):
    quota: QuotaSummary | None = None
    admins: list[AdminOverviewStats]
    users: list[UserOverviewTraffic]
    nodes: list[NodeOverviewTraffic]
    series: list[OverviewTrafficBucket]
    traffic: int
