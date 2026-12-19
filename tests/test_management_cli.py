"""Run host commands against disposable Compose files and fake executables."""

from pathlib import Path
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
        "docker": """echo "$*" >> "$LOG"
case "$*" in
  "pull "*) exit "${PULL:-0}" ;;
  "image inspect "*ghcr.io*) echo "${IMAGE_ID-new}" ;;
  "image inspect "*) echo old ;;
  *"ps -q marzneshin") echo "${STATE-running}" ;;
esac""",
        "curl": '''echo "$*" >> "$LOG"
printf '#!/bin/bash\\necho updated\\n' > "${!#}"''',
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
            env=dict(PATH=f"{tmp_path}:/usr/bin:/bin", LOG=str(log), **env),
        )
        assert (result.returncode == 0) == ok, result.stderr
        return log.read_text()

    return file, run


def test_update_from_fork_only(host):
    file, run = host
    before = file.read_bytes()
    same = run("update", IMAGE_ID="old")
    assert "raw.githubusercontent.com" not in same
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
