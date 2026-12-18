"""Switch only the panel, retaining its compatible live SQLite database."""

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
import migration_compose as compose
import migration_db as db

ROOT = Path("/var/backups/marzneshin")
CURRENT = ROOT / "current"
IMAGE = "docker.io/amiramini/marzneshin@sha256:5610ec767bbef618d359d650229e55f491fb03db138cbf563472a6d0e408bf0f"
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
    # Both release images wrap Python in sh, which can swallow Docker's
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
    stop(file, project, (state["old"], state["image"]))
    db.check(Path(state["database"]))
    replace(file, (folder / "previous").read_bytes())
    start(file, project, state["env"], state["old"])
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
    database = data / "db.sqlite3"
    require(not database.is_symlink(), "Database symlinks are unsupported.")
    require(
        (file.parent / ".env").is_file(), "Expected the upstream .env file."
    )
    for a, b in [(data, file.parent), (ROOT, data), (ROOT, file.parent)]:
        require(
            a != b and a not in b.parents and b not in a.parents,
            "Use separate data, configuration and backup directories.",
        )
    require(
        not any(p.is_symlink() for p in data.rglob("*")),
        "Back up linked data manually.",
    )
    signature = fingerprint(file.parent)
    db.check(database)
    ready(file, project, env, old)
    print("Checking published v0.8.1 on an isolated SQLite snapshot…")
    docker("pull", IMAGE)
    image = docker("image", "inspect", "-f", "{{.Id}}", IMAGE)
    require(image != old, "Already running v0.8.1.")
    size = sum(
        p.stat().st_size
        for root in (data, file.parent)
        for p in root.rglob("*")
        if p.is_file()
    )
    image_size = int(docker("image", "inspect", "-f", "{{.Size}}", old))
    require(
        shutil.disk_usage(ROOT).free > 3 * size + 2 * image_size + 100_000_000,
        "Free more backup disk space.",
    )
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        copy = Path(temp) / "db.sqlite3"
        counts = db.backup(database, copy)
        docker(
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{temp}:/stage",
            "-e",
            "SQLALCHEMY_DATABASE_URL=sqlite:////stage/db.sqlite3",
            IMAGE,
            "alembic",
            "upgrade",
            "head",
        )
        require(db.check(copy) == counts, "Staging changed record counts.")
    candidate = compose.candidate(file, project, IMAGE)
    print(
        f"Project {project}, {file}, SQLite {database}, port {int(env.get('UVICORN_PORT',8000))}"
    )
    print("Pause other writers and deployments. Only the panel will restart.")
    print(
        "Rollback keeps live writes. It cannot undo deletions or external node changes."
    )
    if input("Switch to v0.8.1? [y/N] ").strip().lower() not in ("y", "yes"):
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
                database=str(database),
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
    print("Backup:", folder, flush=True)
    CURRENT.symlink_to(folder)
    try:
        stop(file, project, (old,), cid)
        shutil.copytree(data, folder / "data", symlinks=True)
        counts = db.backup(database, folder / "snapshot.sqlite3")
        require(
            counts == db.check(database)
            and fingerprint(file.parent) == signature,
            "Deployment changed during backup.",
        )
        replace(file, candidate)
        start(file, project, env, image)
        db.check(database)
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
            else "Migration stopped. Check Docker, Compose, configuration and SQLite permissions."
        )
        if CURRENT.is_symlink():
            print(
                "Review backup and retry recovery: sudo bash",
                CURRENT / "rollback.sh",
            )
        sys.exit(1)
