"""Switch only the panel, using verified native database snapshots."""

import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import migration_cli as cli
import migration_compose as compose
import migration_db as db

ROOT = Path("/var/backups/marzneshin")
CURRENT = ROOT / "current"
IMAGE = "docker.io/amiramini/marzneshin@sha256:2ce40abc703961d5782ed6437148eaf05bc45561e753d5726236ba8f3f31c1ba"
SERVICE = "marzneshin"
# Slow servers can take a while to start the panel after the image changes.
READY_SECONDS = 180


class Cancelled(Exception):
    pass


switched = False
# True once a running panel was found, so failures can say it still runs.
discovered = False


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args):
    return compose.docker(*args, timeout=None).decode().strip()


def say(*parts):
    """Print progress. A closed or broken terminal must never stop recovery."""
    try:
        print(*parts, flush=True)
    except (OSError, ValueError):
        pass


def step(message):
    say(message)


def gigabytes(size):
    return f"{size / 1e9:.1f} GB"


def pull(image):
    # Show Docker's own progress: a slow download should not look stuck.
    try:
        subprocess.run(["docker", "pull", image], check=True, timeout=None)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(
            "Could not download the v0.8.2 panel image from Docker Hub. "
            "Check this server's internet access (some networks need a "
            "registry mirror) and try again. Nothing was changed."
        ) from None


def dc(file, project, *args):
    return docker("compose", "-p", project, "-f", file, *args)


def fingerprint(directory):
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        require(not path.is_symlink(), "Resolve configuration symlinks first.")
        if path.is_file():
            digest.update(os.fsencode(path))
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def replace(file, content):
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as tmp:
        info = file.stat()
        os.fchown(tmp.fileno(), info.st_uid, info.st_gid)
        os.fchmod(tmp.fileno(), info.st_mode & 0o777)
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, file)


def ready(file, project, env, image, seconds=READY_SECONDS):
    port = int(env.get("UVICORN_PORT", 8000))
    host = env.get("UVICORN_HOST", "0.0.0.0")
    require(
        host in ("0.0.0.0", "127.0.0.1"),
        "UVICORN_HOST must be 0.0.0.0 or 127.0.0.1 so the panel can be "
        "checked locally. Use the manual guide for other addresses.",
    )
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        if env.get("UVICORN_SSL_CERTFILE"):
            # No credentials are sent to this loopback liveness probe.
            conn = http.client.HTTPSConnection(
                "127.0.0.1",
                port,
                timeout=2,
                context=ssl._create_unverified_context(),
            )
        try:
            conn.request("GET", "/api/admins/current")
            res = conn.getresponse()
            if res.status in (401, 403) and "detail" in json.loads(res.read()):
                cid = dc(file, project, "ps", "-q", SERVICE)
                if cid and docker("inspect", "-f", "{{.Image}}", cid) == image:
                    return
        except (OSError, http.client.HTTPException, ValueError):
            pass
        finally:
            conn.close()
        time.sleep(2)
    raise RuntimeError(
        f"The panel did not answer on port {port} within {seconds} seconds. "
        "Check it with: sudo docker compose logs marzneshin"
    )


def stop(file, project, images, expected=None):
    cid = dc(file, project, "ps", "-q", SERVICE)
    require(not expected or expected == cid, "Panel identity changed.")
    if not cid:
        return
    live = json.loads(docker("inspect", cid))[0]
    require(
        live["Image"] in images
        and live["HostConfig"].get("PidMode") in ("", None, "private"),
        "Unexpected panel image or shared PID namespace. Inspect the deployment.",
    )
    # Upstream wraps Python in sh, which can swallow Docker's
    # SIGTERM. Suppress automatic restart before signalling the app itself.
    docker("update", "--restart=no", cid)
    try:
        docker(
            "exec",
            cid,
            "python3",
            "-c",
            r"""
import os, signal
from pathlib import Path
for proc in Path("/proc").glob("[0-9]*"):
    try:
        args = (proc / "cmdline").read_bytes().split(b"\0")
        if args[:2] == [b"python3", b"main.py"]:
            os.kill(int(proc.name), signal.SIGTERM)
    except (ProcessLookupError, FileNotFoundError):
        pass
""",
        )
    except RuntimeError:
        # Docker exec can lose its connection when PID 1 exits.
        pass
    if docker("inspect", "-f", "{{.State.Running}}", cid) == "true":
        dc(file, project, "stop", "-t", "60", SERVICE)
    require(
        docker("inspect", "-f", "{{.State.ExitCode}}", cid) in ("0", "143"),
        "Panel shutdown failed. Check stored traffic before reopening access.",
    )


def start(file, project, env, image):
    dc(
        file,
        project,
        "up",
        "-d",
        "--force-recreate",
        "--no-deps",
        "--pull",
        "never",
        SERVICE,
    )
    ready(file, project, env, image)


def database_for(file, project, env, data):
    url = env.get("SQLALCHEMY_DATABASE_URL", "")
    if url == "sqlite:////var/lib/marzneshin/db.sqlite3":
        return db.SQLite(data / "db.sqlite3", IMAGE, docker)
    require(
        url,
        "SQLALCHEMY_DATABASE_URL is not set for the panel, so the database may "
        "be inside the container. Follow the SQLite note in the manual guide.",
    )
    require(
        not url.startswith("sqlite"),
        "SQLite must use sqlite:////var/lib/marzneshin/db.sqlite3 on the panel "
        "data mount. Follow the SQLite note in the manual guide.",
    )
    from migration_server import Server

    return Server(file, project, env, IMAGE)


def panel_files(data, storage):
    for root, dirs, files in os.walk(data):
        root = Path(root)
        dirs[:] = [name for name in dirs if root / name != storage]
        for name in dirs + files:
            path = root / name
            require(not path.is_symlink(), "Back up linked data manually.")
            if path.is_file():
                yield path


def rollback():
    say("Restoring the previous panel with the current database…")
    folder = CURRENT.resolve(strict=True)
    state = json.loads((folder / "state.json").read_text())
    file = Path(state["file"])
    project = state["project"]
    require(
        file.read_bytes()
        in [
            (folder / name).read_bytes()
            for name in (Path("config") / file.name, "candidate", "previous")
        ],
        "Compose changed. Review backup manually.",
    )
    require(
        (file.parent / ".env").read_bytes()
        == (folder / "config/.env").read_bytes(),
        "Environment changed. Review backup manually.",
    )
    require(
        compose.config(file, project, (folder / "previous").read_bytes())
        == state["resolved"],
        "Resolved Compose settings changed. Restore the original environment.",
    )
    require(
        docker("image", "inspect", "-f", "{{.Id}}", state["tag"])
        == state["old"],
        "Restore the saved Docker image before retrying.",
    )
    database = database_for(file, project, state["env"], Path(state["data"]))
    require(
        database.cid == state["db_cid"],
        "Database container changed. Review recovery manually.",
    )
    cli.apply(folder, restore=True, verify_only=True)
    stop(file, project, (state["old"], state["image"]))
    if database.cid is None:
        compose.check_shared(Path(state["data"]) / "db.sqlite3")
    if (folder / "upgrade-started").exists():
        database.check(None)
        try:
            database.check(db.UPSTREAM)
        except RuntimeError:
            say(
                "Saving current writes before draining traffic and downgrading…"
            )
            recovery = Path(
                tempfile.mkdtemp(prefix="before-rollback-", dir=folder)
            )
            database.backup(recovery)
            database.rollback()
    database.check(db.UPSTREAM)
    replace(file, (folder / "previous").read_bytes())
    start(file, project, state["env"], state["old"])
    cli.apply(folder, restore=True)
    CURRENT.unlink()
    say("Previous panel restored. Backup retained at", folder)


def migrate():
    require(
        not CURRENT.is_symlink() and not CURRENT.exists(),
        f"A previous migration is still active ({CURRENT.resolve()}). The panel "
        f"already runs the fork, or that switch was interrupted. To undo it, "
        f"run: sudo bash {CURRENT / 'rollback.sh'}",
    )
    step("Step 1/5: Finding the running panel…")
    file, project, cid = compose.discover()
    global discovered
    discovered = True
    data, env, old = original = compose.inspect_panel(file, project, cid)
    require(
        (file.parent / ".env").is_file(), "Expected the upstream .env file."
    )
    for a, b in [(data, file.parent), (ROOT, data), (ROOT, file.parent)]:
        require(
            a != b and a not in b.parents and b not in a.parents,
            "Use separate data, configuration and backup directories.",
        )
    signature = fingerprint(file.parent)
    management = cli.plan(file, project, data)
    ready(file, project, env, old, 30)
    step("Step 2/5: Downloading the v0.8.2 panel image…")
    pull(IMAGE)
    image = docker("image", "inspect", "-f", "{{.Id}}", IMAGE)
    require(image != old, "This panel already runs v0.8.2. Nothing to do.")
    step("Step 3/5: Checking the database…")
    database = database_for(file, project, env, data)
    database.check(db.UPSTREAM)
    storage = database.storage
    if storage:
        require(
            storage != data
            and storage not in data.parents
            and storage != ROOT
            and storage not in ROOT.parents
            and ROOT not in storage.parents
            and storage != file.parent
            and storage not in file.parents
            and file.parent not in storage.parents,
            "Separate database storage from configuration and backups.",
        )
    size = sum(p.stat().st_size for p in panel_files(data, storage))
    size += sum(
        p.stat().st_size for p in file.parent.rglob("*") if p.is_file()
    )
    db_size = database.size
    size += db_size
    needed = 4 * db_size + 100_000_000
    free = shutil.disk_usage(storage or data).free
    require(
        free > needed,
        f"Not enough free disk space for the database: {gigabytes(needed)} "
        f"needed, {gigabytes(free)} free. Free some space and try again.",
    )
    image_size = int(docker("image", "inspect", "-f", "{{.Size}}", old))
    needed = 3 * size + 2 * image_size + 100_000_000
    free = shutil.disk_usage(ROOT).free
    require(
        free > needed,
        f"Not enough free disk space for the backup in {ROOT}: "
        f"{gigabytes(needed)} needed, {gigabytes(free)} free. "
        "Free some space and try again.",
    )
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        step(
            "Step 4/5: Testing the upgrade and rollback on a private copy of "
            "the database. Large databases can take several minutes…"
        )
        snapshot = database.backup(Path(temp))
        require(
            database.stage(Path(temp)) == snapshot,
            "Staging record counts differ. Pause writers and retry.",
        )
    candidate = compose.candidate(file, project, IMAGE)
    kind = env["SQLALCHEMY_DATABASE_URL"].split("://")[0].split("+")[0]
    say(
        "\nAll checks passed. Ready to switch this panel to v0.8.2:\n"
        f"  Compose project: {project} ({file})\n"
        f"  Database:        {kind}\n"
        f"  Panel data:      {data}\n"
        f"  Panel port:      {int(env.get('UVICORN_PORT', 8000))}\n"
        f"  Backup folder:   {ROOT}\n"
        "\nWhat happens next:\n"
        "  - The panel stops for a few minutes. Nodes and the database keep running.\n"
        "  - A full backup is saved first. If anything fails, the old panel is restored.\n"
        "  - Keep this terminal open until it finishes.\n"
        "\nBefore you continue, stop anything else that changes the panel's data,\n"
        "such as a second panel, scheduled scripts or automatic updates.\n"
        "\nGoing back to upstream later is possible, but it removes admin quotas and\n"
        "cleanup settings, may reactivate users paused by quotas, and cannot undo\n"
        "deleted users.\n"
    )
    if input("Switch to v0.8.2 now? [y/N] ").strip().lower() not in (
        "y",
        "yes",
    ):
        raise Cancelled()
    step("Step 5/5: Backing up and switching the panel…")
    folder = Path(tempfile.mkdtemp(prefix="switch-", dir=ROOT))
    tag = f"local/marzneshin:{folder.name}"
    previous = compose.candidate(file, project, tag)
    docker("tag", old, tag)
    docker("save", "-o", folder / "image.tar", tag)
    shutil.copytree(file.parent, folder / "config", symlinks=True)
    for path in HERE.glob("migration*.py"):
        shutil.copy2(path, folder)
    (folder / "rollback.sh").write_text(
        'set -eu\ncd -P "$(dirname "$0")"\n'
        'if [ "$(id -u)" -ne 0 ]; then exec sudo python3 -I migration.py rollback; fi\n'
        "exec python3 -I migration.py rollback\n"
    )
    (folder / "candidate").write_bytes(candidate)
    (folder / "previous").write_bytes(previous)
    (folder / "state.json").write_text(
        json.dumps(
            dict(
                resolved=compose.config(file, project, previous),
                file=str(file),
                project=project,
                data=str(data),
                db_cid=database.cid,
                old=old,
                image=image,
                tag=tag,
                env=env,
            )
        )
    )
    require(
        signature == fingerprint(file.parent)
        and original == compose.inspect_panel(file, project, cid),
        "Deployment changed. Inspect it before retrying.",
    )
    require(
        database_for(file, project, env, data).cid == database.cid,
        "Database changed.",
    )
    cli.save(management, folder)
    step(f"Backup folder: {folder}")
    global switched
    switched = True
    CURRENT.symlink_to(folder)
    try:
        stop(file, project, (old,), cid)
        if database.cid is None:
            compose.check_shared(data / "db.sqlite3")
        shutil.copytree(
            data,
            folder / "data",
            symlinks=True,
            ignore=lambda root, names: [
                name for name in names if Path(root) / name == storage
            ],
        )
        counts = database.backup(folder)
        require(
            counts == database.check(db.UPSTREAM)
            and fingerprint(file.parent) == signature,
            "Deployment changed during backup.",
        )
        (folder / "upgrade-started").touch(exist_ok=False)
        database.upgrade()
        require(
            database.check(db.TARGET) == counts,
            "Record counts changed during upgrade.",
        )
        replace(file, candidate)
        start(file, project, env, image)
        database.check(db.TARGET)
        cli.apply(folder)
    except BaseException as error:
        # Shield the restore before anything else, even the log line: a
        # hangup or stop request (logind sends SIGTERM, then SIGHUP) must not
        # abort it. Ctrl+C (SIGINT) still stops it for an operator.
        saved = shield()
        try:
            say(
                f"\nThe switch failed: {describe(error)}\n"
                "Restoring the previous panel automatically…"
            )
            try:
                rollback()
            except BaseException as failure:
                # Keep the original failure as the error to report; the
                # restore failure is shown on its own and the recovery
                # state stays.
                say(f"The automatic restore failed: {describe(failure)}")
        finally:
            unshield(saved)
        raise error
    say(
        "\nDone. The panel now runs v0.8.2.\n"
        "Before you reopen access, sign in with an existing admin and check\n"
        "users, nodes and a subscription link.\n"
        + ("  Status:   sudo marzneshin status\n" if management else "")
        + f"  Undo:     sudo bash {CURRENT / 'rollback.sh'}\n"
        f"  Backup:   {folder}"
    )


SHIELDED = (signal.SIGTERM, signal.SIGHUP)


def shield():
    """Ignore hangup and stop requests; return the handlers to put back."""
    return {sig: signal.signal(sig, signal.SIG_IGN) for sig in SHIELDED}


def unshield(saved):
    for sig, handler in saved.items():
        # None means a handler not set from Python: leave SIG_IGN then.
        if handler is not None:
            signal.signal(sig, handler)


def interrupt(*_):
    # A hangup or stop request is final (logind sends SIGTERM and then
    # SIGHUP): ignore further ones so the automatic restore can finish.
    # Ctrl+C still works for an operator at the terminal.
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.SIG_IGN)
    raise KeyboardInterrupt


def describe(error):
    if type(error) is RuntimeError:
        return str(error)
    if isinstance(error, KeyboardInterrupt):
        return "Interrupted."
    if isinstance(error, OSError) and error.strerror:
        # Only the OS reason and path: never echo commands or settings.
        where = f" ({error.filename})" if error.filename else ""
        return f"{error.strerror}{where}."
    return f"Unexpected {type(error).__name__}."


def preflight():
    require(
        shutil.which("docker"),
        "Docker is not installed. Install Docker and Docker Compose v2 first.",
    )
    # Check the target before any daemon call: a remote DOCKER_HOST or
    # context must never receive a request, not even docker info.
    local = "unix:///var/run/docker.sock"
    try:
        endpoint = not os.getenv("DOCKER_HOST") and docker(
            "context", "inspect", "-f", "{{.Endpoints.docker.Host}}"
        )
    except RuntimeError:
        endpoint = None
    require(
        endpoint == local,
        "Use the default local Docker socket (unset DOCKER_HOST and "
        "DOCKER_CONTEXT, then run: docker context use default).",
    )
    try:
        docker("info", "-f", "{{.ServerVersion}}")
    except RuntimeError:
        raise RuntimeError(
            "Docker is not running. Start it with: sudo systemctl start docker"
        ) from None
    try:
        docker("compose", "version")
    except RuntimeError:
        raise RuntimeError(
            "Docker Compose v2 (the 'docker compose' command) is required. "
            "Install the docker-compose-plugin package."
        ) from None


def report(error, argv):
    active = CURRENT.is_symlink()
    if isinstance(error, (KeyboardInterrupt, EOFError)) and not (
        active or switched
    ):
        say("\nCancelled. Nothing was changed.")
        return 1
    say("\nError:", describe(error))
    if active:
        say(
            "The panel may still be offline. Your backup is in",
            CURRENT.resolve(),
            "\nFix the problem above, then retry the recovery: sudo bash",
            CURRENT / "rollback.sh",
        )
    elif not switched and argv != ["rollback"]:
        say(
            "Nothing was changed. The old panel is still running."
            if discovered
            else "Nothing was changed."
        )
    say("Help: see docs/migration.md in the fork repository.")
    return 1


def main(argv):
    try:
        require(os.geteuid() == 0, "Run this as root, for example with sudo.")
        preflight()
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(
            ROOT.stat().st_uid == 0
            and not ROOT.stat().st_mode & 0o077
            and not ROOT.is_symlink(),
            "Use a private root-owned backup directory.",
        )
        with (ROOT / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError(
                    "Another migration or rollback is running. Wait for it to finish."
                ) from None
            if argv == ["rollback"]:
                require(
                    CURRENT.resolve() == HERE,
                    "This rollback is no longer active.",
                )
                rollback()
            else:
                migrate()
    except Cancelled:
        say("Cancelled. Nothing was changed.")
    except BaseException as error:
        return report(error, argv)
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    code = main(sys.argv[1:])
    try:
        sys.stdout.flush()
    except (OSError, ValueError):
        # The terminal is gone: drop the unprinted text so the exit flush
        # cannot fail and replace the exit code with 120.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
    sys.exit(code)
