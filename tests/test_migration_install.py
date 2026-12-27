"""Fresh installation in a private directory with no real downloads or Docker."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class FreshInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(
            os.environ,
            PATH=f"{self.root}:{os.environ['PATH']}",
            SHELL="/bin/bash",
            TMPDIR=temp.name,
        )

    def test_launcher(self):
        for cmd, body in {
            "sudo": 'exec "$@"',
            "curl": """case "$2" in
                https://api.github.com/repositories/1493312758)
                    echo '{"full_name":"sample/marzneshin"}' ;;
                https://raw.githubusercontent.com/sample/marzneshin/master/script.sh)
                    echo 'echo "$MARZNESHIN_REPO $*"' > "$4" ;;
                *) exit 1 ;;
            esac""",
        }.items():
            script = self.root / cmd
            script.write_text("#!/bin/sh\n" + body)
            script.chmod(0o700)
        result = subprocess.run(
            ["script", "-qec", "bash <(cat install.sh)", "/dev/null"],
            text=True,
            capture_output=True,
            env=self.env,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("sample/marzneshin install --fresh", result.stdout)
        self.assertFalse(list(self.root.glob("tmp.*")))

    def test_fresh_guards_and_detached_start(self):
        # Load the actual install command and stub all host operations.
        functions = Path("script.sh").read_text().split('\ncase "$1" in')[0]
        functions = functions.replace(
            "/usr/local/bin/marzneshin", "$TMPDIR/cli"
        )
        fixture = functions + """
        CONFIG_DIR=$TMPDIR/config DATA_DIR=$TMPDIR/data NODE_DATA_DIR=$TMPDIR/node
        check_running_as_root() { :; }
        resolve_repo() { :; }
        detect_os() { :; }
        confirm_repo() { :; }
        install_package() { :; }
        ensure_docker_running() { :; }
        install_compose() { :; }
        detect_compose() { :; }
        docker() { echo "$PROJECT"; }
        install_marzneshin_script() { echo installing; }
        install_marzneshin() { echo "$*"; }
        install_marznode_xray_config() { :; }
        up_marzneshin() { echo started; }
        follow_marzneshin_logs() { exit 2; }
        install_command --fresh
        """

        def run(project=""):
            return subprocess.run(
                ["bash", "-c", fixture],
                env=dict(self.env, PROJECT=project),
                capture_output=True,
                text=True,
                timeout=5,
            )

        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sqlite false\nstarted", result.stdout)
        self.assertIn("admin create --sudo", result.stdout)
        self.assertEqual(run("existing").returncode, 1)
        (self.root / "node").mkdir()
        self.assertEqual(run().returncode, 1)
