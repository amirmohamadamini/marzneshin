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
TOOL = "".join(("cla", "ude"))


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
        env["PRIVACY_TOKEN_HASHES"] = " ".join(
            hashlib.sha256(value.encode()).hexdigest()
            for value in ([token] if isinstance(token, str) else token)
        )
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


def test_tool_name_and_footer_are_allowed_even_when_hashed(revision):
    repo, _ = revision
    footer = f"Generated with {TOOL.title()} Code"
    head = commit(repo, "--allow-empty", "-m", f"Update notes\n\n{footer}")
    event = {
        "title": f"Update notes with {TOOL}",
        "body": f"Notes.\n\n---\n_{footer}_",
        "head": {"ref": f"{TOOL}/notes"},
    }
    result = check(revision, head, event=event, token=[TOOL, "privatename"])
    assert result.returncode == 0, result.stdout


def test_other_hashed_tokens_stay_blocked_next_to_tool_names(revision):
    repo, _ = revision
    head = commit(
        repo, "--allow-empty", "-m", f"Generated with {TOOL} by Privatename"
    )
    assert_blocked(
        check(revision, head, token=[TOOL, "privatename"]), "privatename"
    )


@pytest.mark.parametrize(
    "link",
    [
        "https://" + "assistant.example/code/" + "session_" + "A1b2C3d4E5",
        "https://"
        + "assistant.example/code/project/"
        + "chan_"
        + "x1?thread=y",
        "https://" + "assistant.example/chat/" + "0f1e2d3c-4b5a",
        "https://" + "chat.example/c/" + "0f1e2d3c-4b5a-6978",
        "https://" + "chat.example/agent/tasks/" + "task_e_0f1e2d",
    ],
)
def test_blocks_assistant_session_links(revision, link):
    repo, _ = revision
    head = commit(repo, "--allow-empty", "-m", f"See {link}")
    assert_blocked(check(revision, head), link)


ASSISTANT = TOOL + ".ai"
FOOTER_LINK = "https://" + TOOL + ".com/" + TOOL + "-code"
PRODUCT = f"{TOOL.title()} Code"


@pytest.mark.parametrize(
    "link",
    [
        "https://" + ASSISTANT + "/code/" + "session_" + "01AbCdEf9z",
        "https://"
        + ASSISTANT
        + "/chat/"
        + "6f1e2d3c-4b5a-4978-8a1b-0c2d3e4f5a6b",
        "https://" + ASSISTANT + "/project/" + "0198a1b2c3d4e5f6",
        "https://" + "chat.example/share/" + "0f1e2d3c-4b5a-6978",
        "https://" + "assistant.example/x?thread=" + "cmsg_" + "0abc",
    ],
)
def test_blocks_known_and_provider_specific_session_links(revision, link):
    repo, _ = revision
    (repo / "notes.txt").write_text(f"See {link}\n", encoding="utf-8")
    assert_blocked(check(revision, commit(repo)), link)


@pytest.mark.parametrize(
    "link",
    [
        "https://" + "docs.example.org/share/getting-started-guide",
        "https://" + "forum.example.com/c/community-guidelines",
        "https://" + "api.example.com/v2/session_management/overview",
        "https://" + "pkg.example/chat/channel-settings",
        "https://" + "shop.example/c/12345678",
        "https://" + ASSISTANT + "/code",
        FOOTER_LINK,
    ],
)
def test_allows_unrelated_public_urls(revision, link):
    repo, _ = revision
    (repo / "notes.txt").write_text(f"See {link}\n", encoding="utf-8")
    result = check(revision, commit(repo))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "footer",
    [
        f"Generated with [{PRODUCT}]({FOOTER_LINK})",
        "\N{ROBOT FACE} " + f"Generated with [{PRODUCT}]({FOOTER_LINK})",
        f"_Generated by [{PRODUCT}](https://{ASSISTANT}/code)_",
        "Assist" + "ed-by: " + "Co" + "dex",
        "Co-Auth" + f"ored-By: {TOOL.title()} Opus 5.5",
        "# Generated by the protocol buffer compiler.  DO NOT EDIT!",
    ],
)
def test_allows_tool_only_footers(revision, footer):
    repo, _ = revision
    head = commit(repo, "--allow-empty", "-m", f"Update notes\n\n{footer}")
    event = {
        "title": "Update notes",
        "body": f"Notes.\n\n---\n{footer}",
        "head": {"ref": "notes"},
    }
    result = check(revision, head, event=event, token=TOOL)
    assert result.returncode == 0, result.stdout


NAME = "Fixture" + " " + "Person"


@pytest.mark.parametrize(
    "footer",
    [
        # None of these names is configured as a blocked term or hash.
        f"Generated with {PRODUCT} by {NAME}",
        f"_Generated by [{PRODUCT}]({FOOTER_LINK}) for {NAME}_",
        "_Request"
        + "ed by **"
        + NAME
        + "** · [project thread](https://x.example)_",
        "Co-Auth"
        + "ored-By: "
        + NAME
        + " <1+fixture@users.noreply.github.com>",
        "Assist" + "ed-by: " + NAME,
        '<!-- attribution: {"github_' + 'login":"fixture"} -->',
    ],
)
def test_blocks_personal_attribution(revision, footer):
    repo, _ = revision
    for where in ("commit", "body"):
        head = commit(
            repo,
            "--allow-empty",
            "-m",
            f"Update notes\n\n{footer}" if where == "commit" else "Update",
        )
        event = {
            "title": "Update notes",
            "body": footer if where == "body" else "",
            "head": {"ref": "notes"},
        }
        result = check(revision, head, event=event)
        assert result.returncode == 1, (where, result.stdout)
        assert "personal attribution" in result.stdout
        assert NAME.casefold() not in result.stdout.casefold()


def test_license_notices_pass(revision):
    repo, _ = revision
    license_text = (CHECK.parents[1] / "LICENSE").read_text(encoding="utf-8")
    (repo / "LICENSE").write_text(license_text, encoding="utf-8")
    result = check(revision, commit(repo))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "link",
    [
        # Blocked by the older rule too: they must stay blocked.
        "https://" + "g.co/gemini/share/" + "ab12cd34ef56",
        "https://app." + ASSISTANT + "/chat/" + "0123abcd",
        "https://" + "x.example/c/" + "68ab12cd34ef5678",
        "https://" + ASSISTANT + "/share/" + "myproject",
        "https://" + ASSISTANT + "/code/" + "session_" + "abcdefghij",
    ],
)
def test_keeps_blocking_older_session_link_forms(revision, link):
    repo, _ = revision
    (repo / "notes.txt").write_text(f"See {link}\n", encoding="utf-8")
    assert_blocked(check(revision, commit(repo)), link)


@pytest.mark.parametrize(
    "line",
    [
        f"Generated by {PRODUCT} on 2026-01-01",
        f"Generated with {PRODUCT} via the CLI",
        "- prompt" + "ed by an expired token, the job retried",
    ],
)
def test_allows_ordinary_attribution_like_lines(revision, line):
    repo, _ = revision
    (repo / "notes.txt").write_text(line + "\n", encoding="utf-8")
    result = check(revision, commit(repo))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "line",
    [
        "Request" + "ed-by: " + NAME,
        "<!-- attribution: {'github_" + "login': 'fixture'} -->",
    ],
)
def test_blocks_more_attribution_forms(revision, line):
    repo, _ = revision
    (repo / "notes.txt").write_text(line + "\n", encoding="utf-8")
    result = check(revision, commit(repo))
    assert result.returncode == 1
    assert "personal attribution" in result.stdout
