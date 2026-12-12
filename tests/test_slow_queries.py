from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import base, crud
from app.db.models import JWT


def test_disabled_monitor_skips_clock(monkeypatch):
    engine = create_engine("sqlite://")
    clock = Mock()
    monkeypatch.setattr(base, "perf_counter_ns", clock)
    base.monitor_slow_queries(engine, 0)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT 1").scalar() == 1
    clock.assert_not_called()


def test_threshold_and_redaction_after_error(monkeypatch, caplog):
    engine = create_engine("sqlite://")
    base.monitor_slow_queries(engine, 10)
    ticks = iter([0, 20_000_000, 29_999_999, 30_000_000, 40_000_000])
    monkeypatch.setattr(base, "perf_counter_ns", ticks.__next__)
    with engine.connect() as conn:
        with pytest.raises(OperationalError):
            conn.exec_driver_sql("SELECT * FROM missing_table")
        conn.exec_driver_sql("SELECT 1")
        conn.exec_driver_sql(
            "/* private comment */ SELECT ?, 'private literal'",
            ("private parameter",),
        )
    assert caplog.messages == ["Slow query: sqlite OTHER 10.0 ms at unknown"]


def test_slow_query_identifies_application_caller(monkeypatch, caplog):
    engine = create_engine("sqlite://")
    JWT.__table__.create(engine)
    with Session(engine) as db:
        db.add(JWT(secret_key="example"))
        db.commit()
    base.monitor_slow_queries(engine, 1)
    ticks = iter([0, 2_000_000])
    monkeypatch.setattr(base, "perf_counter_ns", ticks.__next__)
    with Session(engine) as db:
        assert crud.get_jwt_secret_key(db) == "example"
    assert len(caplog.messages) == 1
    assert caplog.messages[0].startswith(
        "Slow query: sqlite SELECT 2.0 ms at app.db.crud.get_jwt_secret_key:"
    )
