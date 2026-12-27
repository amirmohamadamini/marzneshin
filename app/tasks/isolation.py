import logging
from contextlib import contextmanager

logger = logging.getLogger(__name__)


@contextmanager
def isolated(db, task: str, record_id: int):
    """Keep a failure for one record from stopping a job for all others.

    The failed record is rolled back and the job continues. Commit each
    record inside the block, or the rollback also drops earlier ones."""
    try:
        yield
    except Exception as exc:
        db.rollback()
        # Details can contain user data.
        logger.error(
            "%s failed for id %s (%s)", task, record_id, type(exc).__name__
        )
