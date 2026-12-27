import secrets
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    ConfigDict,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.utils.keygen import gen_uuid
from app.utils.system import naive_utc

USERNAME_REGEXP = r"^\w{3,32}$"
# Limits for requests. Stored rows can hold older values outside of them.
MAX_USAGE_DURATION = 100 * 365 * 24 * 60 * 60
MAX_DATA_LIMIT = 2**50


class UserStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class UserDataUsageResetStrategy(StrEnum):
    no_reset = "no_reset"
    day = "day"
    week = "week"
    month = "month"
    year = "year"


class UserExpireStrategy(StrEnum):
    NEVER = "never"
    FIXED_DATE = "fixed_date"
    START_ON_FIRST_USE = "start_on_first_use"


def expiry_error(strategy, expire_date, usage_duration) -> str | None:
    """Why this combination cannot be saved, or None if it can."""
    if strategy == UserExpireStrategy.START_ON_FIRST_USE:
        if not usage_duration or usage_duration < 0:
            return "User expire_strategy cannot be start_on_first_use without a valid usage_duration."
    elif strategy == UserExpireStrategy.FIXED_DATE and not expire_date:
        return "User expire_strategy cannot be fixed_date without a valid expire date."
    return None


class InvalidExpiry(ValueError):
    """An edit would leave a user without a usable expiry."""


class User(BaseModel):
    """Also loads stored rows, so it must not refuse old values. Checks for
    new values belong to UserCreate."""

    id: int | None = None
    username: Annotated[
        str, StringConstraints(to_lower=True, pattern=USERNAME_REGEXP)
    ]
    expire_strategy: UserExpireStrategy
    expire_date: datetime | None = Field(None)
    usage_duration: int | None = None
    activation_deadline: datetime | None = Field(None)
    key: str = Field(default_factory=lambda: secrets.token_hex(16))
    data_limit: int | None = None
    data_limit_reset_strategy: UserDataUsageResetStrategy = (
        UserDataUsageResetStrategy.no_reset
    )
    note: Annotated[str, Field(max_length=500)] | None = None
    sub_updated_at: datetime | None = Field(None)
    sub_last_user_agent: str | None = Field(None)
    online_at: datetime | None = Field(None)

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def normalize_expiry(self):
        if self.expire_strategy == UserExpireStrategy.START_ON_FIRST_USE:
            # Set expire_date to None if expire_strategy is START_ON_FIRST_USE
            self.expire_date = None

        elif self.expire_strategy == UserExpireStrategy.FIXED_DATE:
            # Set usage_duration and activation_deadline to None if expire_strategy is FIXED_DATE
            self.usage_duration = None
            self.activation_deadline = None

        elif self.expire_strategy == UserExpireStrategy.NEVER:
            # Set expire_date, usage_duration and activation_deadline to None if expire_strategy is NEVER
            self.expire_date = None
            self.usage_duration = None
            self.activation_deadline = None

        return self


def _check_key(key: str) -> str:
    gen_uuid(key)  # with the plain algorithm the key itself is the UUID
    return key


class UserCreate(User):
    # Subscription links accept hexadecimal keys only.
    key: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9a-fA-F]{1,64}$"),
        AfterValidator(_check_key),
    ] = Field(default_factory=lambda: secrets.token_hex(16))
    usage_duration: int | None = Field(
        ge=1,
        le=MAX_USAGE_DURATION,
        default=None,
        description="usage_duration can be from 1 second to 100 years",
    )
    data_limit: int | None = Field(
        ge=0,
        le=MAX_DATA_LIMIT,
        default=None,
        description="data_limit can be from 0 (unlimited) to 2**50 bytes",
    )
    protected_from_cleanup: bool = False
    service_ids: list[int] = Field([])
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "username": "user1234",
                "service_ids": [1, 2, 3],
                "expire_strategy": "start_on_first_use",
                "usage_duration": 86400 * 14,
                "activation_deadline": "2024-11-03T20:30:00",
                "data_limit": 0,
                "data_limit_reset_strategy": "no_reset",
                "note": "",
            }
        }
    )

    @field_validator("expire_date", "activation_deadline")
    @classmethod
    def dates_in_utc(cls, value: datetime | None) -> datetime | None:
        return naive_utc(value) if value else value

    @model_validator(mode="after")
    def validate_expiry(self):
        error = expiry_error(
            self.expire_strategy, self.expire_date, self.usage_duration
        )
        if error:
            raise ValueError(error)
        return self


class UserModify(UserCreate):
    # Ignored on update, so clients may send an old user's key back.
    key: str = Field(default_factory=lambda: secrets.token_hex(16))
    protected_from_cleanup: bool | None = None
    service_ids: list[int] | None = Field(None)
    data_limit_reset_strategy: UserDataUsageResetStrategy | None = Field(None)
    expire_strategy: UserExpireStrategy | None = Field(None)
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "username": "mammad1234",
                "service_ids": [1, 2, 3],
                "expire_strategy": "fixed_date",
                "expire_date": "2023-11-03T20:30:00",
                "data_limit": 0,
                "data_limit_reset_strategy": "no_reset",
                "note": "",
            }
        }
    )


class UserResponse(User):
    protected_from_cleanup: bool = False
    disabled_since: datetime | None = None
    limited_since: datetime | None = None
    id: int
    activated: bool
    is_active: bool
    expired: bool
    data_limit_reached: bool
    enabled: bool
    used_traffic: int
    lifetime_used_traffic: int
    sub_revoked_at: datetime | None
    created_at: datetime
    service_ids: list[int]
    subscription_url: str
    owner_username: str | None
    traffic_reset_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class UserNodeUsageSeries(BaseModel):
    node_id: int | None = None
    node_name: str
    usages: list[tuple[int, int]]  # list[UserUsage]


class UserUsageSeriesResponse(BaseModel):
    username: str
    node_usages: list[UserNodeUsageSeries]
    total: int
