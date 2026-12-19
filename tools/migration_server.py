"""Loopback Compose databases. Run SQLAlchemy only in the pinned panel image."""

import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit, unquote

from migration_compose import docker
from migration_db import TABLES

URL = "SQLALCHEMY_DATABASE_URL"
REVISIONS = ("57eba0a293f2", "bc728ddc061e", "27d1f6c2a8b3", "61b7ca2de5f4")

# Executed without a shell in the panel image. Do not trust the version
# alone: interrupted MySQL DDL can commit before Alembic updates the stamp.
PROBE = """
import json, os, sqlalchemy as sa
engine = sa.create_engine(os.environ['SQLALCHEMY_DATABASE_URL'])
with engine.connect() as c:
    query = c.exec_driver_sql
    rev = query('SELECT version_num FROM alembic_version').scalar_one()
    level = revisions.index(rev)
    inspect = sa.inspect(c)
    if inspect.has_table('pending_usage') != (level >= 1) or inspect.has_table('admin_quotas') != (level >= 2):
        raise ValueError()
    columns = {x['name'] for x in inspect.get_columns('users')}
    if any((column in columns) != (level == 3) for column in ('protected_from_cleanup','disabled_since','limited_since')):
        raise ValueError()
    if engine.dialect.name != 'postgresql':
        if query("SELECT 1 FROM information_schema.tables WHERE table_schema=DATABASE() AND table_type='BASE TABLE' AND engine <> 'InnoDB'").first():
            raise ValueError()
    quote = engine.dialect.identifier_preparer.quote
    counts = {name: query('SELECT count(*) FROM '+quote(name)).scalar_one() for name in tables}
    if counts['jwt'] != 1 or counts['tls'] != 1 or not query('SELECT secret_key FROM jwt').scalar_one() or not all(query('SELECT '+quote('key')+',certificate FROM tls').one()):
        raise ValueError()
    supported = {'vmess','vless','trojan','shadowsocks','shadowsocks2022'}
    for sql in ('SELECT DISTINCT protocol FROM inbounds', 'SELECT DISTINCT host_protocol FROM hosts WHERE inbound_id IS NULL'):
        if any(str(value).lower() not in supported for value in query(sql).scalars()):
            raise ValueError()
    print(json.dumps([rev, counts]))
"""
DRAIN = """import asyncio
from app.tasks.record_usages import drain_pending_usage
raise SystemExit(bool(asyncio.run(drain_pending_usage())))
"""


def run(args, env, **streams):
    # Pass only variable names in argv. Neither tool diagnostics nor the
    # rendered connection string should appear in logs.
    try:
        return subprocess.run(
            ["docker", *args],
            env={**os.environ, **env},
            stderr=subprocess.DEVNULL,
            check=True,
            **streams,
        ).stdout
    except subprocess.CalledProcessError:
        raise RuntimeError(
            "Database command failed. Check credentials, storage, schema and supported protocols."
        ) from None


class Server:
    def __init__(self, file, project, env, image):
        self.image = image
        self.url = env[URL]
        url = urlsplit(self.url)
        prefix, port = {
            "postgresql+psycopg": ("POSTGRES", 5432),
            "mysql+pymysql": ("MYSQL", 3306),
            "mariadb+pymysql": ("MARIADB", 3306),
        }.get(url.scheme, (None, None))
        self.name = url.path[1:]
        if (
            not prefix
            or url.hostname not in ("127.0.0.1", "localhost")
            or url.query
            or url.fragment
            or not re.fullmatch("[a-zA-Z0-9_]+", self.name)
        ):
            raise RuntimeError(
                "Expected a local Compose database and standard driver URL."
            )
        self.pg = prefix == "POSTGRES"
        ids = (
            docker("compose", "-p", project, "-f", file, "ps", "-q")
            .decode()
            .split()
        )
        containers = json.loads(docker("inspect", *ids))
        matches = [
            c
            for c in containers
            if {"HostIp": "127.0.0.1", "HostPort": str(url.port or port)}
            in (c["NetworkSettings"]["Ports"].get(f"{port}/tcp") or [])
        ]
        if len(matches) != 1:
            raise RuntimeError(
                "Cannot identify the loopback database container in this project."
            )
        container = matches[0]
        self.cid = self.live = container["Id"]
        self.db_image = container["Image"]
        self.port = port
        mount = "/var/lib/postgresql" if self.pg else "/var/lib/mysql"
        volumes = [
            m
            for m in container["Mounts"]
            if m["Destination"] in (mount, mount + "/data") and m["RW"]
        ]
        if len(volumes) != 1:
            raise RuntimeError("Database must have one persistent data mount.")
        self.storage = Path(volumes[0]["Source"])
        self.mount = volumes[0]["Destination"]
        settings = dict(x.split("=", 1) for x in container["Config"]["Env"])
        self.init = {
            k: v
            for k, v in settings.items()
            if k
            in {
                prefix + "_" + key
                for key in (
                    "DB",
                    "DATABASE",
                    "USER",
                    "PASSWORD",
                    "ROOT_PASSWORD",
                    "ROOT_HOST",
                )
            }
        }
        user = self.init.get(
            prefix + "_USER", "postgres" if self.pg else "root"
        )
        if not self.pg and url.username == "root":
            user = "root"
        password = self.init.get(
            prefix
            + (
                "_ROOT_PASSWORD"
                if not self.pg and user == "root"
                else "_PASSWORD"
            )
        )
        if (
            not password
            or unquote(url.password or "") != password
            or url.username != user
            or self.name
            != self.init.get(
                prefix + ("_DB" if self.pg else "_DATABASE"),
                user if self.pg else None,
            )
            or not re.fullmatch("[a-zA-Z0-9_]+", user)
        ):
            raise RuntimeError(
                "Database credentials or database name differ from the service environment."
            )
        self.auth = {"PGPASSWORD" if self.pg else "MYSQL_PWD": password}
        if self.pg:
            args = ["-h", "127.0.0.1", "-U", user, "-d", self.name]
            self.dump = ["pg_dump", *args]
            self.restore = ["psql", "-X", "-v", "ON_ERROR_STOP=1", *args]
        else:
            tool = "mariadb" if prefix == "MARIADB" else "mysql"
            args = ["-h", "127.0.0.1", "-u", user, self.name]
            self.dump = [
                tool + "-dump" if tool == "mariadb" else "mysqldump",
                "--single-transaction",
                "--quick",
                "--hex-blob",
                "--no-tablespaces",
                "--events",
                "--routines",
                *args,
            ]
            if tool == "mysql":
                self.dump.insert(1, "--set-gtid-purged=OFF")
            self.restore = [tool, *args]

    @property
    def size(self):
        return (
            int(
                docker(
                    "exec", self.live, "du", "-sk", self.mount, timeout=None
                ).split()[0]
            )
            * 1024
        )

    def panel(self, *args):
        url = urlsplit(self.url)
        # Bind every operation to the inspected database container. A host
        # port reassigned during cutover must never redirect schema writes.
        network = "container:" + self.cid
        url = url._replace(
            netloc=url.netloc.rsplit("@", 1)[0]
            + "@127.0.0.1:"
            + str(self.port)
        )
        return run(
            [
                "run",
                "--rm",
                "--pull",
                "never",
                "--network",
                network,
                "-e",
                URL,
                self.image,
                *args,
            ],
            {URL: url.geturl()},
            stdout=subprocess.PIPE,
        )

    def inspect(self):
        return json.loads(
            self.panel(
                "python",
                "-c",
                f"tables={TABLES!r}; revisions={REVISIONS!r}\n" + PROBE,
            )
        )

    def check(self, revision):
        actual, counts = self.inspect()
        if revision is not None and actual != revision:
            raise RuntimeError("Server database revision mismatch.")
        return counts

    def native(self, args, **streams):
        run(
            ["exec", "-i", "-e", *self.auth, self.cid, *args],
            self.auth,
            **streams,
        )

    def backup(self, folder):
        counts = self.check(None)
        with (folder / "database.sql").open("xb") as f:
            self.native(self.dump, stdout=f, stdin=subprocess.DEVNULL)
            if not f.tell():
                raise RuntimeError("Empty database dump.")
            os.fsync(f.fileno())
        return counts

    def stage(self, folder):
        env_args = [item for name in self.init for item in ("-e", name)]
        self.cid = (
            run(
                [
                    "run",
                    "-d",
                    "--log-driver=none",
                    "--network",
                    "none",
                    "--pull",
                    "never",
                    *env_args,
                    self.db_image,
                ],
                self.init,
                stdout=subprocess.PIPE,
            )
            .decode()
            .strip()
        )
        try:
            for _ in range(90):
                try:
                    self.native(
                        self.restore + ["-c" if self.pg else "-e", "SELECT 1"],
                        stdout=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL,
                    )
                    break
                except RuntimeError:
                    time.sleep(1)
            else:
                raise RuntimeError("Isolated database did not start.")
            with (folder / "database.sql").open("rb") as f:
                self.native(self.restore, stdin=f, stdout=subprocess.DEVNULL)
            counts = self.check(REVISIONS[0])
            self.upgrade()
            self.rollback()
            return counts
        finally:
            cid, self.cid = self.cid, self.live
            docker("rm", "-fv", cid)

    def upgrade(self):
        counts = self.check(None)
        self.panel("alembic", "upgrade", "head")
        if self.check(REVISIONS[-1]) != counts:
            raise RuntimeError("Record counts changed during upgrade.")

    def rollback(self):
        rev, counts = self.inspect()
        if rev == REVISIONS[0]:
            return
        if rev == REVISIONS[-1]:
            self.panel("python", "-c", DRAIN)
            counts = self.check(rev)
        self.panel("alembic", "downgrade", REVISIONS[0])
        if self.check(REVISIONS[0]) != counts:
            raise RuntimeError("Record counts changed during downgrade.")
