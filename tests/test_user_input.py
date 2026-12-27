"""User keys and dates as the API accepts them."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.config.env import AuthAlgorithm
from app.models.user import (
    MAX_DATA_LIMIT,
    MAX_USAGE_DURATION,
    User,
    UserCreate,
    UserModify,
    UserResponse,
)
from app.utils import keygen, share

HEX = "0123456789abcdefABCDEF0123456789"


def create(**values):
    return UserCreate(
        username="alice", **{"expire_strategy": "never", **values}
    )


@pytest.mark.parametrize("key", ["a", "F0", HEX, "ab" * 32])
def test_hexadecimal_keys_of_any_length_get_credentials(key):
    assert create(key=key).key == key
    assert keygen.gen_uuid(key) and keygen.gen_password(key)


@pytest.mark.parametrize(
    "key", ["", "xyz", "0x1f", "a_b", " ab", "ab\n", "ab" * 32 + "a"]
)
def test_other_keys_are_refused_for_new_users(key):
    with pytest.raises(ValidationError):
        create(key=key)


def test_plain_algorithm_needs_a_uuid_key(monkeypatch):
    monkeypatch.setattr(
        keygen, "AUTH_GENERATION_ALGORITHM", AuthAlgorithm.PLAIN
    )
    assert create(key=HEX).key == HEX
    assert create().key  # the generated default
    with pytest.raises(ValidationError):
        create(key="abc")


def test_old_keys_can_still_be_read_and_sent_back():
    old = "not-hexadecimal"
    assert UserModify(username="alice", key=old).key == old
    user = UserResponse(
        id=1,
        username="alice",
        key=old,
        expire_strategy="never",
        activated=True,
        is_active=True,
        expired=False,
        data_limit_reached=False,
        enabled=True,
        used_traffic=0,
        lifetime_used_traffic=0,
        sub_revoked_at=None,
        created_at=datetime(2026, 1, 1),
        service_ids=[],
        subscription_url="",
        owner_username=None,
        traffic_reset_at=None,
    )
    assert user.key == old


def test_wireguard_helpers_are_gone():
    assert not hasattr(share, "calculate_client_address")
    assert not hasattr(keygen, "generate_curve25519_pbk")


@pytest.mark.parametrize("model", [UserCreate, UserModify])
@pytest.mark.parametrize(
    "sent",
    [
        "2026-03-01T12:00:00",
        "2026-03-01T12:00:00Z",
        "2026-03-01T15:30:00+03:30",
        datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
    ],
)
def test_dates_are_stored_as_naive_utc(model, sent):
    expected = datetime(2026, 3, 1, 12)
    fixed = model(
        username="alice", expire_strategy="fixed_date", expire_date=sent
    )
    assert fixed.expire_date == expected
    on_hold = model(
        username="alice",
        expire_strategy="start_on_first_use",
        usage_duration=3600,
        activation_deadline=sent,
    )
    assert on_hold.activation_deadline == expected


def test_date_outside_the_utc_range_is_a_validation_error():
    with pytest.raises(ValidationError):
        create(
            expire_strategy="fixed_date",
            expire_date="0001-01-01T00:00:00+03:30",
        )


def test_request_limits():
    on_hold = {"expire_strategy": "start_on_first_use"}
    for value in (1, MAX_USAGE_DURATION):
        assert create(**on_hold, usage_duration=value).usage_duration == value
    for value in (0, -1, MAX_USAGE_DURATION + 1):
        with pytest.raises(ValidationError):
            create(**on_hold, usage_duration=value)
        with pytest.raises(ValidationError):
            UserModify(username="alice", usage_duration=value)
    assert create(data_limit=0).data_limit == 0
    assert create(data_limit=MAX_DATA_LIMIT).data_limit == MAX_DATA_LIMIT
    for value in (-1, MAX_DATA_LIMIT + 1):
        with pytest.raises(ValidationError):
            create(data_limit=value)


@pytest.mark.parametrize(
    "values",
    [
        {"expire_strategy": "start_on_first_use"},
        {"expire_strategy": "fixed_date"},
    ],
)
def test_expiry_needs_its_value(values):
    for model in (UserCreate, UserModify):
        with pytest.raises(ValidationError):
            model(username="alice", **values)


@pytest.mark.parametrize(
    "values",
    [
        {"expire_strategy": "start_on_first_use", "usage_duration": None},
        {"expire_strategy": "start_on_first_use", "usage_duration": -5},
        {"expire_strategy": "start_on_first_use", "usage_duration": 2**62},
        {"expire_strategy": "fixed_date", "expire_date": None},
        {"expire_strategy": "never", "data_limit": 2**62},
    ],
)
def test_stored_users_load_with_any_expiry_and_limit(values):
    assert User(username="alice", **values).username == "alice"
