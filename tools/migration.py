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


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args):
    return compose.docker(*args, timeout=None).decode().strip()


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


def ready(file, project, env, image):
    port = int(env.get("UVICORN_PORT", 8000))
    host = env.get("UVICORN_HOST", "0.0.0.0")
    require(
        host in ("0.0.0.0", "127.0.0.1"), "Expected local or wildcard IPv4."
    )
    for _ in range(30):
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
        time.sleep(1)
    raise RuntimeError("Panel authentication endpoint did not become ready.")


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
    if (
        env.get("SQLALCHEMY_DATABASE_URL")
        == "sqlite:////var/lib/marzneshin/db.sqlite3"
    ):
        return db.SQLite(data / "db.sqlite3", IMAGE, docker)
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
    print("Recovering previous image with current database…")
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
            print(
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
    print("Previous panel restored. Backup retained at", folder)


def migrate():
    require(
        not CURRENT.is_symlink() and not CURRENT.exists(),
        "Active migration exists. Review current backup before retrying.",
    )
    docker("compose", "version")
    file, project, cid = compose.discover()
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
    ready(file, project, env, old)
    print("Checking published v0.8.2 and the database…", flush=True)
    docker("pull", IMAGE)
    image = docker("image", "inspect", "-f", "{{.Id}}", IMAGE)
    require(image != old, "Already running v0.8.2.")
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
    require(
        shutil.disk_usage(storage or data).free > 4 * db_size + 100_000_000,
        "Free more space on the database volume.",
    )
    image_size = int(docker("image", "inspect", "-f", "{{.Size}}", old))
    require(
        shutil.disk_usage(ROOT).free > 3 * size + 2 * image_size + 100_000_000,
        "Free more backup disk space.",
    )
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        print(
            "Rehearsing upgrade and downgrade on an isolated copy…", flush=True
        )
        snapshot = database.backup(Path(temp))
        require(
            database.stage(Path(temp)) == snapshot,
            "Staging record counts differ. Pause writers and retry.",
        )
    candidate = compose.candidate(file, project, IMAGE)
    print(
        f"Project {project}, {file}, database {env['SQLALCHEMY_DATABASE_URL'].split('://')[0]}, storage {data}, port {int(env.get('UVICORN_PORT',8000))}"
    )
    print("Pause other writers and deployments. Only the panel will restart.")
    print(
        "Rollback drains traffic and retains compatible writes. It removes quotas and cleanup metadata, may reactivate quota-paused users and cannot undo deletions."
    )
    if input("Switch to v0.8.2? [y/N] ").strip().lower() not in ("y", "yes"):
        return
    folder = Path(tempfile.mkdtemp(prefix="switch-", dir=ROOT))
    tag = f"local/marzneshin:{folder.name}"
    previous = compose.candidate(file, project, tag)
    docker("tag", old, tag)
    docker("save", "-o", folder / "image.tar", tag)
    shutil.copytree(file.parent, folder / "config", symlinks=True)
    for path in HERE.glob("migration*.py"):
        shutil.copy2(path, folder)
    (folder / "rollback.sh").write_text(
        'set -eu\ncd -P "$(dirname "$0")"\nexec python3 -I migration.py rollback\n'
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
    print("Backup:", folder, flush=True)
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
    except BaseException:
        rollback()
        raise
    print("Panel ready. Verify login, subscriptions and nodes.")
    print("Rollback: sudo bash", CURRENT / "rollback.sh")


def interrupt(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    try:
        require(
            not os.getenv("DOCKER_HOST")
            and docker(
                "context", "inspect", "-f", "{{.Endpoints.docker.Host}}"
            )
            == "unix:///var/run/docker.sock",
            "Use the default local Docker socket.",
        )
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(
            ROOT.stat().st_uid == 0
            and not ROOT.stat().st_mode & 0o077
            and not ROOT.is_symlink(),
            "Use a private root-owned backup directory.",
        )
        with (ROOT / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if sys.argv[1:] == ["rollback"]:
                require(
                    CURRENT.resolve() == HERE,
                    "This rollback is no longer active.",
                )
                rollback()
            else:
                migrate()
    except BaseException as error:
        print(
            str(error)
            if type(error) is RuntimeError
            else "Migration stopped. Check Docker, Compose, configuration and database permissions."
        )
        if CURRENT.is_symlink():
            print(
                "Review backup and retry recovery: sudo bash",
                CURRENT / "rollback.sh",
            )
        sys.exit(1)
