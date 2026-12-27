import re
from datetime import datetime, timezone
from typing import Annotated, Literal

import bcrypt
from fastapi.security import OAuth2PasswordBearer
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/admins/token"
)  # Admin view url


def _validate_password(password: str) -> str:
    if "\x00" in password or len(password) > 4096:
        raise ValueError("Invalid password")
    return password


# Only for passwords being set. Login still accepts older, shorter ones.
NewPassword = Annotated[
    str, Field(min_length=8), AfterValidator(_validate_password)
]


def _password_bytes(password: str) -> bytes:
    # Preserve the old bcrypt boundary, even inside a UTF-8 character.
    return password.encode("utf-8")[:72]


def _hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12, prefix=b"2b")
    return bcrypt.hashpw(_password_bytes(password), salt).decode("ascii")


class Token(BaseModel):
    access_token: str
    is_sudo: bool
    token_type: str = "bearer"


class InvalidAdmin(ValueError):
    """An edit would leave an admin with settings that contradict."""


class Admin(BaseModel):
    id: int | None = None
    username: str
    is_sudo: bool
    enabled: bool = True
    all_services_access: bool = False
    modify_users_access: bool = True
    service_ids: list = []
    subscription_url_prefix: str = ""
    model_config = ConfigDict(from_attributes=True)


class AdminCreate(Admin):
    password: NewPassword

    @property
    def hashed_password(self):
        return _hash_password(self.password)


class QuotaSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["actual", "allocated"]
    traffic_limit: int | None = Field(gt=0, le=2**63 - 1)
    user_limit: int | None = Field(gt=0, le=2**31 - 1)
    expires_at: datetime | None
    monthly: bool
    warning_percent: int = Field(ge=1, le=100)

    @field_validator("expires_at")
    @classmethod
    def normalize_expiry(cls, value):
        if value is not None and value.tzinfo:
            return value.astimezone(timezone.utc)
        return value


class QuotaSummary(QuotaSettings):
    used_traffic: int
    reserved_traffic: int
    user_count: int
    status: Literal["active", "warning", "limited", "expired", "capacity"]


class AdminResponse(Admin):
    id: int
    users_data_usage: int
    quota: QuotaSummary | None = Field(
        default=None, validation_alias="quota_summary"
    )


class AdminPartialModify(Admin):
    password: NewPassword | None = None
    username: str | None = None
    is_sudo: bool | None = None
    enabled: bool | None = None
    all_services_access: bool | None = None
    modify_users_access: bool | None = None
    service_ids: list | None = None
    subscription_url_prefix: str | None = None

    @property
    def hashed_password(self) -> str | None:
        if self.password is None:
            return None
        return _hash_password(self.password)


class AdminInDB(Admin):
    hashed_password: str

    def verify_password(self, plain_password: str) -> bool:
        try:
            secret = _password_bytes(_validate_password(plain_password))
            stored = self.hashed_password.encode("ascii")
            if stored.startswith(b"$2$"):
                # Passlib emulated the original bcrypt variant without
                # a terminating NUL by cycling the input over 72 bytes.
                secret = (secret * 72)[:72]
                stored = b"$2a$" + stored[3:]
            # Reject malformed database values before invoking native bcrypt.
            if not re.fullmatch(
                rb"\$2[aby]\$(?:0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}",
                stored,
            ):
                return False
            return bcrypt.checkpw(secret, stored)
        except ValueError:
            return False
