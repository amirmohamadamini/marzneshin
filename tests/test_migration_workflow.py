"""Simulated Docker workflow with real filesystem cutover and recovery."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import migration as m


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "project" / "compose.yml"
        self.file.parent.mkdir()
        self.file.write_bytes(b"upstream")
        (self.file.parent / ".env").write_bytes(b"SECRET=example")
        self.data = self.root / "data"
        self.data.mkdir()
        self.database = self.data / "db.sqlite3"
        self.database.write_bytes(b"original")
        backups = self.root / "backups"
        backups.mkdir()
        self.current = backups / "current"
        self.startPatch(patch.object(m, "ROOT", backups))
        self.startPatch(patch.object(m, "CURRENT", self.current))
        self.input = self.startPatch(
            patch("builtins.input", return_value="yes")
        )

    def startPatch(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def simulate(self):
        def docker(*args):
            if args[0] == "inspect":
                return "0"
            if args[:2] == ("image", "inspect"):
                if args[-2] == "{{.Size}}":
                    return "100"
                return "new" if args[-1] == m.IMAGE else "old"
            return ""

        self.docker = self.startPatch(
            patch.object(m, "docker", side_effect=docker)
        )
        self.startPatch(patch.object(m.compose, "config", return_value={}))
        self.startPatch(patch.object(m, "stop"))
        self.pull = self.startPatch(patch.object(m, "pull"))
        self.startPatch(patch.object(m.compose, "check_shared"))
        self.dc = self.startPatch(patch.object(m, "dc"))
        self.ready = self.startPatch(patch.object(m, "ready"))
        self.startPatch(
            patch.object(
                m.compose, "discover", return_value=(self.file, "proj", "cid")
            )
        )
        self.startPatch(
            patch.object(
                m.compose,
                "inspect_panel",
                return_value=(
                    self.data,
                    {
                        "SQLALCHEMY_DATABASE_URL": "sqlite:////var/lib/marzneshin/db.sqlite3"
                    },
                    "old",
                ),
            )
        )
        self.startPatch(
            patch.object(
                m.compose, "candidate", side_effect=lambda f, p, i: i.encode()
            )
        )
        self.server = self.startPatch(
            patch.object(m, "database_for")
        ).return_value
        self.server.cid = self.server.storage = None
        self.server.size = 10
        self.server.check.return_value = {}
        self.server.stage.return_value = {}
        self.backup = self.server.backup
        self.backup.return_value = {}

    def test_failed_upgrade_downgrades_before_restarting(self):
        self.simulate()
        self.server.upgrade.side_effect = RuntimeError("upgrade failed")
        self.server.check.side_effect = [
            {},
            {},
            {},
            RuntimeError("changed"),
            {},
        ]
        with self.assertRaisesRegex(RuntimeError, "upgrade failed"):
            m.migrate()
        self.server.rollback.assert_called_once()
        self.assertEqual(self.backup.call_count, 3)
        self.assertFalse(self.current.exists())

    def test_failed_downgrade_keeps_recovery_state(self):
        self.simulate()
        m.migrate()
        self.server.check.side_effect = [{}, RuntimeError("changed")]
        self.server.rollback.side_effect = RuntimeError("blocked")
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            m.rollback()
        self.assertTrue(self.current.exists())
        self.assertEqual(self.file.read_bytes(), m.IMAGE.encode())
        self.assertEqual(self.ready.call_args.args[-1], "new")

    def test_switch_repeat_and_manual_recovery(self):
        self.simulate()
        m.migrate()
        self.assertEqual(self.file.read_bytes(), m.IMAGE.encode())
        self.assertEqual(
            (self.current / "config/.env").read_bytes(), b"SECRET=example"
        )
        self.assertTrue((self.current / "rollback.sh").exists())
        self.database.write_bytes(b"new writes")
        with self.assertRaises(RuntimeError):
            m.migrate()
        m.rollback()
        self.assertEqual(self.database.read_bytes(), b"new writes")
        self.assertFalse(self.current.exists())

    def test_final_backup_failure(self):
        self.simulate()
        self.backup.side_effect = [{}, OSError()]
        with self.assertRaises(OSError):
            m.migrate()
        self.assertFalse(self.current.exists())
        self.assertEqual(self.ready.call_args.args[-1], "old")

    def test_failed_stage(self):
        self.simulate()
        self.server.stage.side_effect = RuntimeError("staging failed")
        with self.assertRaises(RuntimeError):
            m.migrate()
        self.dc.assert_not_called()

    def test_interrupt_and_failed_recovery_retry(self):
        self.simulate()
        self.ready.side_effect = [
            None,
            KeyboardInterrupt(),
            RuntimeError(),
            None,
        ]
        with self.assertRaises(RuntimeError):
            m.migrate()
        self.assertTrue(self.current.exists())
        m.rollback()
        self.assertFalse(self.current.exists())

    def test_health_failure(self):
        self.simulate()
        self.ready.side_effect = [None, RuntimeError(), None]
        with self.assertRaises(RuntimeError):
            m.migrate()
        self.assertEqual(self.ready.call_args.args[-1], "old")
        self.assertFalse(self.current.exists())

    def test_startup_failure(self):
        self.simulate()
        self.dc.side_effect = [OSError(), None]
        with self.assertRaises(OSError):
            m.migrate()
        self.assertFalse(self.current.exists())

    def test_refuse_unrelated_processes(self):
        for image, mode in [
            ("other", ""),
            ("old", "host"),
            ("old", "container:abc"),
        ]:
            with self.subTest(mode=mode), patch.object(
                m, "dc", return_value="cid"
            ), patch.object(
                m,
                "docker",
                return_value=json.dumps(
                    [{"Image": image, "HostConfig": {"PidMode": mode}}]
                ),
            ) as docker:
                with self.assertRaises(RuntimeError):
                    m.stop(self.file, "test", ("old",), "cid")
                docker.assert_called_once_with("inspect", "cid")

    def test_missing_docker(self):
        with patch("subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaises((FileNotFoundError, RuntimeError)):
                m.migrate()

    def test_discovery(self):
        labels = {
            m.compose.LABEL + k: v
            for k, v in {
                "project": "test",
                "project.config_files": str(self.file),
                "project.working_dir": str(self.file.parent),
            }.items()
        }
        metadata = json.dumps([{"Config": {"Labels": labels}}]).encode()
        with patch.object(
            m.compose,
            "docker",
            side_effect=[b"a", metadata, b"a b", metadata, metadata],
        ):
            self.assertEqual(m.compose.discover()[-1], "a")
            self.input.assert_not_called()
            self.input.return_value = "2"
            self.assertEqual(m.compose.discover()[-1], "b")

    def management_fixture(self):
        cli = self.root / "marzneshin"
        self.startPatch(patch.object(m.cli, "CLI", cli))
        self.startPatch(patch.object(m.cli, "DATA", self.data))
        self.startPatch(patch.object(m.cli, "CONFIG", self.file))
        archive = self.root / "example-marzneshin-1234567"
        archive.mkdir()
        (archive / "script.sh").write_bytes(b"fork")
        self.startPatch(
            patch.object(
                m.cli, "__file__", str(archive / "tools/migration_cli.py")
            )
        )
        return cli, self.file.parent / "repository"

    def test_management_handoff(self):
        cli, marker = self.management_fixture()
        self.assertIsNone(m.cli.plan(self.file, "other", self.data))
        for prior in (None, b"upstream"):
            if prior:
                cli.write_bytes(prior)
                cli.chmod(0o750)
                marker.write_bytes(b"marzneshin/marzneshin")
            with patch.object(
                m.cli, "KNOWN", {m.hashlib.sha256(b"upstream").hexdigest()}
            ):
                plan = m.cli.plan(self.file, "marzneshin", self.data)
            folder = self.root / str(bool(prior))
            folder.mkdir()
            m.cli.save(plan, folder)
            m.cli.apply(folder)
            self.assertEqual(cli.read_bytes(), b"fork")
            self.assertEqual(marker.read_bytes(), b"example/marzneshin\n")
            m.cli.apply(folder, restore=True)
            self.assertEqual(m.cli.read(cli), prior)
            if prior:
                self.assertEqual(cli.stat().st_mode & 0o777, 0o750)
                self.assertEqual(marker.read_bytes(), b"marzneshin/marzneshin")
            else:
                self.assertFalse(marker.exists())

    def test_refuse_custom_management_files(self):
        cli, marker = self.management_fixture()
        cli.write_bytes(b"custom")
        with self.assertRaises(RuntimeError):
            m.cli.plan(self.file, "marzneshin", self.data)
        cli.unlink()
        plan = m.cli.plan(self.file, "marzneshin", self.data)
        m.cli.save(plan, self.root)
        m.cli.apply(self.root)
        cli.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            m.cli.apply(self.root, restore=True)
        self.assertEqual(cli.read_bytes(), b"changed")

    def test_launcher(self):
        # A fake download and sudo keep this test unprivileged and offline.
        tools = self.root / "source/tools"
        tools.mkdir(parents=True)
        (tools.parent / "script.sh").write_text("management")
        (tools / "migration.py").write_text(
            "assert input() == 'confirm'\nprint('interactive-ok')"
        )
        for name, body in {
            "curl": 'tar czf - -C "$TMPDIR" source',
            "sudo": 'exec "$@"',
        }.items():
            script = self.root / name
            script.write_text("#!/bin/sh\n" + body)
            script.chmod(0o700)
        result = subprocess.run(
            ["script", "-qec", "bash <(cat migrate.sh)", "/dev/null"],
            env=dict(
                os.environ,
                SHELL="/bin/bash",
                TMPDIR=str(self.root),
                PATH=f"{self.root}:{os.environ['PATH']}",
            ),
            input="confirm\n",
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("interactive-ok", result.stdout)
        self.assertFalse(list(self.root.glob("tmp.*")))
