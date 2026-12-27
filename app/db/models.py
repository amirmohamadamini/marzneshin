import os
import secrets
from datetime import datetime

import sqlalchemy.sql
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    UniqueConstraint,
    JSON,
    and_,
    event,
    inspect,
    func,
    select,
    Text,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.ext.orderinglist import ordering_list
from sqlalchemy.orm import relationship, column_property, mapped_column
from sqlalchemy.sql.expression import text

from app.config.env import SUBSCRIPTION_URL_PREFIX
from app.db.base import Base
from app.models.node import NodeStatus
from app.models.proxy import (
    InboundHostFingerprint,
    InboundHostSecurity,
    ProxyTypes,
)
from app.models.user import (
    UserDataUsageResetStrategy,
    UserStatus,
    UserExpireStrategy,
)

admins_services = Table(
    "admins_services",
    Base.metadata,
    Column("admin_id", ForeignKey("admins.id"), primary_key=True),
    Column("service_id", ForeignKey("services.id"), primary_key=True),
)

inbounds_services = Table(
    "inbounds_services",
    Base.metadata,
    Column("inbound_id", ForeignKey("inbounds.id"), primary_key=True),
    Column("service_id", ForeignKey("services.id"), primary_key=True),
)

users_services = Table(
    "users_services",
    Base.metadata,
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    Column("service_id", ForeignKey("services.id"), primary_key=True),
)

hosts_services = Table(
    "hosts_services",
    Base.metadata,
    Column("host_id", ForeignKey("hosts.id"), primary_key=True),
    Column("service_id", ForeignKey("services.id"), primary_key=True),
)


class Admin(Base):
    __tablename__ = "admins"

    id = Column(Integer, primary_key=True)
    username = Column(String(32), unique=True, index=True)
    hashed_password = Column(String(128))
    users = relationship("User", back_populates="admin")
    quota = relationship(
        "AdminQuota",
        uselist=False,
        lazy="joined",
        cascade="all, delete-orphan",
    )
    services = relationship(
        "Service",
        secondary=admins_services,
        back_populates="admins",
        lazy="joined",
    )
    enabled = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default=sqlalchemy.sql.true(),
    )
    all_services_access = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=sqlalchemy.sql.false(),
    )
    modify_users_access = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default=sqlalchemy.sql.true(),
    )
    created_at = Column(DateTime, default=datetime.utcnow)
    is_sudo = Column(Boolean, default=False)
    password_reset_at = Column(DateTime)
    subscription_url_prefix = Column(
        String(256),
        nullable=False,
        default="",
        server_default=sqlalchemy.sql.text(""),
    )

    @property
    def service_ids(self):
        return [service.id for service in self.services]

    @classmethod
    def __declare_last__(cls):
        cls.users_data_usage = column_property(
            select(func.coalesce(func.sum(User.lifetime_used_traffic), 0))
            .where(User.admin_id == cls.id)
            .correlate_except(User)
            .scalar_subquery()
        )


class AdminQuota(Base):
    __tablename__ = "admin_quotas"

    admin_id = Column(
        Integer, ForeignKey("admins.id", ondelete="CASCADE"), primary_key=True
    )
    mode = Column(String(16), default="actual", nullable=False)
    traffic_limit = Column(BigInteger)
    user_limit = Column(Integer)
    expires_at = Column(DateTime)
    monthly = Column(Boolean, nullable=False, default=False)
    warning_percent = Column(Integer, nullable=False, default=80)
    used_traffic = Column(BigInteger, nullable=False, default=0)
    lifetime_used_traffic = Column(BigInteger, nullable=False, default=0)
    reset_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_notified = Column(Boolean, nullable=False, default=False)

    def blocked(self, now):
        return (self.expires_at is not None and self.expires_at <= now) or (
            self.traffic_limit is not None
            and self.used_traffic >= self.traffic_limit
        )

    @classmethod
    def blocked_owners(cls, now):
        return (
            select(cls.admin_id)
            .join(Admin, Admin.id == cls.admin_id)
            .where(
                Admin.is_sudo.is_not(True),
                (cls.expires_at <= now)
                | (cls.used_traffic >= cls.traffic_limit),
            )
            .correlate(None)
        )


class Service(Base):
    __tablename__ = "services"
    id = Column(Integer, primary_key=True)
    name = Column(String(64))
    admins = relationship(
        "Admin", secondary=admins_services, back_populates="services"
    )
    users = relationship(
        "User", secondary=users_services, back_populates="services"
    )
    inbounds = relationship(
        "Inbound", secondary=inbounds_services, back_populates="services"
    )

    @property
    def inbound_ids(self):
        return [inbound.id for inbound in self.inbounds]

    @property
    def user_ids(self):
        return [user.id for user in self.users if not user.removed]


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(32), unique=True, index=True)
    key = Column(String(64), unique=True)
    activated = Column(Boolean, nullable=False, default=True)
    enabled = mapped_column(
        Boolean,
        active_history=True,
        nullable=False,
        default=True,
        server_default=sqlalchemy.sql.true(),
    )
    removed = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=sqlalchemy.sql.false(),
    )
    services = relationship(
        "Service",
        secondary=users_services,
        back_populates="users",
        lazy="joined",
    )
    inbounds = relationship(
        "Inbound",
        secondary="join(users_services, inbounds_services, inbounds_services.c.service_id == users_services.c.service_id)"
        ".join(Inbound, Inbound.id == inbounds_services.c.inbound_id)",
        viewonly=True,
        distinct_target_key=True,
    )
    protected_from_cleanup = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=sqlalchemy.sql.false(),
    )
    disabled_since = Column(DateTime)
    # MySQL evaluates SET left to right. The recorder must see the old
    # counter when it tests for a crossing of the individual data limit.
    limited_since = Column(DateTime)
    used_traffic = mapped_column(BigInteger, default=0, active_history=True)
    lifetime_used_traffic = Column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    traffic_reset_at = Column(DateTime)
    node_usages = relationship(
        "NodeUserUsage",
        back_populates="user",
        cascade="all,delete,delete-orphan",
    )
    data_limit = mapped_column(BigInteger, active_history=True)
    data_limit_reset_strategy = Column(
        Enum(UserDataUsageResetStrategy, name="userdatalimitresetstrategy"),
        nullable=False,
        default=UserDataUsageResetStrategy.no_reset,
    )
    ip_limit = Column(Integer, nullable=False, default=-1)
    settings = Column(String(1024))
    expire_strategy = Column(
        Enum(UserExpireStrategy),
        nullable=False,
        default=UserExpireStrategy.NEVER,
    )
    expire_date = Column(DateTime)
    usage_duration = Column(BigInteger)
    activation_deadline = Column(DateTime)
    admin_id = Column(Integer, ForeignKey("admins.id"))
    admin = relationship("Admin", back_populates="users", lazy="selectin")
    sub_updated_at = Column(DateTime)
    sub_last_user_agent = Column(String(512))
    sub_revoked_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    note = Column(String(500))
    online_at = Column(DateTime)
    edit_at = Column(DateTime)

    @property
    def service_ids(self):
        return [service.id for service in self.services]

    @hybrid_property
    def expired(self):
        if self.expire_strategy == "fixed_date":
            # Without a date there is nothing to grant access until.
            return (
                self.expire_date is None
                or self.expire_date < datetime.utcnow()
            )
        return False

    @expired.expression
    def expired(cls):  # pylint: disable=no-self-argument
        return and_(
            cls.expire_strategy == "fixed_date",
            cls.expire_date.is_(None) | (cls.expire_date < datetime.utcnow()),
        )

    @hybrid_property
    def data_limit_reached(self):
        if self.data_limit is not None:
            return self.used_traffic >= self.data_limit
        return False

    @data_limit_reached.expression
    def data_limit_reached(cls):  # pylint: disable=no-self-argument
        return and_(
            cls.data_limit.isnot(None), cls.used_traffic >= cls.data_limit
        )

    @hybrid_property
    def is_active(self):
        return (
            self.enabled
            and not self.expired
            and not self.data_limit_reached
            and not self.removed
            and not (
                self.admin
                and not self.admin.is_sudo
                and self.admin.quota
                and self.admin.quota.blocked(datetime.utcnow())
            )
        )

    @is_active.expression
    def is_active(cls):  # pylint: disable=no-self-argument
        return and_(
            cls.enabled == True,
            ~cls.expired,  # pylint: disable=invalid-unary-operand-type
            # pylint: disable-next=invalid-unary-operand-type
            ~cls.data_limit_reached,
            ~cls.removed,
            cls.admin_id.is_(None)
            | cls.admin_id.not_in(
                AdminQuota.blocked_owners(datetime.utcnow())
            ),
        )

    @property
    def status(self):
        return UserStatus.ACTIVE if self.is_active else UserStatus.INACTIVE

    @property
    def subscription_url(self):
        prefix = (
            self.admin.subscription_url_prefix if self.admin else None
        ) or SUBSCRIPTION_URL_PREFIX
        return (
            prefix.replace("*", secrets.token_hex(8))
            + f"/sub/{self.username}/{self.key}"
        )

    @hybrid_property
    def owner_username(self):
        return self.admin.username if self.admin else None


@event.listens_for(User, "before_insert")
def _initial_cleanup_dates(mapper, connection, user):
    now = datetime.utcnow()
    if user.enabled is False:
        user.disabled_since = user.disabled_since or now
    if (
        user.data_limit is not None
        and (user.used_traffic or 0) >= user.data_limit
    ):
        user.limited_since = user.limited_since or now


@event.listens_for(User, "before_update")
def _track_cleanup_dates(mapper, connection, user):
    # activated also changes on quota suspension and expiry. Neither should
    # start the clock for explicitly disabled users.
    attrs = inspect(user).attrs
    if attrs.enabled.history.has_changes():
        user.disabled_since = None if user.enabled else datetime.utcnow()

    limit = attrs.data_limit.history
    usage = attrs.used_traffic.history
    if not (limit.has_changes() or usage.has_changes()):
        return
    old_limit = limit.deleted[0] if limit.deleted else user.data_limit
    old_usage = usage.deleted[0] if usage.deleted else user.used_traffic
    if user.data_limit is None or (user.used_traffic or 0) < user.data_limit:
        user.limited_since = None
    elif old_limit is None or (old_usage or 0) < old_limit:
        user.limited_since = datetime.utcnow()


class Backend(Base):
    __tablename__ = "backends"

    id = Column(Integer, primary_key=True)
    name = Column(String(64), nullable=False)
    node_id = Column(Integer, ForeignKey("nodes.id"), index=True)
    node = relationship("Node", back_populates="backends")
    backend_type = Column(String(32), nullable=False)
    version = Column(String(32))
    running = Column(Boolean, default=True, nullable=False)


class Inbound(Base):
    __tablename__ = "inbounds"
    __table_args__ = (UniqueConstraint("node_id", "tag"),)

    id = Column(Integer, primary_key=True)
    protocol = Column(Enum(ProxyTypes))
    tag = Column(String(256), nullable=False)
    config = Column(String(512), nullable=False)
    node_id = Column(Integer, ForeignKey("nodes.id"), index=True)
    node = relationship("Node", back_populates="inbounds")
    services = relationship(
        "Service", secondary=inbounds_services, back_populates="inbounds"
    )
    hosts = relationship(
        "InboundHost",
        back_populates="inbound",
        cascade="all, delete, delete-orphan",
    )

    @property
    def service_ids(self):
        return [service.id for service in self.services]


class HostChain(Base):
    __tablename__ = "host_chains"

    host_id = Column(Integer, ForeignKey("hosts.id"), primary_key=True)
    chained_host_id = Column(Integer, ForeignKey("hosts.id"))
    seq = Column(Integer, primary_key=True)

    host = relationship(
        "InboundHost", foreign_keys=[host_id], back_populates="chain"
    )
    chained_host = relationship(
        "InboundHost",
        foreign_keys=[chained_host_id],
        lazy="joined",
    )


class SubscriptionTemplate(Base):
    __tablename__ = "subscription_templates"

    id = Column(Integer, primary_key=True)
    name = Column(String(64), nullable=False, unique=True)
    format = Column(String(16), nullable=False)
    content = Column(Text, nullable=False)
    is_default = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=sqlalchemy.sql.false(),
    )
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class InboundHost(Base):
    __tablename__ = "hosts"

    id = Column(Integer, primary_key=True)
    remark = Column(String(256), nullable=False)
    address = Column(String(256), nullable=False)
    host_protocol = Column(String(32))
    host_network = Column(String(32))
    uuid = Column(String(36))
    password = Column(String(128))
    port = Column(Integer)
    path = Column(String(256))
    sni = Column(String(1024))
    host = Column(String(1024))
    security = Column(
        Enum(InboundHostSecurity),
        nullable=False,
        default=InboundHostSecurity.inbound_default,
    )
    alpn = Column(
        String(32),
        server_default=sqlalchemy.sql.null(),
    )
    fingerprint = Column(
        Enum(InboundHostFingerprint),
        nullable=False,
        default=InboundHostSecurity.none,
        server_default=InboundHostSecurity.none.name,
    )

    fragment = Column(JSON())
    udp_noises = Column(JSON())
    http_headers = Column(JSON())
    dns_servers = Column(String(128))
    mtu = Column(Integer)
    allowed_ips = Column(Text())
    header_type = Column(String(32))
    reality_public_key = Column(String(128))
    reality_short_ids = Column(JSON())
    flow = Column(String(32))
    shadowtls_version = Column(Integer)
    shadowsocks_method = Column(String(32))
    splithttp_settings = Column(JSON())
    mux_settings = Column(JSON())
    early_data = Column(Integer)
    inbound_id = Column(Integer, ForeignKey("inbounds.id"), nullable=True)
    inbound = relationship("Inbound", back_populates="hosts", lazy="joined")
    allowinsecure = Column(Boolean, default=False)
    is_disabled = Column(Boolean, default=False)
    weight = Column(Integer, default=1, nullable=False, server_default="1")
    xray_template_id = Column(
        Integer,
        ForeignKey(
            "subscription_templates.id",
            name="fk_hosts_xray_template_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    sing_box_override = Column(JSON())
    clash_override = Column(JSON())

    universal = Column(
        Boolean,
        default=False,
        nullable=False,
        server_default=sqlalchemy.sql.false(),
    )
    services = relationship("Service", secondary=hosts_services)

    @property
    def service_ids(self):
        return [service.id for service in self.services]

    chain = relationship(
        "HostChain",
        foreign_keys="[HostChain.host_id]",
        order_by=HostChain.seq,
        collection_class=ordering_list("seq"),
        lazy="joined",
        cascade="all, delete-orphan",
    )

    @property
    def chain_ids(self):
        # Null marks a step whose host was deleted.
        return [
            c.chained_host_id
            for c in self.chain
            if c.chained_host_id is not None
        ]

    @property
    def protocol(self):
        return self.inbound.protocol if self.inbound else self.host_protocol

    @property
    def network(self):
        return self.host_network

    @property
    def noise(self):
        return self.udp_noises


class System(Base):
    __tablename__ = "system"

    id = Column(Integer, primary_key=True)
    uplink = Column(BigInteger, default=0)
    downlink = Column(BigInteger, default=0)


class JWT(Base):
    __tablename__ = "jwt"

    id = Column(Integer, primary_key=True)
    secret_key = Column(
        String(64), nullable=False, default=lambda: os.urandom(32).hex()
    )


class TLS(Base):
    __tablename__ = "tls"

    id = Column(Integer, primary_key=True)
    key = Column(String(4096), nullable=False)
    certificate = Column(String(2048), nullable=False)


class Node(Base):
    __tablename__ = "nodes"
    __table_args__ = (UniqueConstraint("address", "port"),)
    id = Column(Integer, primary_key=True)
    name = Column(String(256), unique=True)
    connection_backend = Column(String(32))
    address = Column(String(256))
    port = Column(Integer)
    proxy_url = Column(String(512))
    # SHA-256 of the certificate in use, and of a different one that the node
    # showed later and that a sudo admin has not accepted yet.
    certificate_fingerprint = Column(String(64))
    refused_fingerprint = Column(String(64))
    xray_version = Column(String(32))
    inbounds = relationship(
        "Inbound", back_populates="node", cascade="all, delete"
    )
    backends = relationship(
        "Backend", back_populates="node", cascade="all, delete"
    )
    status = Column(
        Enum(NodeStatus), nullable=False, default=NodeStatus.unhealthy
    )
    last_status_change = Column(DateTime, default=datetime.utcnow)
    message = Column(String(1024))
    created_at = Column(DateTime, default=datetime.utcnow)
    uplink = Column(BigInteger, default=0)
    downlink = Column(BigInteger, default=0)
    user_usages = relationship(
        "NodeUserUsage",
        back_populates="node",
        cascade="save-update, merge",
    )
    usages = relationship(
        "NodeUsage",
        back_populates="node",
        cascade="save-update, merge",
    )
    usage_coefficient = Column(
        Float, nullable=False, server_default=text("1.0"), default=1
    )

    @property
    def inbound_ids(self):
        return [inbound.id for inbound in self.inbounds]


class PendingUsage(Base):
    # No foreign keys: removing a user or node must not erase a saved sample.
    __tablename__ = "pending_usage"
    node_id = Column(Integer, primary_key=True, autoincrement=False)
    token = Column(String(32), nullable=False)
    recorded_at = Column(DateTime, nullable=False)
    raw = Column(BigInteger, nullable=False)
    samples = Column(JSON, nullable=False)


class NodeUserUsage(Base):
    __tablename__ = "node_user_usages"
    __table_args__ = (UniqueConstraint("created_at", "user_id", "node_id"),)

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, nullable=False)  # one hour per record
    user_id = Column(Integer, ForeignKey("users.id"))
    user = relationship("User", back_populates="node_usages")
    node_id = Column(Integer, ForeignKey("nodes.id"))
    node = relationship("Node", back_populates="user_usages")
    used_traffic = Column(BigInteger, default=0)


class NodeUsage(Base):
    __tablename__ = "node_usages"
    __table_args__ = (UniqueConstraint("created_at", "node_id"),)

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, nullable=False)  # one hour per record
    node_id = Column(Integer, ForeignKey("nodes.id"))
    node = relationship("Node", back_populates="usages")
    uplink = Column(BigInteger, default=0)
    downlink = Column(BigInteger, default=0)


class Settings(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, server_default=text("0"))
    subscription = Column(JSON, nullable=False)
    telegram = Column(JSON)
