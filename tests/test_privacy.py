import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


CHECK = Path(__file__).resolve().parents[1] / "tools" / "check_privacy.py"
PRIVATE_DOMAIN = ".".join(("fabricated-contact", "test"))
PRIVATE_EMAIL = "@".join(("fixture", PRIVATE_DOMAIN))
MARKER = ".".join(("fabricated-marker", "only"))


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, *args):
    git(repo, "add", "--all")
    git(repo, "commit", "-m", "Record revision", *args)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def revision(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "core.hooksPath", ".git/no-hooks")
    (tmp_path / "notes.txt").write_text("Initial notes\n", encoding="utf-8")
    return tmp_path, commit(tmp_path)


def check(revision, head, *, event=None, terms=None, token=None):
    repo, base = revision
    env = os.environ.copy()
    env.pop("GITHUB_EVENT_PATH", None)
    env.pop("PRIVACY_TERMS", None)
    env.pop("PRIVACY_TOKEN_HASHES", None)
    if token:
        env["PRIVACY_TOKEN_HASHES"] = hashlib.sha256(
            token.encode()
        ).hexdigest()
    if event is not None:
        event_path = repo / ".git" / "event.json"
        event_path.write_text(
            json.dumps({"pull_request": event}), encoding="utf-8"
        )
        env["GITHUB_EVENT_PATH"] = str(event_path)
    if terms is not None:
        env["PRIVACY_TERMS"] = terms
    return subprocess.run(
        [sys.executable, "-I", str(CHECK), base, head],
        cwd=repo,
        env=env,
        capture_output=True,
        encoding="utf-8",
    )


def assert_blocked(result, *values):
    assert result.returncode == 1
    for output in (result.stdout, result.stderr):
        for value in values:
            assert value.casefold() not in output.casefold()


def test_accepts_example_and_github_noreply_addresses(revision):
    repo, _ = revision
    noreply = "12345+fixture@users.noreply.github.com"
    (repo / "notes.txt").write_text(
        f"test@example.com\n{noreply}\n", encoding="utf-8"
    )
    head = commit(repo, "--author", f"Fixture <{noreply}>")
    assert check(revision, head).returncode == 0


def test_checks_commits_even_when_content_was_removed(revision):
    repo, _ = revision
    added = repo / "temporary.txt"
    added.write_text(f"{PRIVATE_EMAIL}\n", encoding="utf-8")
    commit(repo)
    added.unlink()
    assert_blocked(
        check(revision, commit(repo)), PRIVATE_EMAIL, PRIVATE_DOMAIN
    )


@pytest.mark.parametrize("field", ["title", "body", "ref"])
def test_checks_pull_request_metadata(revision, field):
    repo, _ = revision
    head = commit(repo, "--allow-empty")
    event = {"title": "Update notes", "body": None, "head": {"ref": "notes"}}
    if field == "ref":
        event["head"][field] = PRIVATE_EMAIL
    else:
        event[field] = PRIVATE_EMAIL
    assert_blocked(
        check(revision, head, event=event), PRIVATE_EMAIL, PRIVATE_DOMAIN
    )


def test_checks_commit_author(revision):
    repo, _ = revision
    head = commit(
        repo, "--allow-empty", "--author", f"Fixture <{PRIVATE_EMAIL}>"
    )
    assert_blocked(check(revision, head), PRIVATE_EMAIL, PRIVATE_DOMAIN)


def test_blocks_forbidden_path(revision):
    repo, _ = revision
    path = "fixture-config/.env"
    (repo / path).parent.mkdir()
    (repo / path).touch()
    git(repo, "add", "--force", "--", path)
    assert_blocked(check(revision, commit(repo)), path, "fixture-config")


def test_custom_terms_are_case_insensitive_literal_substrings(revision):
    repo, _ = revision
    terms = f"unused fixture phrase\n{MARKER}"
    notes = repo / "notes.txt"
    notes.write_text(MARKER.replace(".", "-") + "\n", encoding="utf-8")
    assert check(revision, commit(repo), terms=terms).returncode == 0
    notes.write_text(f"prefix{MARKER.upper()}suffix\n", encoding="utf-8")
    assert_blocked(check(revision, commit(repo), terms=terms), MARKER)


def test_restricted_token_in_commit_message(revision):
    repo, _ = revision
    token = "syntheticmarker"
    head = commit(repo, "--allow-empty", "-m", token.upper())
    assert_blocked(check(revision, head, token=token), token)


@pytest.mark.parametrize(
    "value",
    [
        "gh" + "p_" + "Z" * 36,
        "/" + "home/" + "sampleuser" + "/file",
        "+" + "1" + "202" + "555" + "0142",
        "-----BEGIN " + "PRIVATE KEY-----",
        "unreadable" + chr(0) + "data",
    ],
)
def test_redacts_sensitive_content(revision, value):
    repo, _ = revision
    (repo / "notes.txt").write_text(value, encoding="utf-8")
    assert_blocked(check(revision, commit(repo)), value)


def test_lockfile_versions_are_not_email_addresses(revision):
    repo, _ = revision
    lock = repo / "dashboard/pnpm-lock.yaml"
    lock.parent.mkdir()
    packages = "widget" + "@" + "2.3.4(helper" + "@" + "1.0.0-beta.2)"
    lock.write_text(packages, encoding="utf-8")
    assert check(revision, commit(repo)).returncode == 0
    (repo / "notes.txt").write_text(packages, encoding="utf-8")
    assert_blocked(check(revision, commit(repo)), packages)


@pytest.mark.parametrize(
    "address", [PRIVATE_EMAIL, "contact" + "@" + "1.2.3.example.test"]
)
def test_lockfile_still_blocks_contact_addresses(revision, address):
    repo, _ = revision
    lock = repo / "dashboard/pnpm-lock.yaml"
    lock.parent.mkdir()
    lock.write_text("deprecated: contact " + address, encoding="utf-8")
    assert_blocked(check(revision, commit(repo)), address)
