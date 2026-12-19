"""Run with a local panel image and a built dashboard. Never load deployment .env."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
CHECK = """
import http.client, io, os, sqlite3, tempfile, urllib.request
from unittest.mock import Mock
sock = Mock()
sock.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\\r\\nContent-Length: 1\\r\\nContent-Length: 2\\r\\n\\r\\n")
try:
    http.client.HTTPResponse(sock).begin()
except http.client.HTTPException as exc:
    assert "conflicting Content-Length" in str(exc)
else:
    raise AssertionError("Conflicting response lengths accepted")
assert os.getuid() == os.getgid() == 10001
assert os.statvfs('/app').f_flag & os.ST_RDONLY
assert os.statvfs('/').f_flag & os.ST_RDONLY
with tempfile.TemporaryFile() as f:
    f.write(b'fixture')
with sqlite3.connect('file:/var/lib/marzneshin/test.db?mode=rw', uri=True) as db:
    assert db.execute('select version_num from alembic_version').fetchone()
    db.execute('select protected_from_cleanup from users limit 1')
    db.execute('create table if not exists smoke_check (id integer)')
with urllib.request.urlopen('http://127.0.0.1:8000/dashboard/', timeout=2) as res:
    assert res.status == 200 and res.read()
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "image", help="Existing local panel image with runtime dependencies"
    )
    parser.add_argument(
        "--packaged",
        action="store_true",
        help="Run the built image without binding the checkout",
    )
    args = parser.parse_args()
    image = args.image
    endpoint = subprocess.check_output(
        [
            "docker",
            "context",
            "inspect",
            "--format",
            "{{.Endpoints.docker.Host}}",
        ],
        text=True,
    ).strip()
    if not endpoint.startswith(("unix://", "npipe://")) or os.getenv(
        "DOCKER_HOST"
    ):
        parser.error(
            "Use a local Docker socket context with DOCKER_HOST unset"
        )
    if (
        not args.packaged
        and not (ROOT / "dashboard/dist/index.html").is_file()
    ):
        parser.error("Build dashboard/dist first")

    # Use the local image's startup command with only this checkout's app files.
    # Neither the deployment Compose file nor its network and data mounts are used.
    with tempfile.TemporaryDirectory(prefix="panel-smoke-") as directory:
        work = Path(directory)
        if not args.packaged:
            source = work / "source"
            ignore = shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".env*", "*.db", "*.sqlite*"
            )
            for path in ("app", "dashboard/dist"):
                shutil.copytree(ROOT / path, source / path, ignore=ignore)
            for path in ("alembic.ini", "main.py"):
                shutil.copyfile(ROOT / path, source / path)

        service = {
            "image": image,
            "pull_policy": "never",
            "network_mode": "none",
            "tmpfs": ["/var/lib/marzneshin:uid=10001,gid=10001,mode=0700"],
            "healthcheck": {
                "test": ["CMD", "python", "-c", CHECK],
                "interval": "1s",
                "timeout": "4s",
                "retries": 30,
            },
        }
        if not args.packaged:
            service["volumes"] = ["./source:/app:ro"]
        (work / "fixture.json").write_text(
            json.dumps({"services": {"marzneshin": service}})
        )
        (work / "fixture.env").write_text(
            "SQLALCHEMY_DATABASE_URL=sqlite:////var/lib/marzneshin/test.db\n"
            "MARZNESHIN_UID=10001\nMARZNESHIN_GID=10001\n"
        )
        command = [
            "docker",
            "compose",
            "-p",
            "smoke-" + uuid.uuid4().hex,
            "--env-file",
            "fixture.env",
            "-f",
            "fixture.json",
            "-f",
            str(ROOT / "docker-compose.nonroot.yml"),
        ]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("COMPOSE_", "SQLALCHEMY_", "MARZNESHIN_"))
        }

        def compose(*args):
            subprocess.run(
                command + list(args), cwd=work, env=env, check=True, timeout=90
            )

        try:
            compose(
                "up",
                "--pull",
                "never",
                "--no-build",
                "--wait",
                "--wait-timeout",
                "45",
            )
            if args.packaged:
                for group in ("admin", "user"):
                    compose(
                        "exec",
                        "-T",
                        "marzneshin",
                        "/app/marzneshin-cli.py",
                        group,
                        "list",
                    )
        except subprocess.CalledProcessError:
            compose("logs", "--tail", "30")
            raise
        finally:
            compose("down", "--timeout", "3", "--volumes")


if __name__ == "__main__":
    main()
