import logging
from time import perf_counter_ns
from traceback import walk_stack

from sqlalchemy import create_engine, event, make_url
from sqlalchemy.pool import QueuePool
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker

from app.config.env import (
    SQLALCHEMY_DATABASE_URL,
    SQLALCHEMY_CONNECTION_POOL_SIZE,
    SQLALCHEMY_CONNECTION_MAX_OVERFLOW,
    SQLALCHEMY_SLOW_QUERY_MS,
)

logger = logging.getLogger(__name__)


def _query_source():
    # Locate application code only on the slow path. Never log file paths.
    for frame, line in walk_stack(None):
        module = frame.f_globals.get("__name__") or ""
        if module.startswith("app.") and module != __name__:
            return f"{module}.{frame.f_code.co_name}:{line}"
    return "unknown"


def monitor_slow_queries(engine, threshold_ms: int):
    if threshold_ms <= 0:
        return
    threshold_ns = threshold_ms * 1_000_000

    @event.listens_for(engine, "before_cursor_execute")
    def start(conn, cursor, statement, params, context, many):
        context._panel_started_ns = perf_counter_ns()

    @event.listens_for(engine, "after_cursor_execute")
    def finish(conn, cursor, statement, params, context, many):
        elapsed = perf_counter_ns() - context._panel_started_ns
        if elapsed < threshold_ns:
            return
        # A statement can start with a comment containing sensitive data.
        words = statement[:16].split(None, 1)
        verb = words[0].upper() if words else "OTHER"
        if verb not in {"SELECT", "INSERT", "UPDATE", "DELETE", "WITH"}:
            verb = "OTHER"
        logger.warning(
            "Slow query: %s %s %.1f ms at %s",
            engine.dialect.name,
            verb,
            elapsed / 1_000_000,
            _query_source(),
        )


IS_SQLITE = SQLALCHEMY_DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    _url = make_url(SQLALCHEMY_DATABASE_URL)
    # An in-memory database has one connection per thread and no overflow.
    _pooled = _url.get_dialect().get_pool_class(_url) is QueuePool
    _pool_args = (
        {"max_overflow": SQLALCHEMY_CONNECTION_MAX_OVERFLOW} if _pooled else {}
    )
    engine = create_engine(
        _url,
        connect_args={"check_same_thread": False},
        **_pool_args,
        # echo=True
    )
else:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        pool_size=SQLALCHEMY_CONNECTION_POOL_SIZE,
        max_overflow=SQLALCHEMY_CONNECTION_MAX_OVERFLOW,
        pool_recycle=3600,
        pool_timeout=10,
    )

monitor_slow_queries(engine, SQLALCHEMY_SLOW_QUERY_MS)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
