import json
import sys

import pytest

from tools import advisory_summary as policy


def report(level, version="3.14.11-r0"):
    return {
        "distro": {"name": "alpine"},
        "matches": [
            {
                "vulnerability": {"id": "CVE-2025-15367", "severity": level},
                "artifact": {
                    "type": "apk",
                    "name": "python3",
                    "version": version,
                },
            }
        ],
    }


@pytest.mark.parametrize(
    "level", ["Critical", "High", "Medium", "Low", "Unknown"]
)
def test_source_blocks_advisories(level):
    assert policy.evaluate(report(level))[1] == 1


def test_image_requires_exact_backport():
    assert policy.evaluate(report("Medium", "other"), True)[1] == 1
    assert policy.evaluate(report("High"), True)[1] == 1
    assert policy.evaluate(report("Negligible"), True)[1] == 0
    with pytest.raises(ValueError):
        policy.evaluate({"matches": {}})


def sqlite_report(**changes):
    values = {
        "id": "CVE-2026-154739",
        "severity": "High",
        "type": "apk",
        "name": "sqlite-libs",
        "version": "3.55.0-r0",
        "distro": "alpine",
        **changes,
    }
    return {
        "distro": {"name": values["distro"]},
        "matches": [
            {
                "vulnerability": {
                    "id": values["id"],
                    "severity": values["severity"],
                },
                "artifact": {
                    k: values[k] for k in ("type", "name", "version")
                },
            }
        ],
    }


def test_accepts_only_the_reviewed_sqlite_findings():
    for advisory, severity in policy.SQLITE_ACCEPTED:
        accepted = sqlite_report(id=advisory, severity=severity.title())
        assert policy.evaluate(accepted, True)[1:] == (0, set())
        assert policy.evaluate(accepted)[1] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "CVE-2026-999999"},
        {"severity": "Critical"},
        {"version": "3.55.0-r1"},
        {"version": "3.55.1-r0"},
        {"name": "sqlite"},
        {"type": "python"},
        {"distro": "debian"},
    ],
)
def test_other_sqlite_findings_still_block(changes):
    assert policy.evaluate(sqlite_report(**changes), True)[1] == 1


@pytest.mark.parametrize("verified", [True, False])
def test_backport_requires_file_verification(tmp_path, monkeypatch, verified):
    source = tmp_path / "report.json"
    source.write_text(json.dumps(report("Medium")))
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(sys, "argv", ["check", str(source), "--image"])
    monkeypatch.setattr(policy, "verified_files", lambda files: verified)
    if verified:
        policy.main()
    else:
        with pytest.raises(SystemExit):
            policy.main()
    assert "Medium 1" in summary.read_text()


def test_digest_checks_file_contents(tmp_path):
    path = tmp_path / "module.py"
    path.write_bytes(b"abc")
    digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert policy.matches_digest(path, digest)
    path.write_bytes(b"changed")
    assert not policy.matches_digest(path, digest)


def test_container_removed_on_copy_error(monkeypatch):
    commands = []
    monkeypatch.setattr(
        policy.subprocess, "check_output", lambda *a, **kw: "fixture\n"
    )

    def run(command, check):
        commands.append(command)
        if command[1] == "cp":
            raise OSError("copy failed")

    monkeypatch.setattr(policy.subprocess, "run", run)
    with pytest.raises(OSError):
        policy.verified_files([("poplib.py", "unused")])
    assert commands[0][2] == "fixture:/usr/lib/python3.14/poplib.py"
    assert commands[-1] == ["docker", "rm", "fixture"]


@pytest.mark.parametrize(
    "advisory,level",
    [("CVE-2026-103995", "Low"), ("CVE-2026-147483", "Medium")],
)
def test_http_fix_requires_exact_package(advisory, level):
    data = report(level)
    match = data["matches"][0]
    match["vulnerability"]["id"] = advisory
    _, blocked, files = policy.evaluate(data, True)
    assert blocked == 0
    assert {name for name, _ in files} == {"http/client.py"}
    for field in ("version", "name", "type"):
        original = match["artifact"][field]
        match["artifact"][field] = "unknown"
        assert policy.evaluate(data, True)[1] == 1
        match["artifact"][field] = original
    data["distro"]["name"] = "unknown"
    assert policy.evaluate(data, True)[1] == 1
