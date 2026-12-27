"""Run host commands against disposable Compose files and fake executables."""

from pathlib import Path
import re
import stat
import subprocess

import pytest

from tools.migration import IMAGE


@pytest.fixture
def host(tmp_path):
    project = tmp_path / "etc" / "marzneshin"
    project.mkdir(parents=True)
    (project / "repository").write_text("Example/Marzneshin\n")
    file = project / "docker-compose.yml"
    file.write_text(
        f"services:\n  marzneshin:\n    image: {IMAGE}"
        + "\n  db:\n    image: postgres:16\n"
    )
    script = (
        Path("script.sh")
        .read_text()
        .replace("/etc/opt", str(tmp_path / "etc"))
        .replace("/usr/local/bin", str(tmp_path))
        .replace("/var/lib", str(tmp_path / "data"))
    )
    manager = tmp_path / "manager"
    manager.write_text(script)
    for name, body in {
        "id": "echo 0",
        "sleep": "",
        "docker": """echo "$*" >> "$LOG"
case "$*" in
  "pull "*) exit "${PULL:-0}" ;;
  "image inspect "*ghcr.io*) echo "${IMAGE_ID-new}" ;;
  "image inspect "*) echo old ;;
  *"ps -q marzneshin"|*"ps -aq marzneshin") echo "${STATE-running}" ;;
  "inspect "*) echo "${CONTAINER_USER:-}" ;;
  *"node certificate") echo "$CERTIFICATE" ;;
esac""",
        "curl": """echo "$*" >> "$LOG"
master=https://raw.githubusercontent.com/${REPO:=Example/Marzneshin}/master/
case "$*" in
  *api.github.com/repositories/$REPO_ID|*api.github.com/repos/$REPO)
    echo '{"id":'$REPO_ID',"full_name":"'$REPO'","parent":{"id":1}}' ;;
  *api.github.com/repos/*)
    [[ -n ${OTHER_ID:-} ]] && echo '{"id":'$OTHER_ID',"full_name":"x/y"}' ;;
  *"$master"script.sh*) printf '#!/bin/bash\\necho updated\\n' > "${!#}" ;;
  *"$master"*) all=$*; path=${all#*"$master"}; cp "$CHECKOUT/${path%% *}" "${!#}" ;;
  *) exit 22 ;;
esac""",
        "chown": "",
    }.items():
        tool = tmp_path / name
        tool.write_text("#!/bin/bash\n" + body)
        tool.chmod(0o700)
    log = tmp_path / "calls"

    def run(*args, ok=True, answers="", **env):
        log.write_text("")
        result = subprocess.run(
            ["bash", manager, *args],
            capture_output=True,
            input=answers,
            text=True,
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "LOG": str(log),
                "CHECKOUT": str(Path.cwd()),
                "REPO_ID": "1493312758",
                **env,
            },
        )
        output = result.stdout + result.stderr
        assert (result.returncode == 0) == ok, output
        return log.read_text() + output

    return file, run


def test_update_from_fork_only(host):
    file, run = host
    before = file.read_bytes()
    same = run("update", IMAGE_ID="old")
    assert "script.sh" not in same
    assert file.read_bytes() == before
    calls = run("update", PULL="1", ok=False)
    assert file.read_bytes() == before and " up " not in calls
    calls = run("update")
    assert "pull ghcr.io/example/marzneshin-panel:latest" in calls
    assert "image: ghcr.io/example/marzneshin-panel:latest" in file.read_text()
    assert "image: postgres:16" in file.read_text()
    assert "up -d --no-deps marzneshin" in calls
    assert (
        "raw.githubusercontent.com/Example/Marzneshin/master/script.sh"
        in calls
    )
    assert " down" not in calls
    assert "pull marzneshin" in run("update")
    assert (
        "raw.githubusercontent.com/Example/Marzneshin/master/script.sh"
        in run("install-script", GITHUB_TOKEN="fixture")
    )


def test_host_commands(host):
    file, run = host
    assert "exec -T" in run("cli", "user", "list")
    assert " up -d" in run("up", "-n", STATE="")
    assert "logs" in run("logs", "-n")
    assert " down" in run("down")
    assert " up -d" in run("restart", "--no-logs")
    run("uninstall", answers="n\n", ok=False)
    assert file.exists()
    run("uninstall", answers="y\nn\n")
    assert not file.exists()


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_update_follows_the_repository_number(host):
    file, run = host
    project = file.parent
    run("update")
    # Renamed: the number leads to the new name, for the image as well.
    calls = run("update", REPO="New-Owner/marzneshin")
    assert "pull ghcr.io/new-owner/marzneshin-panel:latest" in calls
    assert "New-Owner/marzneshin/master/script.sh" in calls
    assert "image: ghcr.io/new-owner/" in file.read_text()
    assert (project / "repository").read_text() == "New-Owner/marzneshin\n"
    assert (project / "repository_id").read_text() == "1493312758\n"


def test_update_without_a_saved_number(host):
    file, run = host
    project = file.parent
    before = file.read_bytes()
    # The saved name now belongs to another repository.
    renamed = {"REPO": "New/marzneshin", "OTHER_ID": "7"}
    calls = run("update", ok=False, **renamed)
    assert "script.sh" not in calls and "pull" not in calls
    assert "sudo MARZNESHIN_REPO=New/marzneshin marzneshin update" in calls
    assert "MARZNESHIN_REPO=Example/Marzneshin only if" in calls
    # GitHub cannot be reached.
    assert "script.sh" not in run("update", ok=False, REPO_ID="0")
    assert file.read_bytes() == before
    assert not (project / "repository_id").exists()
    # A fork that the operator confirms keeps its own number.
    own = {"REPO": "Example/Marzneshin", "REPO_ID": "42"}
    run("update", MARZNESHIN_REPO="Example/Marzneshin", **own)
    assert (project / "repository_id").read_text() == "42\n"
    assert "master/script.sh" in run("update", **own)


def test_update_moves_to_the_publisher_that_the_message_names(host):
    file, run = host
    old = "ghcr.io/example/marzneshin-panel:nightly"
    file.write_text(file.read_text().replace(IMAGE, old))
    calls = run(
        "update", MARZNESHIN_REPO="New/marzneshin", REPO="New/marzneshin"
    )
    assert "New/marzneshin/master/script.sh" in calls
    assert "image: ghcr.io/new/marzneshin-panel:nightly" in file.read_text()
    saved = file.parent / "repository"
    assert saved.read_text() == "New/marzneshin\n"


@pytest.mark.parametrize("database", ["sqlite", "mysql", "mariadb"])
def test_install_uses_private_files_and_random_passwords(host, database):
    file, run = host
    data = file.parent.parent.parent / "data"
    for path in file.parent.iterdir():
        path.unlink()
    file.parent.rmdir()
    passwords = []
    for _ in range(2):
        output = run(
            "install",
            "--fresh",
            "-d",
            database,
            MARZNESHIN_REPO="Example/Marzneshin",
            STATE="",
        )
        text = file.read_text()
        settings = (file.parent / ".env").read_text()
        assert "image: ghcr.io/example/marzneshin-panel:latest" in text
        assert "12341234" not in text + settings
        found = re.findall(r"^DB_(?:ROOT_)?PASSWORD=(\S+)$", settings, re.M)
        assert len(found) == (0 if database == "sqlite" else 2)
        for password in found:
            assert re.fullmatch(r"[\w-]{24,}", password)
            assert password not in output + text
        passwords += found
        for path in file, file.parent / ".env":
            assert mode(path) == 0o600
        for path in file.parent, data / "marzneshin", data / "marznode":
            assert mode(path) == 0o700
        config = data / "marznode/xray_config.json"
        assert (
            config.read_text() == Path("deploy/xray_config.json").read_text()
        )
        subprocess.run(["rm", "-r", file.parent, data], check=True)
        (file.parent.parent.parent / "marzneshin").unlink()
    assert len(set(passwords)) == len(passwords)


def test_repeated_install_keeps_database_and_node_config(host):
    file, run = host
    data = file.parent.parent.parent / "data"
    (data / "marzneshin/mysql").mkdir(parents=True)
    (data / "marzneshin/mysql/ibdata1").touch()
    (data / "marznode").mkdir()
    config = data / "marznode/xray_config.json"
    config.write_text("{}")
    file.write_text(
        "services:\n  marzneshin:\n    image: x/marzneshin:latest\n"
        "  db:\n    image: mysql:latest\n    environment:\n"
        "      MYSQL_ROOT_PASSWORD: 12341234\n"
    )
    before = file.read_text()
    run("install", "-d", "mysql", "-n", answers="y\n", STATE="")
    assert file.read_text() == before.replace(
        "x/marzneshin:latest", "ghcr.io/example/marzneshin-panel:nightly"
    )
    assert config.read_text() == "{}"
    # Another kind of database cannot use these files.
    run("install", "-d", "mariadb", answers="y\n", STATE="", ok=False)


def test_update_warns_about_the_default_password(host):
    file, run = host
    assert "default password" not in run("update")
    text = file.read_text()
    for line in (
        "MYSQL_ROOT_PASSWORD: 12341234",
        "SQLALCHEMY_DATABASE_URL: mysql+pymysql://root:{}@127.0.0.1/x".format(
            12341234
        ),
    ):
        file.write_text(f"{text}    environment:\n      {line}\n")
        output = run("update")
        assert "migration.md#database-passwords" in output
        assert "12341234" not in output


@pytest.mark.parametrize("user, private", [("", True), ("10001:10001", False)])
def test_update_restricts_database_files(host, user, private):
    file, run = host
    data = file.parent.parent.parent / "data/marzneshin"
    data.mkdir(parents=True)
    files = [data / f"db.sqlite3{end}" for end in ("", "-wal", "-shm")]
    for path in files:
        path.touch()
        path.chmod(0o664)
    run("update", CONTAINER_USER=user)
    assert {mode(path) for path in files} == {0o600 if private else 0o664}


def test_node_tls_is_optional_and_keeps_a_copy(host):
    file, run = host
    template = Path("deploy/docker-compose-sqlite.yml").read_text()
    file.write_text(template)
    node = file.parent.parent.parent / "data/marznode"
    node.mkdir(parents=True)
    # A panel without the command: nothing changes.
    run("node-tls", ok=False, CERTIFICATE="No such command")
    assert file.read_text() == template
    calls = run("node-tls", CERTIFICATE="-----BEGIN CERTIFICATE-----")
    text = file.read_text()
    assert text.count("INSECURE") == 1 and 'INSECURE: "False"' in text
    assert "SSL_CLIENT_CERT_FILE" in text and "./server" not in text
    assert "XRAY_CONFIG_PATH" in text
    assert mode(node / "client.pem") == 0o600
    assert "node use-tls" in calls and "restart marzneshin" in calls
    copy = file.with_name("docker-compose.yml.before-node-tls")
    assert copy.read_text() == template
    run("node-tls", ok=False, CERTIFICATE="-----BEGIN CERTIFICATE-----")
    assert copy.read_text() == template
