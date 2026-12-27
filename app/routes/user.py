import asyncio
import logging
from enum import StrEnum

import sqlalchemy
from fastapi import APIRouter
from fastapi import HTTPException, Query
from fastapi_pagination.ext.sqlalchemy import paginate
from fastapi_pagination.links import Page

from app import marznode
from app.routes.cleanup import remove_expired
from app.routes.service import _service_page
from app.db import crud, User
from app.db.models import Service
from app.dependencies import (
    DBDep,
    AdminDep,
    SudoAdminDep,
    UserDep,
    StartDateDep,
    EndDateDep,
    ModifyUsersAccess,
    get_db_admin,
    releases_locks,
)
from app.models.notification import UserNotification
from app.models.service import ServiceResponse
from app.models.user import (
    UserCreate,
    UserModify,
    UserResponse,
    UserUsageSeriesResponse,
)
from app.notification import notify

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/users", tags=["User"])


class UsersSortingOptions(StrEnum):
    USERNAME = "username"
    USED_TRAFFIC = "used_traffic"
    DATA_LIMIT = "data_limit"
    EXPIRE_DATE = "expire_date"
    CREATED_AT = "created_at"


user_filters = [
    "username",
    "is_active",
    "activated",
    "expired",
    "data_limit_reached",
    "enabled",
    "owner_username",
]


def _lock_user(db, db_user, admin):
    """The user can have changed since the request was let in."""
    if not crud.lock_user(db, db_user):
        raise HTTPException(status_code=404, detail="User not found")
    if not admin.is_sudo and db_user.admin_id != admin.id:
        db.rollback()
        raise HTTPException(status_code=403, detail="You're not allowed")


@router.get("", response_model=Page[UserResponse])
def get_users(
    db: DBDep,
    admin: AdminDep,
    username: list[str] = Query(None),
    order_by: UsersSortingOptions = Query(None),
    descending: bool = Query(False),
    is_active: bool | None = Query(None),
    activated: bool | None = Query(None),
    expired: bool | None = Query(None),
    data_limit_reached: bool | None = Query(None),
    enabled: bool | None = Query(None),
    owner_username: str | None = Query(None),
):
    """
    Filters users based on the options
    """
    dbadmin = get_db_admin(db, admin)

    query = db.query(User).filter(User.removed == False)

    admin = dbadmin if not admin.is_sudo else None

    for name in user_filters:
        value = locals().get(name)
        if value is not None:
            if name == "username":
                if len(username) > 1:
                    query = query.filter(User.username.in_(username))
                else:
                    query = query.filter(
                        User.username.ilike(f"%{username[0]}%")
                    )
            elif name == "owner_username":
                if not dbadmin.is_sudo:
                    raise HTTPException(403, "You're not allowed.")
                filter_admin = crud.get_admin(db, value)
                if not filter_admin:
                    raise HTTPException(404, "owner_username not found.")
                query = query.filter(User.admin_id == filter_admin.id)
            else:
                query = query.filter(getattr(User, name) == value)

    if admin:
        query = query.filter(User.admin == admin)

    if order_by:
        order_column = getattr(User, order_by)
        if descending:
            order_column = order_column.desc()
        query = query.order_by(order_column)

    return paginate(db, query)


@router.post("", response_model=UserResponse)
@releases_locks
async def add_user(
    new_user: UserCreate,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Add a new user

    - **username** must have 3 to 32 characters and is allowed to contain a-z, 0-9, and underscores in between
    - **expire_date** must be a datetime
    - **data_limit** must be in Bytes, e.g. 1073741824B = 1GB
    - **services** list of service ids
    """

    if new_user.protected_from_cleanup and not admin.is_sudo:
        raise HTTPException(
            403, "Only sudo admins can change cleanup protection"
        )

    try:
        db_user = crud.create_user(
            db,
            new_user,
            admin=get_db_admin(db, admin),
            allowed_services=(
                admin.service_ids
                if not admin.is_sudo and not admin.all_services_access
                else None
            ),
        )
    except sqlalchemy.exc.IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="User already exists")

    user = UserResponse.model_validate(db_user)
    marznode.operations.update_user(user=db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.user_created, user=user, by=admin
        )
    )

    logger.info("New user `%s` added", db_user.username)
    return user


@router.post("/reset")
@releases_locks
async def reset_users_data_usage(db: DBDep, admin: SudoAdminDep):
    """
    Reset all users data usage,
    You will need to restart for this to take effect for now
    """
    dbadmin = get_db_admin(db, admin)
    crud.reset_all_users_data_usage(db=db, admin=dbadmin)
    return {}


@router.delete("/expired")
@releases_locks
async def delete_expired(
    passed_time: int,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """Remove eligible accounts expired for at least passed_time seconds."""
    return await remove_expired(db, admin, passed_time)


@router.get("/{username}", response_model=UserResponse)
def get_user(db_user: UserDep):
    """
    Get users information
    """
    return db_user


@router.put("/{username}", response_model=UserResponse)
@releases_locks
async def modify_user(
    db_user: UserDep,
    modifications: UserModify,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Modify a user

    - set **data_limit** to 0 to make the user unlimited in data, null for no change
    """
    _lock_user(db, db_user, admin)
    if not admin.is_sudo and modifications.protected_from_cleanup is not None:
        if (
            modifications.protected_from_cleanup
            != db_user.protected_from_cleanup
        ):
            raise HTTPException(
                403, "Only sudo admins can change cleanup protection"
            )
        modifications = modifications.model_copy(
            update={"protected_from_cleanup": None}
        )

    active_before = db_user.is_active
    activated_before = db_user.activated
    old_inbounds = {(i.node_id, i.protocol, i.tag) for i in db_user.inbounds}
    new_user = crud.update_user(
        db,
        db_user,
        modifications,
        allowed_services=(
            admin.service_ids
            if not admin.is_sudo and not admin.all_services_access
            else None
        ),
    )
    active_after = new_user.is_active
    new_inbounds = {(i.node_id, i.protocol, i.tag) for i in new_user.inbounds}

    inbound_change = old_inbounds != new_inbounds

    # An inactive user can still be on the nodes until the next review, which
    # only knows the new inbounds. So the old nodes must be told here.
    if inbound_change or active_before != active_after:
        marznode.operations.update_user(
            new_user, old_inbounds, remove=not active_after
        )
        db_user.activated = active_after
        db.commit()

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.user_updated,
            user=UserResponse.model_validate(db_user),
            by=admin,
        )
    )

    logger.info("User `%s` modified", db_user.username)

    if active_before != active_after or (
        activated_before and not db_user.activated
    ):
        action = (
            UserNotification.Action.user_activated
            if active_after
            else UserNotification.Action.user_deactivated
        )

        asyncio.ensure_future(
            notify(
                action=action,
                user=UserResponse.model_validate(db_user),
                by=admin,
            )
        )

        logger.info(
            "User `%s` activation changed from `%s` to `%s`",
            db_user.username,
            active_before,
            active_after,
        )

    return db_user


@router.delete("/{username}")
@releases_locks
async def remove_user(
    db_user: UserDep,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Remove a user
    """
    _lock_user(db, db_user, admin)
    marznode.operations.update_user(db_user, remove=True)

    deleted_username = db_user.username
    crud.remove_user(db, db_user)

    db_user.username = deleted_username
    user = UserResponse.model_validate(db_user)
    db.expunge(db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.user_deleted, user=user, by=admin
        )
    )

    logger.info("User %s deleted", db_user.username)
    return {}


@router.get("/{username}/services", response_model=Page[ServiceResponse])
def get_user_services(user: UserDep, db: DBDep, admin: AdminDep):
    """
    Get user services
    """

    query = (
        db.query(Service)
        .join(Service.users)
        .where(User.username == user.username)
    )

    if not admin.is_sudo and not admin.all_services_access:
        query = query.filter(Service.id.in_(admin.service_ids))

    return paginate(
        query, transformer=lambda rows: _service_page(db, rows, admin)
    )


@router.post("/{username}/reset", response_model=UserResponse)
@releases_locks
async def reset_user_data_usage(
    db_user: UserDep,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Reset user data usage
    """
    _lock_user(db, db_user, admin)
    was_active = db_user.is_active
    db_user = crud.reset_user_data_usage(db, db_user)

    if db_user.is_active and not was_active:
        marznode.operations.update_user(db_user)
        db_user.activated = True
        db.commit()

    user = UserResponse.model_validate(db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.data_usage_reset,
            user=user,
            by=admin,
        )
    )

    logger.info("User `%s`'s usage was reset", db_user.username)

    return user


@router.post("/{username}/enable", response_model=UserResponse)
@releases_locks
async def enable_user(
    db_user: UserDep,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Enables a user
    """
    _lock_user(db, db_user, admin)
    if db_user.enabled:
        raise HTTPException(409, "User is already enabled")

    db_user.enabled = True

    if db_user.is_active:
        db_user.activated = True
        marznode.operations.update_user(db_user)

    db.commit()

    user = UserResponse.model_validate(db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.user_enabled, user=user, by=admin
        )
    )

    logger.info("User `%s` has been enabled", db_user.username)

    return user


@router.post("/{username}/disable", response_model=UserResponse)
@releases_locks
async def disable_user(
    db_user: UserDep,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Disables a user
    """
    _lock_user(db, db_user, admin)
    if not db_user.enabled:
        raise HTTPException(409, "User is not enabled")
    db_user.enabled = False
    db_user.activated = False
    db.commit()

    marznode.operations.update_user(db_user, remove=True)

    user = UserResponse.model_validate(db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.user_disabled, user=user, by=admin
        )
    )

    logger.info("User `%s` has been disabled", db_user.username)

    return user


@router.post("/{username}/revoke_sub", response_model=UserResponse)
@releases_locks
async def revoke_user_subscription(
    db_user: UserDep,
    db: DBDep,
    admin: AdminDep,
    modify_access: ModifyUsersAccess,
):
    """
    Revoke users subscription (Subscription link and proxies)
    """
    _lock_user(db, db_user, admin)
    db_user = crud.revoke_user_sub(db, db_user)

    if db_user.is_active:
        marznode.operations.update_user(db_user, remove=True)
        marznode.operations.update_user(db_user)

    user = UserResponse.model_validate(db_user)

    asyncio.ensure_future(
        notify(
            action=UserNotification.Action.subscription_revoked,
            user=user,
            by=admin,
        )
    )

    logger.info("User %s subscription revoked", db_user.username)

    return user


@router.get("/{username}/usage", response_model=UserUsageSeriesResponse)
def get_user_usage(
    db: DBDep, db_user: UserDep, start_date: StartDateDep, end_date: EndDateDep
):
    """
    Get users usage
    """

    return crud.get_user_usages(db, db_user, start_date, end_date)


@router.put("/{username}/set-owner", response_model=UserResponse)
@releases_locks
async def set_owner(
    username: str, admin_username: str, db: DBDep, admin: SudoAdminDep
):
    db_user = crud.get_user(db, username)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    new_admin = crud.get_admin(db, username=admin_username)
    if not new_admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    _lock_user(db, db_user, admin)
    db_user = crud.set_owner(db, db_user, new_admin)
    if db_user.activated != db_user.is_active:
        db_user.activated = db_user.is_active
        db.commit()
        marznode.operations.update_user(db_user, remove=not db_user.activated)
    user = UserResponse.model_validate(db_user)

    logger.info(
        "`%s`'s owner successfully set to `%s`", user.username, admin.username
    )

    return user
