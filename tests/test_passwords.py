from unittest.mock import Mock

import bcrypt
import pytest
from pydantic import ValidationError

from app.db import crud
from app.db.models import Admin, Service
from app.models.admin import AdminCreate, AdminInDB, AdminPartialModify


# Synthetic Passlib 1.7.4 vectors with a fixed salt and low test cost.
LEGACY = "$2b$04$......................IUQFNetTDY5MljVRv1mmxi6w7oVvfYK"
LEGACY_LONG = "$2b$04$.......................PGsUzZfRvM8u0Jz0v9jcGJWnkRDiRK"
LEGACY_2 = "$2$04$......................wjxVCBkylntpb7eI8eZCGyi1oZAbqMu"


@pytest.mark.parametrize(
    "stored", [LEGACY_2, "$2a$" + LEGACY[4:], LEGACY, "$2y$" + LEGACY[4:]]
)
def test_existing_admin_passwords_verify_without_rehashing(stored):
    admin = AdminInDB(username="sample", is_sudo=True, hashed_password=stored)
    assert admin.verify_password("synthetic-تست")
    assert not admin.verify_password("wrong")
    assert admin.hashed_password == stored


def test_legacy_truncation_uses_utf8_bytes_even_inside_a_character():
    admin = AdminInDB(
        username="sample", is_sudo=False, hashed_password=LEGACY_LONG
    )
    prefix = "a" * 71
    assert admin.verify_password(prefix + "م" + "tail")
    assert admin.verify_password(prefix + "م" + "other")
    assert not admin.verify_password(prefix + "b")


def test_create_and_modify_keep_the_rollback_format():
    password = "a" * 71 + "م" + "tail"
    created = AdminCreate(
        username="sample", is_sudo=False, password=password
    ).hashed_password
    updated = AdminPartialModify(password=password).hashed_password
    assert created != updated
    for stored in (created, updated):
        assert stored.startswith("$2b$12$")
        assert bcrypt.checkpw(password.encode()[:72], stored.encode())
    assert AdminPartialModify(enabled=False).hashed_password is None


@pytest.mark.parametrize(
    "password", ["a" * 71 + "م\0suffix", "a" * 71 + "م" + "x" * 4025]
)
def test_invalid_passwords_are_rejected_on_write_and_login(password):
    with pytest.raises(ValidationError):
        AdminCreate(username="sample", is_sudo=True, password=password)
    with pytest.raises(ValidationError):
        AdminPartialModify(password=password)
    # These would both verify if validation ran only after truncation.
    admin = AdminInDB(
        username="sample", is_sudo=True, hashed_password=LEGACY_LONG
    )
    assert not admin.verify_password(password)


@pytest.mark.parametrize("stored", ["", "invalid", "$2b$12$invalid"])
def test_unusable_stored_hash_fails_closed(stored):
    admin = AdminInDB(username="sample", is_sudo=True, hashed_password=stored)
    assert not admin.verify_password("synthetic-تست")


def test_partial_admin_updates_preserve_omitted_fields():
    db = Mock()
    service = Service(name="example")
    admin = Admin(
        username="sample",
        hashed_password=LEGACY,
        is_sudo=True,
        enabled=False,
        services=[service],
        modify_users_access=False,
    )
    crud.update_admin(
        db, admin, AdminPartialModify(is_sudo=False, password=None)
    )
    assert not admin.is_sudo
    assert admin.hashed_password == LEGACY
    assert admin.password_reset_at is None

    updated = crud.update_admin(
        db, admin, AdminPartialModify(password="changed-password")
    )
    assert updated.password_reset_at is not None
    assert bcrypt.checkpw(b"changed-password", updated.hashed_password.encode())
    assert not updated.is_sudo
    assert not updated.enabled
    assert not updated.modify_users_access
    assert updated.services == [service]
