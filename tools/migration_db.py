"""Read-only validation and native SQLite snapshots for the stable panel."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

TABLES = (
    "admins users services nodes backends inbounds hosts host_chains "
    "admins_services users_services inbounds_services hosts_services "
    "system jwt tls node_user_usages node_usages settings"
).split()


def _open(path):
    return sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro", uri=True
    )


def check(path):
    with closing(_open(path)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        if db.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() != [("57eba0a293f2",)]:
            raise RuntimeError(
                "Expected upstream SQLite revision 57eba0a293f2."
            )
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


def backup(path, destination):
    """Create a new private snapshot, including committed WAL data."""
    with closing(_open(path)) as source:
        os.close(
            os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        )
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target)
    return check(destination)
