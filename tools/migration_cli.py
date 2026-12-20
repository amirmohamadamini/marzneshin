"""Install the management CLI only where its hard-coded paths apply."""

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import urlopen

CLI = Path("/usr/local/bin/marzneshin")
CONFIG = Path("/etc/opt/marzneshin/docker-compose.yml")
DATA = Path("/var/lib/marzneshin")
KNOWN = {
    # Published upstream v0.7.4 and fork v0.8.1 management scripts.
    "76ee1771184397120eacb437212226359a78a78cc6105061dbf3792fcfeb8199",
    "18cfa3386945247c379026b95ac9f2b9c9e115b74bad97fc6322138c870f0ec2",
}


def read(path):
    if path.resolve() != path or path.is_symlink():
        raise RuntimeError("Linked CLI paths require manual migration.")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1:
        raise RuntimeError("Expected a regular management file.")
    return path.read_bytes()


def plan(file, project, data):
    if (file, project, data) != (CONFIG, "marzneshin", DATA):
        return None
    old = read(CLI)
    root = Path(__file__).resolve().parents[1]
    script = (root / "script.sh").read_bytes()
    if (
        old not in (None, script)
        and hashlib.sha256(old).hexdigest() not in KNOWN
    ):
        raise RuntimeError(
            "Custom management CLI detected. Use the manual guide."
        )
    # The GitHub archive contains <owner>-marzneshin-<short SHA>/.
    archive = re.fullmatch(
        r"([a-zA-Z0-9-]+)-marzneshin-[a-f0-9]{7,40}", root.name
    )
    if archive:
        name = archive[1] + "/marzneshin"
    else:
        try:
            with urlopen(
                "https://api.github.com/repositories/1493312758", timeout=15
            ) as result:
                name = json.load(result)["full_name"]
        except (OSError, ValueError, KeyError):
            raise RuntimeError(
                "Could not reach GitHub to check the management command. "
                "Check internet access and try again."
            ) from None
    if not re.fullmatch(r"[a-zA-Z0-9-]+/marzneshin", name):
        raise RuntimeError("Cannot verify the management repository.")
    marker = CONFIG.parent / "repository"
    repo = read(marker)
    if repo is not None and repo.strip() not in (
        b"marzneshin/marzneshin",
        name.encode(),
    ):
        raise RuntimeError(
            "Custom repository detected. Review the CLI manually."
        )
    print("Install the fork management command and save its repository.")
    return {CLI: (old, script), marker: (repo, (name + "\n").encode())}


def save(plan, folder):
    if not plan:
        return
    directory = folder / "management"
    directory.mkdir()
    for path, (old, new) in plan.items():
        if read(path) != old:
            raise RuntimeError("Management files changed. Retry migration.")
        if old is not None:
            backup = directory / path.name
            backup.write_bytes(old)
            backup.chmod(path.stat().st_mode & 0o777)
        else:
            (directory / (path.name + ".absent")).touch()
        (directory / (path.name + ".new")).write_bytes(new)


def apply(folder, restore=False, verify_only=False):
    directory = folder / "management"
    if not directory.exists():
        return
    for path in (CLI, CONFIG.parent / "repository"):
        backup = directory / path.name
        old = read(backup)
        if (old is None) != (directory / (path.name + ".absent")).exists():
            raise RuntimeError(
                "Incomplete management backup. Review it manually."
            )
        new = (directory / (path.name + ".new")).read_bytes()
        current = read(path)
        if current not in (old, new):
            raise RuntimeError(
                "Management files changed. Reconcile with backup."
            )
        content = old if restore else new
        if verify_only or current == content:
            continue
        if content is None:
            path.unlink()
            continue
        mode = (
            (backup.stat().st_mode & 0o777)
            if restore
            else (0o755 if path == CLI else 0o600)
        )
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(content)
            os.fchmod(tmp.fileno(), mode)
        os.replace(tmp.name, path)
