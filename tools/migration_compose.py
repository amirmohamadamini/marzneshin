"""Discover an upstream Compose panel without printing resolved secrets."""

import json
import re
import subprocess
from pathlib import Path

LABEL = "com.docker.compose."
TARGET = "/var/lib/marzneshin"
VERBS = {
    "config",
    "exec",
    "info",
    "inspect",
    "ls",
    "ps",
    "pull",
    "rm",
    "run",
    "save",
    "stop",
    "tag",
    "up",
    "update",
    "version",
}


def docker(*args, content=None, timeout=60):
    try:
        return subprocess.run(
            ["docker", *args],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=timeout,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        # Name only the subcommand: arguments and output can hold settings.
        verbs = [a for a in args if a in VERBS]
        command = " ".join(
            (["compose"] if args[0] == "compose" else []) + verbs[:1]
        ) or str(args[0])
        raise RuntimeError(
            f"The command 'docker {command}' failed. Check that Docker is "
            "running and the panel's Compose files are valid."
        ) from None


def discover():
    ids = (
        docker(
            "ps",
            "--no-trunc",
            "--quiet",
            "--filter",
            f"label={LABEL}service=marzneshin",
        )
        .decode()
        .split()
    )
    matches = []
    for cid in ids:
        labels = json.loads(docker("inspect", cid))[0]["Config"]["Labels"]
        if labels.get(LABEL + "oneoff", "").lower() == "true":
            continue
        project = labels.get(LABEL + "project", "")
        path = labels.get(LABEL + "project.config_files", "")
        file = Path(path)
        if (
            re.fullmatch("[a-z0-9][a-z0-9_-]*", project)
            and "," not in path
            and file.is_absolute()
            and str(file.parent) == labels.get(LABEL + "project.working_dir")
            and file.is_file()
            and not file.is_symlink()
        ):
            matches.append((file, project, cid))
    if not matches:
        raise RuntimeError(
            "No running Marzneshin panel was found. Start the panel (for "
            "example: sudo marzneshin restart) and run this again. Panels "
            "started from several Compose files need the manual guide."
        )
    if len(matches) == 1:
        return matches[0]
    print("Several Marzneshin panels are running:")
    for index, (file, project, cid) in enumerate(matches, 1):
        print(f"  {index}. {project} ({file})")
    choice = input(
        f"Which one should be migrated? [1-{len(matches)}] "
    ).strip()
    if choice not in map(str, range(1, len(matches) + 1)):
        raise RuntimeError(
            "No valid panel number was entered. Nothing was changed."
        )
    return matches[int(choice) - 1]


def config(file, project, content=None):
    return json.loads(
        docker(
            "compose",
            "--project-directory",
            str(file.parent),
            "-p",
            project,
            "-f",
            str(file) if content is None else "-",
            "config",
            "--format",
            "json",
            content=content,
        )
    )


def inspect_panel(file, project, cid):
    if docker(
        "compose", "-p", project, "-f", file, "ps", "-q", "marzneshin"
    ).decode().split() != [cid]:
        raise RuntimeError("Expected one matching live panel.")
    service = config(file, project)["services"]["marzneshin"]
    panel = json.loads(docker("inspect", cid))[0]
    live = panel["Config"]
    image = json.loads(docker("image", "inspect", panel["Image"]))[0]["Config"]
    env = service.get("environment", {})
    expected = dict(item.split("=", 1) for item in image.get("Env") or [])
    expected.update(env)
    if live["Image"] != service.get("image"):
        raise RuntimeError("The live image reference differs from Compose.")
    if dict(item.split("=", 1) for item in live["Env"]) != expected:
        raise RuntimeError("The live environment differs from Compose.")
    if (
        not panel["State"]["Running"]
        or panel["HostConfig"].get("PidMode") not in ("", None, "private")
        or service.get("pid")
        or service.get("privileged")
        or service.get("network_mode") != "host"
        or panel["HostConfig"]["NetworkMode"] != "host"
        or any(
            service.get(k) for k in ("command", "entrypoint", "build", "user")
        )
        or any(
            (live.get(k) or None) != (image.get(k) or None)
            for k in ("Cmd", "Entrypoint", "User")
        )
    ):
        raise RuntimeError(
            "Panel settings differ from standard Compose. See the manual guide."
        )
    volumes = service.get("volumes", [])
    mounts = panel["Mounts"]
    if (
        len(volumes) != 1
        or len(mounts) != 1
        or mounts[0]["Type"] != "bind"
        or volumes[0]["type"] != "bind"
        or volumes[0]["target"] != TARGET
        or mounts[0]["Destination"] != TARGET
        or volumes[0]["source"] != mounts[0]["Source"]
        or not mounts[0]["RW"]
        or volumes[0].get("read_only")
    ):
        raise RuntimeError(
            "Use the manual guide for custom mounts or databases."
        )
    data = Path(mounts[0]["Source"])
    if data.resolve() != data or not data.is_dir():
        raise RuntimeError("Expected a local panel data directory.")
    if env.get("SQLALCHEMY_DATABASE_URL") != f"sqlite:///{TARGET}/db.sqlite3":
        return data, env, panel["Image"]
    db = data / "db.sqlite3"
    if not db.is_file() or db.is_symlink():
        raise RuntimeError("Check the SQLite bind mount and database file.")
    check_shared(db, cid)
    return data, env, panel["Image"]


def check_shared(db, cid=None):
    for other in docker("ps", "-q", "--no-trunc").decode().split():
        if other == cid:
            continue
        for mount in json.loads(docker("inspect", other))[0]["Mounts"]:
            source = Path(mount.get("Source", ""))
            if source.is_absolute() and (source == db or source in db.parents):
                raise RuntimeError(
                    "Another running container can access this database."
                )


def candidate(file, project, image):
    before = config(file, project)
    panel = before["services"]["marzneshin"]
    panel["image"] = image
    source = file.read_bytes()
    block = re.search(
        rb"(?m)^  marzneshin:[ \t]*\r?\n(?s:.*?)(?=^ {0,2}\S|\Z)",
        source,
    )
    if block:
        edited, count = re.subn(
            rb"(?m)^    image:[ \t]*[^\r\n]+",
            lambda m: b"    image: " + image.encode(),
            block[0],
        )
        result = source[: block.start()] + edited + source[block.end() :]
        if count == 1 and config(file, project, result) == before:
            return result
    raise RuntimeError(
        "Cannot safely replace only the panel image. Use the manual guide."
    )
