import functools
import hmac
import inspect
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import crud, User, GetDB
from app.db.models import Service
from app.models.admin import Admin, oauth2_scheme
from app.utils import auth
from app.utils.system import naive_utc


def get_db():
    with GetDB() as db:
        yield db


def releases_locks(route):
    """Roll back before an error leaves the route.

    The session closes later and needs the event loop for it. Another request
    waiting for the same row lock can block that loop."""
    signature = inspect.signature(route)

    @functools.wraps(route)
    async def wrapped(*args, **kwargs):
        try:
            return await route(*args, **kwargs)
        except Exception:
            signature.bind(*args, **kwargs).arguments["db"].rollback()
            raise

    return wrapped


def get_admin(
    db: Annotated[Session, Depends(get_db)],
    token: Annotated[str, Depends(oauth2_scheme)],
):
    # Read before the first query, or it would need a second connection.
    secret = auth.get_secret_key()
    payload = auth.get_admin_payload(token, secret)
    if not payload:
        return

    dbadmin = crud.get_admin(db, payload["username"])
    if not dbadmin:
        return

    if not hmac.compare_digest(
        payload["credential"],
        auth.credential_tag(dbadmin.hashed_password, secret),
    ):
        return

    if dbadmin.password_reset_at:
        created_at = payload.get("created_at")
        if not created_at or dbadmin.password_reset_at > created_at:
            return

    if not dbadmin.is_sudo and not dbadmin.enabled:
        return

    return Admin.model_validate(dbadmin)


def get_current_admin(admin: Annotated[Admin, Depends(get_admin)]):
    if not admin:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return admin


def get_db_admin(db: Session, admin: Admin):
    """The row of the signed-in admin, which can be gone by now."""
    dbadmin = crud.get_admin(db, admin.username)
    if not dbadmin or dbadmin.id != admin.id:
        return get_current_admin(None)
    return dbadmin


def sudo_admin(admin: Annotated[Admin, Depends(get_current_admin)]):
    if not admin.is_sudo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access Denied",
        )
    return admin


def get_subscription_user(
    username: str, key: str, db: Annotated[Session, Depends(get_db)]
):
    try:
        int(key, 16)
    except ValueError:
        raise HTTPException(status_code=404)

    db_user = crud.get_user(db, username)
    if db_user and db_user.key == key:
        return db_user
    else:
        raise HTTPException(status_code=404)


def get_user(
    username: str,
    admin: Annotated[Admin, Depends(get_current_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    db_user = crud.get_user(db, username)
    if not (admin.is_sudo or (db_user and db_user.admin_id == admin.id)):
        raise HTTPException(status_code=403, detail="You're not allowed")

    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    return db_user


def user_modification_access(
    admin: Annotated[Admin, Depends(get_current_admin)],
):
    if not admin.is_sudo and not admin.modify_users_access:
        raise HTTPException(status_code=403, detail="You're not allowed")


MAX_USAGE_RANGE = timedelta(days=400)


def _parse_date(value: str, name: str) -> datetime:
    try:
        return naive_utc(datetime.fromisoformat(value))
    except ValueError:
        raise HTTPException(
            status_code=422, detail=f"{name} is not a valid ISO 8601 date"
        )


def parse_end_date(end: str | None = None):
    now = datetime.utcnow()
    if not end:
        return now
    end_date = _parse_date(end, "end")
    if end_date - now > MAX_USAGE_RANGE:
        raise HTTPException(status_code=422, detail="end is too late")
    return end_date


def parse_start_date(
    end_date: Annotated[datetime, Depends(parse_end_date)],
    start: str | None = None,
):
    if not start:
        try:
            return end_date - timedelta(days=30)
        except OverflowError:
            raise HTTPException(status_code=422, detail="end is too early")
    start_date = _parse_date(start, "start")
    if end_date < start_date:
        raise HTTPException(status_code=422, detail="end is before start")
    if end_date - start_date > MAX_USAGE_RANGE:
        raise HTTPException(
            status_code=422,
            detail=f"The range is over {MAX_USAGE_RANGE.days} days",
        )
    return start_date


def get_service(id: int, db: Annotated[Session, Depends(get_db)]):
    service = crud.get_service(db, id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    return service


SubUserDep = Annotated[User, Depends(get_subscription_user)]
UserDep = Annotated[User, Depends(get_user)]
AdminDep = Annotated[Admin, Depends(get_current_admin)]
SudoAdminDep = Annotated[Admin, Depends(sudo_admin)]
DBDep = Annotated[Session, Depends(get_db)]
StartDateDep = Annotated[datetime, Depends(parse_start_date)]
EndDateDep = Annotated[datetime, Depends(parse_end_date)]
ModifyUsersAccess = Annotated[None, Depends(user_modification_access)]
ServiceDep = Annotated[Service, Depends(get_service)]
