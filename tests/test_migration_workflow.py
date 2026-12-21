"""Simulated Docker workflow with real filesystem cutover and recovery."""

import json
import os
import signal
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import migration as m


class Fixture(unittest.TestCase):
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


class Workflow(Fixture):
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
        # The interrupt stays the reported error; the failed restore keeps
        # the recovery state for a manual retry.
        with self.assertRaises(KeyboardInterrupt):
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


class BrokenStream:
    """A terminal that went away: every write or flush fails."""

    def __init__(self, fail_on):
        self.fail_on = fail_on

    def write(self, text):
        if self.fail_on == "write":
            raise OSError(5, "Input/output error")
        return len(text)

    def flush(self):
        raise OSError(5, "Input/output error")


class BrokenTerminal(Fixture):
    """Ctrl+C during the upgrade, then the terminal fails on every write."""

    def interrupt_upgrade(self, fail_on, restart_error=None):
        self.simulate()
        self.server.upgrade.side_effect = KeyboardInterrupt()
        restarts = []

        def dc(*args):
            if "up" in args:
                restarts.append(args)
                if restart_error and len(restarts) == 1:
                    raise restart_error
            return ""

        self.dc.side_effect = dc
        with patch("sys.stdout", BrokenStream(fail_on)):
            with self.assertRaises(KeyboardInterrupt):
                m.migrate()
        return restarts

    def check_restored_once(self, fail_on):
        restarts = self.interrupt_upgrade(fail_on)
        self.assertEqual(len(restarts), 1)
        self.assertEqual(self.ready.call_args.args[-1], "old")
        (folder,) = self.current.parent.glob("switch-*")
        self.assertEqual(
            self.file.read_bytes(), f"local/marzneshin:{folder.name}".encode()
        )
        self.assertTrue((folder / "state.json").exists())
        self.assertTrue((folder / "rollback.sh").exists())
        self.assertFalse(self.current.exists())

    def test_restore_once_when_write_fails(self):
        self.check_restored_once("write")

    def test_restore_once_when_flush_fails(self):
        self.check_restored_once("flush")

    def check_failed_restore_stays_recoverable(self, fail_on):
        restarts = self.interrupt_upgrade(
            fail_on, RuntimeError("restart failed")
        )
        self.assertEqual(len(restarts), 1)
        self.assertTrue(self.current.is_symlink())
        folder = self.current.resolve()
        self.assertTrue((folder / "rollback.sh").exists())
        m.rollback()
        self.assertEqual(len(restarts), 2)
        self.assertEqual(self.ready.call_args.args[-1], "old")
        self.assertFalse(self.current.exists())
        self.assertTrue((folder / "state.json").exists())

    def test_failed_restore_recoverable_when_write_fails(self):
        self.check_failed_restore_stays_recoverable("write")

    def test_failed_restore_recoverable_when_flush_fails(self):
        self.check_failed_restore_stays_recoverable("flush")

    def test_restore_failure_is_reported_separately(self):
        output = []

        class Stream:
            def write(self, text):
                output.append(text)

            def flush(self):
                pass

        self.simulate()
        self.server.upgrade.side_effect = RuntimeError("upgrade failed")
        self.dc.side_effect = RuntimeError("restart failed")
        with patch("sys.stdout", Stream()):
            with self.assertRaisesRegex(RuntimeError, "upgrade failed"):
                m.migrate()
        text = "".join(output)
        self.assertIn("The switch failed: upgrade failed", text)
        self.assertIn("restore failed: restart failed", text)
        self.assertTrue(self.current.is_symlink())


class Preflight(unittest.TestCase):
    def run_preflight(self, context, env=None):
        calls = []

        def docker(*args):
            calls.append(args)
            if args[0] == "context":
                if isinstance(context, Exception):
                    raise context
                return context
            return "ok"

        with patch.object(m, "docker", side_effect=docker), patch.object(
            m.shutil, "which", return_value="/usr/bin/docker"
        ), patch.dict(os.environ, env or {}, clear=False):
            if not env:
                os.environ.pop("DOCKER_HOST", None)
                os.environ.pop("DOCKER_CONTEXT", None)
            try:
                m.preflight()
            except RuntimeError as error:
                return calls, error
        return calls, None

    def test_remote_or_unreachable_context_never_reaches_daemon(self):
        for context, env in [
            (
                "unix:///var/run/docker.sock",
                {"DOCKER_HOST": "tcp://203.0.113.5:2376"},
            ),
            ("ssh://203.0.113.5", None),
            ("tcp://203.0.113.5:2376", None),
            (RuntimeError("context missing"), None),
        ]:
            with self.subTest(context=context, env=env):
                calls, error = self.run_preflight(context, env)
                self.assertIsNotNone(error)
                self.assertIn("local Docker socket", str(error))
                self.assertFalse(
                    [c for c in calls if c[0] in ("info", "compose")]
                )

    def test_local_socket_checks_daemon(self):
        calls, error = self.run_preflight("unix:///var/run/docker.sock")
        self.assertIsNone(error)
        self.assertEqual(calls[0][0], "context")
        self.assertIn(("info", "-f", "{{.ServerVersion}}"), calls)


class Report(unittest.TestCase):
    def report(self, error, **state):
        output = []

        class Stream:
            def write(self, text):
                output.append(text)

            def flush(self):
                pass

        with patch.object(
            m, "CURRENT", Path("/nonexistent/current")
        ), patch.multiple(
            m, **{"switched": False, "discovered": False, **state}
        ), patch(
            "sys.stdout", Stream()
        ):
            code = m.report(error, [])
        return code, "".join(output)

    def test_no_running_panel_claim_without_discovery(self):
        code, text = self.report(RuntimeError("Docker is not running."))
        self.assertEqual(code, 1)
        self.assertIn("Nothing was changed.", text)
        self.assertNotIn("still running", text)

    def test_running_panel_claim_after_discovery(self):
        _, text = self.report(RuntimeError("disk"), discovered=True)
        self.assertIn("The old panel is still running.", text)

    def test_broken_terminal_does_not_raise(self):
        with patch.object(m, "CURRENT", Path("/nonexistent/current")), patch(
            "sys.stdout", BrokenStream("write")
        ):
            self.assertEqual(m.report(RuntimeError("x"), []), 1)


class Signals(unittest.TestCase):
    def test_hangup_or_stop_cannot_interrupt_the_restore(self):
        """logind sends SIGTERM and then SIGHUP when a session ends: the
        second signal must not abort the automatic restore."""
        saved = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGTERM, signal.SIGHUP)
        }
        self.addCleanup(
            lambda: [signal.signal(s, h) for s, h in saved.items()]
        )
        with self.assertRaises(KeyboardInterrupt):
            m.interrupt(signal.SIGTERM, None)
        for sig in saved:
            self.assertEqual(signal.getsignal(sig), signal.SIG_IGN)

    def test_broken_stdout_keeps_exit_code(self):
        # Not root, so main() fails early with exit code 1 after printing.
        script = (
            "import os, runpy, sys; os.geteuid = lambda: 1000; "
            f"runpy.run_path({str(Path(m.__file__))!r}, run_name='__main__')"
        )
        read, write = os.pipe()
        os.close(read)
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-c", script],
                stdout=write,
                stderr=subprocess.PIPE,
                timeout=30,
            )
        finally:
            os.close(write)
        self.assertEqual(result.returncode, 1, result.stderr)


class FakeSignals:
    """A private signal table: handlers are installed and delivered here,
    so the test process keeps its own SIGTERM and SIGHUP handling."""

    SIGTERM, SIGHUP, SIGINT = signal.SIGTERM, signal.SIGHUP, signal.SIGINT
    SIG_IGN, SIG_DFL = signal.SIG_IGN, signal.SIG_DFL

    def __init__(self):
        self.table = {}

    def signal(self, sig, handler):
        previous = self.getsignal(sig)
        self.table[sig] = handler
        return previous

    def getsignal(self, sig):
        return self.table.get(sig, self.SIG_DFL)

    def deliver(self, sig):
        handler = self.getsignal(sig)
        if handler == self.SIG_IGN:
            return
        if handler == self.SIG_DFL:
            raise SystemExit(f"killed by {sig}")
        handler(sig, None)


class RecoverySignals(Fixture):
    """An ordinary failure after the panel stopped, then the session ends
    while the automatic restore runs."""

    def run_failed_startup(self, deliver_during, sig=signal.SIGHUP):
        self.signals = FakeSignals()
        self.startPatch(patch.object(m, "signal", self.signals))
        for each in (signal.SIGTERM, signal.SIGHUP):
            self.signals.signal(each, m.interrupt)
        self.simulate()
        self.output = []
        signals = self.signals
        output = self.output

        class Stream:
            def write(self, text):
                output.append(text)
                if deliver_during == "log" and "The switch failed" in text:
                    signals.deliver(sig)
                return len(text)

            def flush(self):
                pass

        restarts = []

        def dc(*args):
            if "up" in args:
                restarts.append(args)
                if len(restarts) == 1:
                    raise RuntimeError("startup failed")
            return ""

        self.dc.side_effect = dc
        stops = []

        def stop(*args, **kwargs):
            stops.append(args)
            if deliver_during == "rollback" and len(stops) == 2:
                signals.deliver(sig)

        self.startPatch(patch.object(m, "stop", side_effect=stop))
        # pytest stops on a stray KeyboardInterrupt: capture whatever escapes.
        try:
            with patch("sys.stdout", Stream()):
                m.migrate()
        except BaseException as error:
            escaped = error
        else:
            escaped = None
        self.assertIsInstance(escaped, RuntimeError)
        self.assertEqual(str(escaped), "startup failed")
        self.restarts = restarts[1:]

    def assert_restored_once(self):
        self.assertEqual(len(self.restarts), 1)
        self.assertEqual(self.ready.call_args.args[-1], "old")
        self.assertFalse(self.current.exists())
        (folder,) = self.current.parent.glob("switch-*")
        self.assertTrue((folder / "state.json").exists())
        text = "".join(self.output)
        self.assertIn("The switch failed: startup failed", text)
        self.assertIn("Previous panel restored", text)
        self.assertNotIn("restore failed", text)
        # Signal handling outside the restore is unchanged.
        for each in (signal.SIGTERM, signal.SIGHUP):
            self.assertIs(self.signals.getsignal(each), m.interrupt)

    def test_first_signal_during_restore_is_ignored(self):
        for sig in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(sig=sig):
                self.setUp()
                self.run_failed_startup("rollback", sig)
                self.assert_restored_once()
                self.doCleanups()

    def test_first_signal_during_recovery_logging_is_ignored(self):
        for sig in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(sig=sig):
                self.setUp()
                self.run_failed_startup("log", sig)
                self.assert_restored_once()
                self.doCleanups()

    def test_ctrl_c_still_stops_the_restore(self):
        self.simulate()
        self.dc.side_effect = [RuntimeError("startup failed")]
        self.startPatch(
            patch.object(m, "stop", side_effect=[None, KeyboardInterrupt()])
        )
        output = []

        class Stream:
            def write(self, text):
                output.append(text)

            def flush(self):
                pass

        with patch("sys.stdout", Stream()):
            with self.assertRaisesRegex(RuntimeError, "startup failed"):
                m.migrate()
        text = "".join(output)
        self.assertIn("The switch failed: startup failed", text)
        self.assertIn("The automatic restore failed: Interrupted.", text)
        self.assertNotIn("Previous panel restored", text)
        # Nothing restarted, and the recovery state stays for a retry.
        self.assertEqual(self.dc.call_count, 1)
        self.assertTrue(self.current.is_symlink())
        self.assertTrue((self.current / "rollback.sh").exists())

    def test_restore_failure_keeps_state_and_both_errors(self):
        self.signals = FakeSignals()
        self.startPatch(patch.object(m, "signal", self.signals))
        for each in (signal.SIGTERM, signal.SIGHUP):
            self.signals.signal(each, m.interrupt)
        self.simulate()
        self.dc.side_effect = [
            RuntimeError("startup failed"),
            RuntimeError("restart failed"),
        ]
        output = []

        class Stream:
            def write(self, text):
                output.append(text)

            def flush(self):
                pass

        with patch("sys.stdout", Stream()):
            with self.assertRaisesRegex(RuntimeError, "startup failed"):
                m.migrate()
        text = "".join(output)
        self.assertIn("The switch failed: startup failed", text)
        self.assertIn("The automatic restore failed: restart failed", text)
        self.assertTrue(self.current.is_symlink())
        for each in (signal.SIGTERM, signal.SIGHUP):
            self.assertIs(self.signals.getsignal(each), m.interrupt)
