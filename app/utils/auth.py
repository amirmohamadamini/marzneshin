import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Union

import jwt

from app.config import get_secret_key
from app.config.env import JWT_ACCESS_TOKEN_EXPIRE_MINUTES


def credential_tag(hashed_password: str | None, secret: str) -> str:
    """Identify a stored password without revealing anything about it."""
    message = f"admin-credential:{hashed_password or ''}"
    return hmac.new(
        secret.encode(), message.encode(), hashlib.sha256
    ).hexdigest()[:32]


def create_admin_token(
    username: str, hashed_password: str | None, is_sudo=False
) -> str:
    """Pass the stored password that the login was checked against. The token
    ends when another one is stored."""
    secret = get_secret_key()
    data = {
        "cred": credential_tag(hashed_password, secret),
        "sub": username,
        "access": "sudo" if is_sudo else "admin",
        "iat": datetime.utcnow(),
    }
    if JWT_ACCESS_TOKEN_EXPIRE_MINUTES > 0:
        expire = datetime.utcnow() + timedelta(
            minutes=JWT_ACCESS_TOKEN_EXPIRE_MINUTES
        )
        data["exp"] = expire
    encoded_jwt = jwt.encode(data, secret, algorithm="HS256")
    return encoded_jwt


def get_admin_payload(token: str, secret: str) -> Union[dict, None]:
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return

    username: str = payload.get("sub")
    access: str = payload.get("access")
    if not username or access not in ("admin", "sudo"):
        return
    try:
        created_at = datetime.utcfromtimestamp(payload["iat"])
    except KeyError:
        created_at = None

    return {
        "username": username,
        "is_sudo": access == "sudo",
        "created_at": created_at,
        "credential": payload.get("cred") or "",
    }
