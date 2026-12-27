from collections import deque
from ipaddress import IPv6Network, ip_address
from threading import Lock
from time import monotonic
from typing import Optional, Annotated

import sqlalchemy
from fastapi import APIRouter
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate

from app import marznode
from app.db import Session, crud, quotas
from app.tasks.admin_quotas import reconcile_users
from app.db.models import Admin as DBAdmin, Service, User
from app.dependencies import AdminDep, SudoAdminDep, DBDep
from app.models.admin import (
    Admin,
    AdminCreate,
    AdminInDB,
    Token,
    AdminPartialModify,
    AdminResponse,
    QuotaSettings,
    QuotaSummary,
)
from app.models.service import ServiceResponse
from app.models.user import UserResponse
from app.utils.auth import create_admin_token

router = APIRouter(tags=["Admin"], prefix="/admins")


LOGIN_ATTEMPTS = 10
LOGIN_WINDOW = 5 * 60
LOGIN_MAX_TRACKED = 10_000

# Failed logins per (client network, username), least recently failed first. In
# memory only: the panel runs as one process and a restart clears it.
_failed_logins: dict[tuple[str | None, str], deque[float]] = {}
_failed_logins_lock = Lock()


def _client_network(host: str | None) -> str | None:
    """IPv4 counts by address. IPv6 counts by /64, since one visitor usually
    has a whole block. Anything else counts as it is."""
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if address.version == 4:
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    # The number leaves out a zone such as %eth0.
    return str(IPv6Network((int(address), 64), strict=False))


def _count_login(key):
    """Count a login as failed until it succeeds, so that parallel requests
    cannot get past the limit. Raise 429 when the limit is reached."""
    now = monotonic()
    with _failed_logins_lock:
        while _failed_logins:
            oldest = next(iter(_failed_logins))
            if (
                now - _failed_logins[oldest][-1] < LOGIN_WINDOW
                and len(_failed_logins) <= LOGIN_MAX_TRACKED
            ):
                break
            del _failed_logins[oldest]
        times = _failed_logins.get(key, deque(maxlen=LOGIN_ATTEMPTS))
        if (
            len(times) == LOGIN_ATTEMPTS
            and (wait := times[0] + LOGIN_WINDOW - now) > 0
        ):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed logins. Try again later.",
                headers={"Retry-After": str(int(wait) + 1)},
            )
        times.append(now)
        _failed_logins.pop(key, None)
        _failed_logins[key] = times


def authenticate_admin(
    db: Session, username: str, password: str
) -> Optional[Admin]:
    dbadmin = crud.get_admin(db, username)
    if not dbadmin or not dbadmin.hashed_password:
        return None

    return (
        dbadmin
        if AdminInDB.model_validate(dbadmin).verify_password(password)
        else None
    )


def _with_quotas(db, admins):
    summaries = quotas.summaries(db, admins)
    for account in admins:
        account.quota_summary = summaries.get(account.id)
    return admins


def _account(db, username):
    account = crud.get_admin(db, username)
    if account is None:
        raise HTTPException(404, "Admin not found")
    return account


@router.get("/{username}/quota", response_model=QuotaSummary | None)
def get_quota(username: str, db: DBDep, admin: AdminDep):
    if not admin.is_sudo and username != admin.username:
        raise HTTPException(403, "Access denied")
    return quotas.summary(db, _account(db, username))


@router.put("/{username}/quota", response_model=QuotaSummary)
async def set_quota(
    username: str, settings: QuotaSettings, db: DBDep, admin: SudoAdminDep
):
    account = _account(db, username)
    quotas.configure(db, account, settings.model_dump())
    db.commit()
    reconcile_users(db, account.id)
    return quotas.summary(db, account)


@router.post("/{username}/quota/reset", response_model=QuotaSummary)
async def reset_quota(username: str, db: DBDep, admin: SudoAdminDep):
    account = _account(db, username)
    quotas.reset(db, account)
    db.commit()
    reconcile_users(db, account.id)
    return quotas.summary(db, account)


@router.get("", response_model=Page[AdminResponse])
def get_admins(db: DBDep, admin: SudoAdminDep, username: str | None = None):
    query = db.query(DBAdmin)
    if username:
        query = query.filter(DBAdmin.username.ilike(f"%{username}%"))
    return paginate(db, query, transformer=lambda rows: _with_quotas(db, rows))


@router.post("", response_model=Admin)
def create_admin(new_admin: AdminCreate, db: DBDep, admin: SudoAdminDep):
    try:
        dbadmin = crud.create_admin(db, new_admin)
    except sqlalchemy.exc.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Admin already exists")

    return dbadmin


@router.get("/current", response_model=Admin)
def get_current_admin(admin: AdminDep):
    return admin


@router.post("/token", response_model=Token)
def admin_token(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DBDep,
):
    # Databases may match names regardless of case, so count by the account
    # found. Unknown names are cut to bound the memory they can take.
    account = crud.get_admin(db, form_data.username)
    key = (
        _client_network(request.client.host if request.client else None),
        account.username if account else form_data.username[:64],
    )
    _count_login(key)

    if dbadmin := authenticate_admin(
        db, form_data.username, form_data.password
    ):
        with _failed_logins_lock:
            _failed_logins.pop(key, None)
        return Token(
            is_sudo=dbadmin.is_sudo,
            access_token=create_admin_token(
                form_data.username, is_sudo=dbadmin.is_sudo
            ),
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect username or password",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.get("/{username}", response_model=AdminResponse)
def get_admin(
    username: str,
    db: DBDep,
    admin: SudoAdminDep,
):
    dbadmin = _account(db, username)
    return _with_quotas(db, [dbadmin])[0]


@router.put("/{username}", response_model=AdminResponse)
async def modify_admin(
    username: str,
    modified_admin: AdminPartialModify,
    db: DBDep,
    admin: SudoAdminDep,
):
    dbadmin = _account(db, username)

    # If a sudoer admin wants to edit another sudoer
    if username != admin.username and dbadmin.is_sudo:
        raise HTTPException(
            status_code=403,
            detail="You're not allowed to edit another sudoers account. Use marzneshin-cli instead.",
        )

    was_sudo = dbadmin.is_sudo
    dbadmin = crud.update_admin(db, dbadmin, modified_admin)
    if was_sudo != dbadmin.is_sudo:
        reconcile_users(db, dbadmin.id)
    return _with_quotas(db, [dbadmin])[0]


@router.get("/{username}/services", response_model=Page[ServiceResponse])
def get_admin_services(username: str, db: DBDep, admin: SudoAdminDep):
    """
    Get user services
    """
    db_admin = _account(db, username)

    if db_admin.is_sudo or db_admin.all_services_access:
        query = db.query(Service)
    else:
        query = (
            db.query(Service)
            .join(Service.admins)
            .where(DBAdmin.id == db_admin.id)
        )

    return paginate(query)


@router.get("/{username}/users", response_model=Page[UserResponse])
def get_admin_users(username: str, db: DBDep, admin: SudoAdminDep):
    """
    Get user services
    """
    db_admin = _account(db, username)

    query = (
        db.query(User)
        .where(User.admin_id == db_admin.id)
        .filter(User.username.isnot(None))
    )

    return paginate(query)


@router.post("/{username}/disable_users", response_model=AdminResponse)
async def disable_users(username: str, db: DBDep, admin: SudoAdminDep):
    db_admin = _account(db, username)

    if db_admin.is_sudo and db_admin.username != admin.username:
        raise HTTPException(
            status_code=403,
            detail="You're not allowed.",
        )

    changed = []
    for user in crud.get_users(db, admin=db_admin, enabled=True):
        if user.activated:
            changed.append(user.id)
        user.enabled = False
        user.activated = False
    db.commit()
    await marznode.operations.resync_nodes(
        crud.get_users_node_ids(db, changed)
    )

    return _with_quotas(db, [db_admin])[0]


@router.post("/{username}/enable_users", response_model=AdminResponse)
async def enable_users(username: str, db: DBDep, admin: SudoAdminDep):
    db_admin = _account(db, username)

    if db_admin.is_sudo and db_admin.username != admin.username:
        raise HTTPException(
            status_code=403,
            detail="You're not allowed.",
        )

    changed = []
    for user in crud.get_users(db, admin=db_admin, enabled=False):
        user.enabled = True
        if user.is_active:
            changed.append(user.id)
            user.activated = True
    db.commit()
    await marznode.operations.resync_nodes(
        crud.get_users_node_ids(db, changed)
    )

    return _with_quotas(db, [db_admin])[0]


@router.delete("/{username}")
def remove_admin(username: str, db: DBDep, admin: SudoAdminDep):
    dbadmin = _account(db, username)

    if dbadmin.is_sudo:
        raise HTTPException(
            status_code=403,
            detail="You're not allowed to delete sudoers accounts. Use marzneshin-cli instead.",
        )

    try:
        crud.remove_admin(db, dbadmin)
    except crud.AdminHasUsers as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {}
