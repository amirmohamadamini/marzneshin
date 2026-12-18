"""Real SQLite operations on a reduced upstream schema."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from tools.migration_db import TABLES, backup, check


class MigrationDatabaseTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "live #1.sqlite"
        self.copy = Path(directory.name) / "backup.sqlite"
        db = self.db = sqlite3.connect(self.source)
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE alembic_version(version_num);
            INSERT INTO alembic_version VALUES ('57eba0a293f2');
            CREATE TABLE jwt(secret_key);
            INSERT INTO jwt VALUES ('signing');
            CREATE TABLE tls(key, certificate);
            INSERT INTO tls VALUES ('private', 'cert');
            CREATE TABLE inbounds(id PRIMARY KEY, protocol);
            INSERT INTO inbounds VALUES (1, 'VMess');
            CREATE TABLE hosts(inbound_id REFERENCES inbounds(id), host_protocol);
            INSERT INTO hosts VALUES (1, NULL);
            CREATE TABLE admins(hashed_password);
            INSERT INTO admins VALUES ('hash');
            CREATE TABLE users(key, used_traffic);
            INSERT INTO users VALUES ('link', 1024);
        """)
        for table in TABLES:
            db.execute(f'CREATE TABLE IF NOT EXISTS "{table}"(id)')

    def test_backup_includes_wal_credentials_and_usage(self):
        self.assertEqual(backup(self.source, self.copy), check(self.source))
        self.assertEqual(self.copy.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(self.copy)) as copy:
            for table in TABLES:
                query = f'SELECT * FROM "{table}"'
                self.assertEqual(
                    copy.execute(query).fetchall(),
                    self.db.execute(query).fetchall(),
                )
        with self.assertRaises(FileExistsError):
            backup(self.source, self.copy)

    def test_unsafe_database(self):
        for sql in (
            "UPDATE alembic_version SET version_num='unknown'",
            "DELETE FROM jwt",
            "DELETE FROM tls",
            "UPDATE inbounds SET protocol='WireGuard'",
            "INSERT INTO hosts VALUES (NULL, 'tuic')",
            "INSERT INTO hosts VALUES (2, NULL)",
        ):
            with self.subTest(sql=sql):
                fixture = self.copy
                with closing(sqlite3.connect(fixture)) as db:
                    self.db.backup(db)
                    db.execute(sql)
                    db.commit()
                with self.assertRaises(RuntimeError):
                    check(fixture)
                fixture.unlink()

    def test_missing_source_is_not_created(self):
        with self.assertRaises(sqlite3.Error):
            check(self.copy)
        self.assertFalse(self.copy.exists())
