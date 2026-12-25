"""Run the original CLI entry point against a private, disposable database."""

import os
import secrets
import sqlite3
import subprocess
import sys

import bcrypt


def test_admin_commands(tmp_path):
    path = tmp_path / "panel.sqlite3"
    password = secrets.token_hex(14)
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        SQLALCHEMY_DATABASE_URL=f"sqlite:///{path}",
        MARZBAN_ADMIN_PASSWORD=password,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        check=True,
    )

    def cli(*args, answers="", ok=True):
        result = subprocess.run(
            [sys.executable, "marzneshin-cli.py", *args],
            env=env,
            input=answers,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert password not in result.stdout + result.stderr
        assert (result.returncode == 0) == ok, result.stderr[-350:]
        return result.stdout

    cli("admin", "create", "-u", "owner", "--no-sudo")
    assert "owner" in cli(
        "admin", "list", "--username", "owner", "-l", "1", "-o", "0"
    )
    cli("admin", "create", "-u", "owner", "--sudo", ok=False)
    env.update(MARZBAN_ADMIN_PASSWORD="Sh0rt.7")
    cli("admin", "create", "-u", "weak", "--sudo", ok=False)
    assert "weak" not in cli("admin", "list")
    cli("admin", "update", "-u", "owner", answers="y\n\n\n")
    with sqlite3.connect(path) as db:
        sudo, hashed = db.execute(
            "SELECT is_sudo,hashed_password FROM admins WHERE username='owner'"
        ).fetchone()
        assert sudo and bcrypt.checkpw(password.encode(), hashed.encode())
    env.update(SUDO_USERNAME="imported", SUDO_PASSWORD=password)
    cli("admin", "import-from-env", "-y")
    cli("admin", "import-from-env", "--yes")
    assert "imported" in cli("admin", "list")
    cli("admin", "delete", "-u", "owner", answers="n\n", ok=False)
    cli("admin", "delete", "-u", "owner", "--yes")
    assert "owner" not in cli("admin", "list")
    assert "COMPREPLY" in cli("completion", "show", "--shell", "bash")
    cli("completion", "install", "--shell", "bash")
    assert (tmp_path / ".bashrc").is_file()
