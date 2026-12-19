"""Read-only validation and native SQLite snapshots for the stable panel."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

DRAIN = """import asyncio
from app.tasks.record_usages import drain_pending_usage
raise SystemExit(bool(asyncio.run(drain_pending_usage())))
"""
UPSTREAM = "57eba0a293f2"
TARGET = "61b7ca2de5f4"

TABLES = (
    "admins users services nodes backends inbounds hosts host_chains "
    "admins_services users_services inbounds_services hosts_services "
    "system jwt tls node_user_usages node_usages settings"
).split()


def _open(path):
    return sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro", uri=True
    )


def check(path, revision=UPSTREAM):
    with closing(_open(path)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        versions = db.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall()
        if versions not in ([(UPSTREAM,)], [(TARGET,)]) or (
            revision and versions != [(revision,)]
        ):
            raise RuntimeError("Unexpected SQLite schema revision.")
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise RuntimeError(
                "SQLite integrity or relationship check failed."
            )
        counts = {
            table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            for table in TABLES
        }
        if (
            counts["jwt"] != 1
            or counts["tls"] != 1
            or not db.execute(
                "SELECT 1 FROM jwt WHERE length(secret_key)"
            ).fetchone()
            or not db.execute(
                "SELECT 1 FROM tls WHERE length(key) AND length(certificate)"
            ).fetchone()
        ):
            raise RuntimeError(
                "Missing or ambiguous signing or TLS credentials."
            )
        if db.execute(
            """SELECT 1 FROM inbounds WHERE protocol IS NULL OR protocol NOT IN
               ('VMess','VLESS','Trojan','Shadowsocks','Shadowsocks2022')
               UNION ALL SELECT 1 FROM hosts WHERE inbound_id IS NULL AND
               (host_protocol IS NULL OR lower(host_protocol) NOT IN
               ('vmess','vless','trojan','shadowsocks','shadowsocks2022'))
               LIMIT 1"""
        ).fetchone():
            raise RuntimeError(
                "Move unsupported inbounds or hosts before switching."
            )
        return counts


def backup(path, destination, revision=UPSTREAM):
    """Create a new private snapshot, including committed WAL data."""
    with closing(_open(path)) as source:
        os.close(
            os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        )
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target)
    return check(destination, revision)


class SQLite:
    storage = cid = None

    def __init__(self, path, image, docker):
        self.path, self.image, self.docker = path, image, docker
        if not path.is_file() or path.is_symlink():
            raise RuntimeError("Check the SQLite database path.")
        self.size = path.stat().st_size

    def check(self, revision):
        return check(self.path, revision)

    def backup(self, folder):
        return backup(self.path, folder / "snapshot.sqlite3", None)

    def _convert(self, folder, target):
        def run(*command):
            self.docker(
                "run",
                "--rm",
                "--log-driver=none",
                "--pull",
                "never",
                "--network",
                "none",
                "-v",
                f"{folder}:/stage",
                "-e",
                "SQLALCHEMY_DATABASE_URL=sqlite:////stage/snapshot.sqlite3",
                self.image,
                *command,
            )

        path = folder / "snapshot.sqlite3"
        if target == UPSTREAM:
            run("python", "-c", DRAIN)
        counts = check(path, None)
        run("alembic", "upgrade" if target == TARGET else "downgrade", target)
        if check(path, target) != counts:
            raise RuntimeError(
                "SQLite record counts changed during conversion."
            )

    def stage(self, folder):
        self._convert(folder, TARGET)
        self._convert(folder, UPSTREAM)
        return check(folder / "snapshot.sqlite3")

    def _apply(self, source, target):
        # Alembic only touches a disposable copy. SQLite commits the entire
        # converted database in one backup transaction, preserving file mode.
        identity = self.path.stat()
        with tempfile.TemporaryDirectory(
            dir=self.path.parent
        ) as temp, closing(
            sqlite3.connect(
                self.path.as_uri() + "?mode=rw", uri=True, timeout=2
            )
        ) as live:
            # Keep the exclusive lock after COMMIT so no writer can enter
            # between snapshot creation and the final backup transaction.
            live.execute("PRAGMA locking_mode=EXCLUSIVE")
            live.execute("BEGIN EXCLUSIVE")
            live.commit()
            folder = Path(temp)
            snapshot = folder / "snapshot.sqlite3"
            with closing(sqlite3.connect(snapshot)) as copy:
                live.backup(copy)
            check(snapshot, source)
            self._convert(folder, target)
            if self.path.is_symlink() or not os.path.samestat(
                identity, self.path.stat()
            ):
                raise RuntimeError("SQLite file changed during conversion.")
            with closing(_open(snapshot)) as converted:
                converted.backup(live)

    def upgrade(self):
        self._apply(UPSTREAM, TARGET)

    def rollback(self):
        self._apply(TARGET, UPSTREAM)
