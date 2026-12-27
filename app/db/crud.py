import json
import logging
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from enum import Enum
from itertools import batched
from typing import List, Optional, Tuple, Union

from sqlalchemy import (
    Date,
    and_,
    case,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.orm import Session

from app.db import quotas
from app.db.models import (
    JWT,
    TLS,
    Admin,
    Node,
    NodeUsage,
    NodeUserUsage,
    InboundHost,
    Service,
    Inbound,
    User,
    Backend,
    HostChain,
    hosts_services,
)
from app.models.admin import AdminCreate, AdminPartialModify, InvalidAdmin
from app.models.node import (
    NodeCreate,
    NodeModify,
    NodeStatus,
)
from app.models.proxy import InboundHost as InboundHostModify
from app.models.service import Service as ServiceModify, ServiceCreate
from app.models.system import (
    AdminOverviewStats,
    NodeOverviewTraffic,
    OverviewDays,
    OverviewTrafficBucket,
    SystemStatsOverview,
    TrafficUsageSeries,
    UserOverviewTraffic,
    UsersStats,
)
from app.utils.proxy import proxy_update
from app.models.user import (
    UserCreate,
    UserDataUsageResetStrategy,
    UserModify,
    UserExpireStrategy,
    UserNodeUsageSeries,
    UserUsageSeriesResponse,
    InvalidExpiry,
    expiry_error,
)

logger = logging.getLogger(__name__)

USER_ONLINE_WINDOW = timedelta(seconds=30)


def add_default_hosts(db: Session, inbounds: List[Inbound]):
    hosts = [
        InboundHost(
            remark="🚀 Marz ({USERNAME}) [{PROTOCOL} - {TRANSPORT}]",
            address="{SERVER_IP}",
            inbound=i,
        )
        for i in inbounds
    ]
    db.add_all(hosts)
    db.commit()


def ensure_node_backends(db: Session, backends, node_id: int):
    old_backends = db.query(Backend).where(Backend.node_id == node_id)
    for backend in old_backends:
        db.delete(backend)
    backends = [
        Backend(
            name=backend.name,
            backend_type=backend.type,
            version=backend.version,
            node_id=node_id,
        )
        for backend in backends
    ]
    db.add_all(backends)
    db.flush()


def ensure_node_inbounds(db: Session, inbounds: List[Inbound], node_id: int):
    current_tags = [
        i[0]
        for i in db.execute(
            select(Inbound.tag).filter(Inbound.node_id == node_id)
        ).all()
    ]
    updated_tags = set(i.tag for i in list(inbounds))
    inbound_additions, tag_deletions = list(), set()
    for tag in current_tags:
        if tag not in updated_tags:
            tag_deletions.add(tag)
    removed = and_(Inbound.node_id == node_id, Inbound.tag.in_(tag_deletions))
    unchain_hosts(db, InboundHost.inbound.has(removed))
    for i in db.query(Inbound).where(removed):
        db.delete(i)

    for inb in inbounds:
        if inb.tag in current_tags:
            stmt = (
                update(Inbound)
                .where(
                    and_(Inbound.node_id == node_id, Inbound.tag == inb.tag)
                )
                .values(
                    protocol=json.loads(inb.config)["protocol"],
                    config=inb.config,
                )
            )
            db.execute(stmt)
        else:
            inbound_additions.append(inb)
    new_inbounds = [
        Inbound(
            tag=inb.tag,
            protocol=json.loads(inb.config)["protocol"],
            config=inb.config,
            node_id=node_id,
        )
        for inb in inbound_additions
    ]
    db.add_all(new_inbounds)
    db.flush()
    for i in new_inbounds:
        db.refresh(i)
    add_default_hosts(db, new_inbounds)
    db.commit()


def get_node_users(
    db: Session,
    node_id: int,
):
    query = (
        db.query(User.id, User.username, User.key, Inbound)
        .distinct()
        .join(Inbound.services)
        .join(Service.users)
        .filter(Inbound.node_id == node_id)
        .filter(User.activated == True, User.is_active)
    )
    return query.all()


def get_users_node_ids(db: Session, user_ids) -> set[int]:
    """The nodes that serve at least one of these users."""
    node_ids = set()
    # Leave room below SQLite's 999 bind parameters.
    for batch in batched(user_ids, 900):
        node_ids.update(
            db.scalars(
                select(Inbound.node_id)
                .join(Inbound.services)
                .join(Service.users)
                .where(User.id.in_(batch), Inbound.node_id.is_not(None))
                .distinct()
            )
        )
    return node_ids


def get_hosts_for_user(session, user_id):
    # Fetch the user object (assumes relationships are properly set up in the model)
    user = session.query(User).filter(User.id == user_id).one()

    # Query for hosts linked through user's services and inbounds
    result_query = session.query(InboundHost).filter(
        and_(
            # Exclude disabled hosts
            InboundHost.is_disabled.is_(False),
            or_(
                # Case 1: Host has an inbound linked to a service of the user
                InboundHost.inbound.has(
                    Inbound.services.any(
                        Service.id.in_([s.id for s in user.services])
                    )
                ),
                # Case 2: Host has no inbound
                and_(
                    InboundHost.inbound_id.is_(
                        None
                    ),  # Host does not have an inbound
                    or_(
                        # Host is directly related to a service of the user
                        InboundHost.services.any(
                            Service.id.in_([s.id for s in user.services])
                        ),
                        # Host is available to all
                        InboundHost.universal.is_(True),
                    ),
                ),
            ),
        )
    )

    return result_query.all()


def get_inbound(db: Session, inbound_id: int) -> Inbound | None:
    return db.query(Inbound).filter(Inbound.id == inbound_id).first()


def get_host(db: Session, host_id) -> InboundHost:
    return db.query(InboundHost).filter(InboundHost.id == host_id).first()


# Host fields saved under the same name they have in the API.
_HOST_FIELDS = (
    "remark",
    "address",
    "uuid",
    "password",
    "port",
    "path",
    "sni",
    "host",
    "security",
    "fingerprint",
    "header_type",
    "reality_public_key",
    "reality_short_ids",
    "flow",
    "shadowtls_version",
    "shadowsocks_method",
    "early_data",
    "http_headers",
    "mtu",
    "dns_servers",
    "allowed_ips",
    "allowinsecure",
    "weight",
    "xray_template_id",
    "sing_box_override",
    "clash_override",
    "universal",
)


def _apply_host(db: Session, db_host: InboundHost, host: InboundHostModify):
    for field in _HOST_FIELDS:
        setattr(db_host, field, getattr(host, field))
    db_host.host_network = host.network
    db_host.host_protocol = host.protocol
    db_host.alpn = host.alpn.value
    # Subscriptions list only hosts where this is false, so never save null.
    db_host.is_disabled = bool(host.is_disabled)
    db_host.fragment = host.fragment.model_dump() if host.fragment else None
    db_host.udp_noises = (
        [noise.model_dump() for noise in host.noise] if host.noise else None
    )
    db_host.splithttp_settings = (
        host.splithttp_settings.model_dump()
        if host.splithttp_settings
        else None
    )
    db_host.mux_settings = (
        host.mux_settings.model_dump() if host.mux_settings else None
    )
    db_host.services = (
        db.query(Service).filter(Service.id.in_(host.service_ids)).all()
    )
    existing = set(
        db.scalars(
            select(InboundHost.id).where(
                InboundHost.id.in_(host.chain_ids or ())
            )
        )
    )
    # The order is the route; a repeated host counts once.
    chain_ids = [
        i for i in dict.fromkeys(host.chain_ids or ()) if i in existing
    ]
    # chain_ids cannot show a deleted hop. Saving the same ids must keep that
    # gap, or the host would be sent without the hop. Null always clears.
    if host.chain_ids is None or chain_ids != db_host.chain_ids:
        db_host.chain = [HostChain(chained_host_id=i) for i in chain_ids]


def add_host(db: Session, inbound: Inbound | None, host: InboundHostModify):
    db_host = InboundHost()
    _apply_host(db, db_host, host)
    if inbound:
        inbound.hosts.append(db_host)
    else:
        db.add(db_host)
    db.commit()
    db.refresh(db_host)
    return db_host


def update_host(db: Session, db_host: InboundHost, host: InboundHostModify):
    _apply_host(db, db_host, host)
    db.commit()
    db.refresh(db_host)
    return db_host


def unchain_hosts(db: Session, *criteria):
    """Clear every chain step that points to a matching host. Run it before
    deleting the hosts: the step stays, so the chain is known to be broken."""
    db.execute(
        update(HostChain)
        .where(
            HostChain.chained_host_id.in_(
                select(InboundHost.id).where(*criteria)
            )
        )
        .values(chained_host_id=None)
        .execution_options(synchronize_session=False)
    )


def remove_host(db: Session, db_host: InboundHost):
    unchain_hosts(db, InboundHost.id == db_host.id)
    db.delete(db_host)
    db.commit()


def get_user(db: Session, username: str):
    return db.query(User).filter(User.username == username).first()


UsersSortingOptions = Enum(
    "UsersSortingOptions",
    {
        "username": User.username.asc(),
        "used_traffic": User.used_traffic.asc(),
        "data_limit": User.data_limit.asc(),
        "expire": User.expire_date.asc(),
        "created_at": User.created_at.asc(),
        "-username": User.username.desc(),
        "-used_traffic": User.used_traffic.desc(),
        "-data_limit": User.data_limit.desc(),
        "-expire": User.expire_date.desc(),
        "-created_at": User.created_at.desc(),
    },
)


def get_users(
    db: Session,
    offset: Optional[int] = None,
    limit: Optional[int] = None,
    usernames: Optional[List[str]] = None,
    sort: Optional[List[UsersSortingOptions]] = None,
    admin: Optional[Admin] = None,
    reset_strategy: Optional[Union[UserDataUsageResetStrategy, list]] = None,
    expire_strategy: (
        UserExpireStrategy | list[UserExpireStrategy] | None
    ) = None,
    is_active: bool | None = None,
    activated: bool | None = None,
    expired: bool | None = None,
    data_limit_reached: bool | None = None,
    enabled: bool | None = None,
) -> Union[List[User], Tuple[List[User], int]]:
    query = db.query(User).filter(User.removed == False)

    if usernames:
        if len(usernames) == 1:
            query = query.filter(User.username.ilike(f"%{usernames[0]}%"))
        else:
            query = query.filter(User.username.in_(usernames))

    if reset_strategy:
        if isinstance(reset_strategy, list):
            query = query.filter(
                User.data_limit_reset_strategy.in_(reset_strategy)
            )
        else:
            query = query.filter(
                User.data_limit_reset_strategy == reset_strategy
            )

    if expire_strategy:
        if isinstance(expire_strategy, list):
            query = query.filter(User.expire_strategy.in_(expire_strategy))
        else:
            query = query.filter(User.expire_strategy == expire_strategy)

    if isinstance(is_active, bool):
        query = query.filter(User.is_active == is_active)

    if isinstance(activated, bool):
        query = query.filter(User.activated == activated)

    if isinstance(expired, bool):
        query = query.filter(User.expired == expired)

    if isinstance(data_limit_reached, bool):
        query = query.filter(User.data_limit_reached == data_limit_reached)

    if isinstance(enabled, bool):
        query = query.filter(User.enabled == enabled)

    if admin:
        query = query.filter(User.admin == admin)

    if sort:
        query = query.order_by(*(opt.value for opt in sort))

    if offset:
        query = query.offset(offset)

    if limit:
        query = query.limit(limit)

    return query.all()


def get_user_total_usage(
    db: Session, user: User, start: datetime, end: datetime, per_day=False
):
    usages = defaultdict(int)

    # SQLite has no date type to cast to; date() works on every engine.
    bucket = (
        func.date(NodeUserUsage.created_at, type_=Date)
        if per_day
        else NodeUserUsage.created_at
    )
    query = db.query(bucket, func.sum(NodeUserUsage.used_traffic)).filter(
        and_(
            NodeUserUsage.user_id == user.id,
            NodeUserUsage.created_at >= start,
            NodeUserUsage.created_at <= end,
        )
    )
    query = query.group_by(bucket)

    for date, used_traffic in query:
        if per_day:
            timestamp = datetime(
                date.year, date.month, date.day, tzinfo=timezone.utc
            ).timestamp()
            usages[timestamp] += int(used_traffic)
        else:
            usages[date.replace(tzinfo=timezone.utc).timestamp()] += int(
                used_traffic
            )

    result = TrafficUsageSeries(usages=[])
    current = start.replace(
        minute=0, second=0, microsecond=0, tzinfo=timezone.utc
    )
    if per_day:
        current = current.replace(hour=0)

    step = timedelta(days=1) if per_day else timedelta(hours=1)
    while current <= end.replace(tzinfo=timezone.utc):
        current_usage = usages.get(current.timestamp()) or 0
        result.usages.append((int(current.timestamp()), current_usage))
        result.total += current_usage
        current += step

    result.step = int(step.total_seconds())
    return result


def get_total_usages(
    db: Session, admin: Admin, start: datetime, end: datetime
) -> TrafficUsageSeries:
    usages = defaultdict(int)

    query = (
        db.query(
            NodeUserUsage.created_at, func.sum(NodeUserUsage.used_traffic)
        )
        .group_by(NodeUserUsage.created_at)
        .filter(
            and_(
                NodeUserUsage.created_at >= start,
                NodeUserUsage.created_at <= end,
            )
        )
    )

    if not admin.is_sudo:
        query = (
            query.filter(
                Admin.id == admin.id,
            )
            .join(User, NodeUserUsage.user_id == User.id)
            .join(Admin, User.admin_id == Admin.id)
        )

    for created_at, used_traffic in query.all():
        timestamp = created_at.replace(tzinfo=timezone.utc).timestamp()
        usages[timestamp] += int(used_traffic)

    result = TrafficUsageSeries(usages=[], total=0)
    current = start.replace(
        minute=0, second=0, microsecond=0, tzinfo=timezone.utc
    )

    while current <= end.replace(tzinfo=timezone.utc):
        usage = usages.get(current.timestamp()) or 0
        result.usages.append((int(current.timestamp()), usage))
        result.total += usage
        current += timedelta(hours=1)

    return result


def get_stats_overview(
    db: Session,
    days: OverviewDays,
    is_sudo: bool,
    admin_id: int | None,
) -> SystemStatsOverview | None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    hourly = days == OverviewDays.DAY
    bucket_count = 24 if hourly else days
    step = timedelta(hours=1) if hourly else timedelta(days=1)
    current = now.replace(
        hour=now.hour if hourly else 0, minute=0, second=0, microsecond=0
    )
    start = current - step * (bucket_count - 1)

    admin_query = db.query(Admin.id, Admin.username).order_by(Admin.id)
    if not is_sudo:
        admin_query = admin_query.filter(Admin.id == admin_id)
    admins = {
        owner_id: AdminOverviewStats(id=owner_id, username=username)
        for owner_id, username in admin_query
    }
    if (admin_id is not None or not is_sudo) and admin_id not in admins:
        return None

    unowned = AdminOverviewStats(id=None, username=None)
    statuses = db.query(
        User.admin_id,
        func.count(User.id),
        func.count(case((User.is_active, 1))),
        func.count(case((User.online_at > now - USER_ONLINE_WINDOW, 1))),
        func.count(case((User.expired, 1))),
        func.count(case((User.data_limit_reached, 1))),
    ).filter(User.removed.is_(False))
    if not is_sudo:
        statuses = statuses.filter(User.admin_id == admin_id)
    for owner, total, active, online, expired, limited in statuses.group_by(
        User.admin_id
    ):
        row = admins.get(owner, unowned)
        row.total += total
        row.active += active
        row.online += online
        row.expired += expired
        row.limited += limited

    # pylint: disable-next=assignment-from-no-return
    recorded_traffic = func.coalesce(func.sum(NodeUserUsage.used_traffic), 0)
    usage = db.query(NodeUserUsage).filter(
        NodeUserUsage.created_at >= start, NodeUserUsage.created_at <= now
    )
    scoped_usage = usage
    if admin_id is not None:
        scoped_usage = usage.join(NodeUserUsage.user).filter(
            User.admin_id == admin_id
        )

    # Keep the UTC range on the indexed timestamp. For sudo, one pass
    # supplies both the time series and per-node totals.
    bucket = (
        NodeUserUsage.created_at
        if hourly
        else func.date(NodeUserUsage.created_at, type_=Date)
    )
    first = start if hourly else start.date()
    bucket_totals = defaultdict(int)
    node_totals = defaultdict(int)
    if is_sudo:
        grouped = (
            scoped_usage.with_entities(
                bucket.label("bucket"),
                NodeUserUsage.node_id,
                recorded_traffic.label("traffic"),
            )
            .group_by(bucket, NodeUserUsage.node_id)
            .subquery()
        )
        rows = (
            db.query(grouped.c.bucket, grouped.c.traffic, Node.id, Node.name)
            .select_from(grouped)
            .outerjoin(Node, Node.id == grouped.c.node_id)
            .order_by(Node.id)
        )
        for recorded_at, traffic, node_id, name in rows:
            bucket_totals[(recorded_at - first) // step] += int(traffic)
            node_totals[node_id, name] += int(traffic)
    else:
        for recorded_at, traffic in scoped_usage.with_entities(
            bucket, recorded_traffic
        ).group_by(bucket):
            bucket_totals[(recorded_at - first) // step] += int(traffic)
    series = [
        OverviewTrafficBucket(
            timestamp=int(
                (start + index * step).replace(tzinfo=timezone.utc).timestamp()
            ),
            traffic=bucket_totals[index],
        )
        for index in range(bucket_count)
    ]
    total_traffic = sum(bucket.traffic for bucket in series)

    def user_totals(query):
        return (
            query.with_entities(
                NodeUserUsage.user_id, recorded_traffic.label("traffic")
            )
            .group_by(NodeUserUsage.user_id)
            .subquery()
        )

    # Group by numeric ID before joining names. On MariaDB, scanning the
    # user index in grouping order can read the entire history. Keep date
    # range indexes available for filtering without forcing any index name.
    totals = user_totals(
        usage.with_hint(
            NodeUserUsage, "USE INDEX FOR GROUP BY ()", dialect_name="mysql"
        )
    )
    if is_sudo:
        comparison = (
            db.query(User.admin_id, func.sum(totals.c.traffic))
            .select_from(totals)
            .outerjoin(User, User.id == totals.c.user_id)
            .group_by(User.admin_id)
        )
        for owner, traffic in comparison:
            admins.get(owner, unowned).traffic += int(traffic)
    else:
        admins[admin_id].traffic = total_traffic
    visible_admins = list(admins.values())
    if is_sudo and (unowned.total or unowned.traffic):
        visible_admins.append(unowned)

    # The comparison covers all owners, but the ranking is always scoped.
    # For 24h, aggregate recent rows first to avoid walking each owned
    # user's entire history. For longer ranges, restrict the input too.
    if admin_id is not None and not hourly:
        totals = user_totals(scoped_usage)
    top_users = (
        db.query(User.username, totals.c.traffic)
        .join(totals, totals.c.user_id == User.id)
        .filter(User.removed.is_(False), User.username.is_not(None))
    )
    if admin_id is not None:
        top_users = top_users.filter(User.admin_id == admin_id)
    top_users = top_users.order_by(
        totals.c.traffic.desc(), User.username
    ).limit(10)
    users = [
        UserOverviewTraffic(username=username, traffic=int(traffic))
        for username, traffic in top_users
    ]

    nodes = [
        NodeOverviewTraffic(id=node_id, name=name, traffic=traffic)
        for (node_id, name), traffic in sorted(
            node_totals.items(), key=lambda item: -item[1]
        )
    ]

    return SystemStatsOverview(
        admins=visible_admins,
        users=users,
        nodes=nodes,
        series=series,
        traffic=total_traffic,
    )


def get_user_usages(
    db: Session,
    db_user: User,
    start: datetime,
    end: datetime,
) -> UserUsageSeriesResponse:
    usages = defaultdict(lambda: defaultdict(int))

    cond = and_(
        NodeUserUsage.user_id == db_user.id,
        NodeUserUsage.created_at >= start,
        NodeUserUsage.created_at <= end,
    )

    # Usage of all deleted nodes is one series without a node id.
    rows = (
        db.query(
            NodeUserUsage.created_at,
            NodeUserUsage.used_traffic,
            Node.id,
            Node.name,
        )
        .outerjoin(Node, Node.id == NodeUserUsage.node_id)
        .filter(cond)
    )
    for created_at, used_traffic, node_id, name in rows:
        timestamp = created_at.replace(tzinfo=timezone.utc).timestamp()
        node = (node_id, "Deleted node" if node_id is None else name)
        usages[node][timestamp] += used_traffic or 0

    result = UserUsageSeriesResponse(
        username=db_user.username, node_usages=[], total=0
    )

    for (node_id, name), hours in usages.items():
        node_usages = UserNodeUsageSeries(
            node_id=node_id, node_name=name, usages=[]
        )
        current = start.replace(
            minute=0, second=0, microsecond=0, tzinfo=timezone.utc
        )

        while current <= end.replace(tzinfo=timezone.utc):
            usage = hours.get(current.timestamp()) or 0
            node_usages.usages.append((int(current.timestamp()), usage))
            current += timedelta(hours=1)
            result.total += usage
        result.node_usages.append(node_usages)

    return result


def get_users_stats(
    db: Session, is_sudo: bool, admin_id: int | None
) -> UsersStats:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    online_since = now - USER_ONLINE_WINDOW
    on_hold = User.expire_strategy == UserExpireStrategy.START_ON_FIRST_USE
    query = select(
        func.count(User.id).label("total"),
        func.count(case((User.is_active, 1))).label("active"),
        func.count(case((on_hold, 1))).label("on_hold"),
        func.count(case((User.expired, 1))).label("expired"),
        func.count(case((User.data_limit_reached, 1))).label("limited"),
        func.count(case((User.online_at > online_since, 1))).label("online"),
    ).where(User.removed.is_(False))
    if not is_sudo:
        query = query.where(User.admin_id == admin_id)

    return UsersStats(**db.execute(query).mappings().one())


def create_user(
    db: Session,
    user: UserCreate,
    admin: Admin = None,
    allowed_services: list | None = None,
):
    guard = quotas.before_change(db, admin.id if admin else None)
    service_ids = (
        [sid for sid in user.service_ids if sid in allowed_services]
        if allowed_services is not None
        else user.service_ids
    )
    dbuser = User(
        username=user.username,
        key=user.key,
        expire_strategy=user.expire_strategy,
        expire_date=user.expire_date,
        usage_duration=user.usage_duration,
        activation_deadline=user.activation_deadline,
        services=db.query(Service)
        .filter(Service.id.in_(service_ids))
        .all(),  # user.services,
        data_limit=(user.data_limit or None),
        protected_from_cleanup=user.protected_from_cleanup,
        admin=admin,
        data_limit_reset_strategy=user.data_limit_reset_strategy,
        note=user.note,
    )
    db.add(dbuser)
    quotas.after_change(db, guard)
    db.commit()
    db.refresh(dbuser)
    return dbuser


def lock_user(db: Session, dbuser: User) -> bool:
    """Read the user again under a lock that lasts until the next commit.

    Return False if it was removed in the meantime. Call it before changing
    anything, and do not await between this call and the commit: background
    jobs on the event loop would wait for the lock."""
    user_id = dbuser.id
    # A new transaction. The old one can keep showing old rows (InnoDB).
    db.rollback()
    owner = db.scalar(select(User.admin_id).where(User.id == user_id))
    db.rollback()
    # Lock owners before users, as quota changes do.
    quotas.before_change(db, owner)
    if db.get_bind().dialect.name == "sqlite":
        db.execute(
            update(User.__table__).where(User.id == user_id).values(id=User.id)
        )
    removed = db.scalar(
        select(User.removed).where(User.id == user_id).with_for_update()
    )
    if removed is not False:
        db.rollback()
        return False
    db.refresh(dbuser)
    return True


def remove_user(db: Session, dbuser: User):
    dbuser.username = None
    dbuser.removed = True
    dbuser.activated = False
    # db.query(User).filter_by(id=user_id).delete()
    db.commit()


def update_user(
    db: Session,
    dbuser: User,
    modify: UserModify,
    allowed_services: list | None = None,
):
    guard = quotas.before_change(db, dbuser.admin_id)
    if modify.protected_from_cleanup is not None:
        dbuser.protected_from_cleanup = modify.protected_from_cleanup

    if modify.data_limit is not None:
        dbuser.data_limit = modify.data_limit or None

    if modify.expire_strategy is not None:
        dbuser.expire_strategy = modify.expire_strategy or None

        if modify.expire_strategy == UserExpireStrategy.FIXED_DATE:
            dbuser.usage_duration = None
            dbuser.activation_deadline = None
        elif modify.expire_strategy == UserExpireStrategy.START_ON_FIRST_USE:
            dbuser.expire_date = None
        elif modify.expire_strategy == UserExpireStrategy.NEVER:
            dbuser.expire_date = None
            dbuser.usage_duration = None
            dbuser.activation_deadline = None

    if modify.expire_date is not None:
        dbuser.expire_date = modify.expire_date or None

    if modify.note is not None:
        dbuser.note = modify.note or None

    if modify.data_limit_reset_strategy is not None:
        dbuser.data_limit_reset_strategy = modify.data_limit_reset_strategy

    if modify.activation_deadline is not None:
        dbuser.activation_deadline = modify.activation_deadline

    if modify.usage_duration is not None:
        dbuser.usage_duration = modify.usage_duration

    # A partial edit can be valid alone but not together with stored values.
    error = expiry_error(
        dbuser.expire_strategy, dbuser.expire_date, dbuser.usage_duration
    )
    if error:
        raise InvalidExpiry(error)

    if modify.service_ids is not None:
        if allowed_services is not None:
            service_ids = [
                sid for sid in modify.service_ids if sid in allowed_services
            ]
        else:
            service_ids = modify.service_ids

        dbuser.services = (
            db.query(Service).filter(Service.id.in_(service_ids)).all()
        )
    elif allowed_services is not None:
        # Services withdrawn from the admin go with the admin's next edit.
        kept = [s for s in dbuser.services if s.id in allowed_services]
        if len(kept) != len(dbuser.services):
            dbuser.services = kept
    dbuser.edit_at = datetime.utcnow()

    quotas.after_change(db, guard)
    db.commit()
    db.refresh(dbuser)
    return dbuser


def reset_user_data_usage(db: Session, dbuser: User):
    guard = quotas.before_change(db, dbuser.admin_id)
    dbuser.traffic_reset_at = datetime.utcnow()

    dbuser.used_traffic = 0

    db.add(dbuser)

    quotas.after_change(db, guard)
    db.commit()
    db.refresh(dbuser)
    return dbuser


def revoke_user_sub(db: Session, dbuser: User):
    dbuser.key = secrets.token_hex(16)
    dbuser.sub_revoked_at = datetime.utcnow()
    db.commit()
    db.refresh(dbuser)
    return dbuser


def update_user_sub(db: Session, dbuser: User, user_agent: str):
    # On the request's own connection: a second one per request could leave
    # the pool empty. The user stays loaded, so nothing is read again.
    db.execute(
        update(User)
        .where(User.id == dbuser.id)
        .values(
            sub_updated_at=datetime.utcnow(),
            sub_last_user_agent=user_agent[:512],
        )
        .execution_options(synchronize_session=False)
    )
    expire_on_commit, db.expire_on_commit = db.expire_on_commit, False
    try:
        db.commit()
    finally:
        db.expire_on_commit = expire_on_commit


def reset_all_users_data_usage(db: Session, admin: Optional[Admin] = None):
    query = db.query(User)

    if admin:
        query = query.filter(User.admin == admin)

    owners = sorted(
        {
            row[0]
            for row in query.with_entities(User.admin_id).distinct()
            if row[0] is not None
        }
    )
    guards = [quotas.before_change(db, owner) for owner in owners]
    now = datetime.utcnow()
    for db_user in query.all():
        db_user.used_traffic = 0
        db_user.traffic_reset_at = now
    for guard in guards:
        quotas.after_change(db, guard)

    db.commit()


def set_owner(db: Session, dbuser: User, admin: Admin):
    guard = quotas.before_change(db, admin.id)
    dbuser.admin = admin
    quotas.after_change(db, guard)
    db.commit()
    db.refresh(dbuser)
    return dbuser


def get_jwt_secret_key(db: Session):
    return db.query(JWT).first().secret_key


def get_tls_certificate(db: Session):
    return db.query(TLS).first()


def get_admin(db: Session, username: str) -> Admin | None:
    return db.query(Admin).filter(Admin.username == username).first()


def _check_admin(is_sudo, enabled):
    # Sudo accounts are never locked out, so the switch would only mislead.
    if is_sudo and not enabled:
        raise InvalidAdmin(
            "A sudo admin cannot be disabled. Enable the account or remove "
            "its sudo access."
        )


def create_admin(db: Session, admin: AdminCreate):
    _check_admin(admin.is_sudo, admin.enabled)
    dbadmin = Admin(
        username=admin.username,
        hashed_password=admin.hashed_password,
        is_sudo=admin.is_sudo,
        enabled=admin.enabled,
        all_services_access=admin.all_services_access,
        modify_users_access=admin.modify_users_access,
        services=db.query(Service)
        .filter(Service.id.in_(admin.service_ids))
        .all(),
        subscription_url_prefix=admin.subscription_url_prefix,
    )
    db.add(dbadmin)
    db.commit()
    db.refresh(dbadmin)
    return dbadmin


def update_admin(
    db: Session, dbadmin: Admin, modifications: AdminPartialModify
):
    # Accounts already stored that way can still change everything else.
    if not dbadmin.is_sudo or dbadmin.enabled:
        is_sudo, enabled = modifications.is_sudo, modifications.enabled
        _check_admin(
            dbadmin.is_sudo if is_sudo is None else is_sudo,
            dbadmin.enabled if enabled is None else enabled,
        )
    for attribute in [
        "is_sudo",
        "hashed_password",
        "enabled",
        "all_services_access",
        "modify_users_access",
        "subscription_url_prefix",
    ]:
        value = getattr(modifications, attribute)
        if value is not None:
            setattr(dbadmin, attribute, value)
            if attribute == "hashed_password":
                dbadmin.password_reset_at = datetime.utcnow()
    if isinstance(modifications.service_ids, list):
        dbadmin.services = (
            db.query(Service)
            .filter(Service.id.in_(modifications.service_ids))
            .all()
        )
    db.commit()
    db.refresh(dbadmin)
    return dbadmin


class AdminHasUsers(ValueError):
    """The users would lose their owner, and with it their quota."""


def remove_admin(db: Session, dbadmin: Admin):
    admin_id = dbadmin.id
    # A new transaction, so that a user added just now is seen.
    db.rollback()
    try:
        quotas.before_change(db, admin_id)
        users = db.scalar(
            select(func.count(User.id)).where(
                User.admin_id == admin_id, User.removed.is_(False)
            )
        )
        if users:
            raise AdminHasUsers(
                f"This admin still has {users} users. Transfer them to "
                "another admin or remove them first."
            )
        db.delete(dbadmin)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return dbadmin


def get_admins(
    db: Session,
    offset: Optional[int] = None,
    limit: Optional[int] = None,
    username: Optional[str] = None,
):
    query = db.query(Admin)
    if username:
        query = query.filter(Admin.username.ilike(f"%{username}%"))
    if offset:
        query = query.offset(offset)
    if limit:
        query = query.limit(limit)
    return query.all()


def create_service(db: Session, service: ServiceCreate) -> Service:
    dbservice = Service(
        name=service.name,
        inbounds=db.query(Inbound)
        .filter(Inbound.id.in_(service.inbound_ids))
        .all(),
        users=[],
    )
    db.add(dbservice)
    db.commit()
    db.refresh(dbservice)
    return dbservice


def get_service(db: Session, service_id: id) -> Service:
    return db.query(Service).filter(Service.id == service_id).first()


def get_services(db: Session) -> List[Service]:
    return db.query(Service).all()


def update_service(
    db: Session, db_service: Service, modification: ServiceModify
):
    if modification.name is not None:
        db_service.name = modification.name

    if modification.inbound_ids is not None:
        db_service.inbounds = (
            db.query(Inbound)
            .filter(Inbound.id.in_(modification.inbound_ids))
            .all()
        )

    db.commit()
    db.refresh(db_service)
    return db_service


def remove_service(db: Session, db_service: Service):
    db.execute(
        delete(hosts_services).where(
            hosts_services.c.service_id == db_service.id
        )
    )
    db.delete(db_service)
    db.commit()
    return db_service


def get_node(db: Session, name: str):
    return db.query(Node).filter(Node.name == name).first()


def get_node_by_id(db: Session, node_id: int):
    return db.query(Node).filter(Node.id == node_id).first()


def get_nodes(
    db: Session,
    status: Optional[Union[NodeStatus, list]] = None,
    enabled: bool = None,
):
    query = db.query(Node)

    if status:
        if isinstance(status, list):
            query = query.filter(Node.status.in_(status))
        else:
            query = query.filter(Node.status == status)

    if enabled:
        query = query.filter(Node.status != NodeStatus.disabled)

    return query.all()


def get_node_usage(
    db: Session, start: datetime, end: datetime, node: Node
) -> TrafficUsageSeries:
    usages = defaultdict(int)

    query = (
        db.query(
            NodeUserUsage.created_at, func.sum(NodeUserUsage.used_traffic)
        )
        .group_by(NodeUserUsage.created_at)
        .filter(
            and_(
                NodeUserUsage.node_id == node.id,
                NodeUserUsage.created_at >= start,
                NodeUserUsage.created_at <= end,
            )
        )
    )

    for created_at, used_traffic in query.all():
        usages[created_at.replace(tzinfo=timezone.utc).timestamp()] += int(
            used_traffic
        )

    result = TrafficUsageSeries(usages=[], total=0)
    current = start.replace(
        minute=0, second=0, microsecond=0, tzinfo=timezone.utc
    )

    while current <= end.replace(tzinfo=timezone.utc):
        usage = usages.get(current.timestamp()) or 0
        result.usages.append((int(current.timestamp()), usage))
        result.total += usage
        current += timedelta(hours=1)

    return result


def create_node(db: Session, node: NodeCreate):
    dbnode = Node(
        name=node.name,
        address=node.address,
        port=node.port,
        connection_backend=node.connection_backend,
        usage_coefficient=node.usage_coefficient,
        proxy_url=node.proxy_url,
    )

    db.add(dbnode)
    db.commit()
    db.refresh(dbnode)
    return dbnode


def remove_node(db: Session, dbnode: Node):
    # Keep the history without loading it: a node can have millions of rows.
    for usage in (NodeUserUsage, NodeUsage):
        db.execute(
            update(usage)
            .where(usage.node_id == dbnode.id)
            .values(node_id=None)
            .execution_options(synchronize_session=False)
        )
    # Deleting the node also deletes its inbounds and their hosts.
    unchain_hosts(db, InboundHost.inbound.has(Inbound.node_id == dbnode.id))
    db.delete(dbnode)
    db.commit()
    return dbnode


def update_node(db: Session, dbnode: Node, modify: NodeModify):
    if modify.name is not None:
        dbnode.name = modify.name

    if modify.address is not None:
        dbnode.address = modify.address

    if modify.port is not None:
        dbnode.port = modify.port

    if modify.status is NodeStatus.disabled:
        dbnode.status = modify.status
        dbnode.xray_version = None
    else:
        dbnode.status = NodeStatus.unhealthy
    dbnode.message = None

    if modify.usage_coefficient is not None:
        dbnode.usage_coefficient = modify.usage_coefficient

    if modify.connection_backend:
        dbnode.connection_backend = modify.connection_backend

    if "proxy_url" in modify.model_fields_set:
        # Raises before anything is saved for an altered or stale mask.
        dbnode.proxy_url = proxy_update(dbnode.proxy_url, modify.proxy_url)

    db.commit()
    db.refresh(dbnode)
    return dbnode


CERTIFICATE_CHANGED = (
    "The node shows a different certificate, so the panel sends it nothing. "
    "Accept the new certificate if you expected the change."
)


def check_node_certificate(db: Session, node_id: int, fingerprint: str):
    """Store the first certificate of a node. Afterwards, return False for
    any other one until `accept_node_certificate` is called."""
    dbnode = db.get(Node, node_id)
    if dbnode is None:
        return False
    if dbnode.certificate_fingerprint is None:
        logger.warning(
            "Node %i: trusting its certificate on first use (SHA-256 %s)",
            node_id,
            fingerprint,
        )
        dbnode.certificate_fingerprint = fingerprint
    matches = dbnode.certificate_fingerprint == fingerprint
    if matches and dbnode.refused_fingerprint:
        dbnode.refused_fingerprint = dbnode.message = None
    elif not matches:
        dbnode.refused_fingerprint = fingerprint
        dbnode.message = CERTIFICATE_CHANGED
    db.commit()
    return matches


def accept_node_certificate(
    db: Session, dbnode: Node, fingerprint: str
) -> bool:
    """Trust the certificate that was refused, unless it changed again."""
    accepted = db.execute(
        update(Node)
        .where(Node.id == dbnode.id, Node.refused_fingerprint == fingerprint)
        .values(
            certificate_fingerprint=fingerprint,
            refused_fingerprint=None,
            message=None,
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    db.refresh(dbnode)
    return bool(accepted)


def update_node_status(
    db: Session,
    node_id: int,
    status: NodeStatus,
    message: str = None,
    version: str = None,
):
    db_node = db.query(Node).where(Node.id == node_id).first()
    db_node.status = status
    if message:
        db_node.message = message
    db_node.last_status_change = datetime.utcnow()
    db.commit()
