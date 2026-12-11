import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


CHECK = Path(__file__).resolve().parents[1] / "tools" / "check_docs.py"
DEVELOPMENT = "docs/development.md"
MIGRATION = "docs/migration.md"


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "--all")
    git(repo, "commit", "-m", "Record revision")


def write(repo, name, content):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "core.hooksPath", ".git/no-hooks")
    write(tmp_path, MIGRATION, "# Migration guide\n")
    commit(tmp_path)
    return tmp_path


def run_check(repo, body=None):
    event = repo / ".git" / "event.json"
    summary = repo / ".git" / "summary.md"
    event.write_text(
        json.dumps({"pull_request": {"body": body}}), encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, "-I", str(CHECK)],
        cwd=repo,
        env=dict(
            os.environ,
            GITHUB_EVENT_PATH=str(event),
            GITHUB_STEP_SUMMARY=str(summary),
        ),
        capture_output=True,
        encoding="utf-8",
    )
    assert summary.is_file(), result.stderr
    return result.returncode, summary.read_text(encoding="utf-8")


def test_accepts_new_development_guide_absent_from_base(repo):
    write(repo, DEVELOPMENT, "# Development guide\n")
    write(repo, "tools/check_docs.py", "# Update the documentation check\n")
    commit(repo)

    status, summary = run_check(repo)

    assert status == 0
    assert f"**{DEVELOPMENT}** — Updated" in summary
    assert f"**{MIGRATION}** — No matching changes" in summary


def test_requires_explanations_for_affected_unchanged_guides(repo):
    write(repo, DEVELOPMENT, "# Development guide\n")
    commit(repo)
    write(repo, ".dockerignore", "tests/\n")
    commit(repo)

    migration_reason = f"{MIGRATION} unchanged: Existing steps still apply"
    reason = f"{DEVELOPMENT} unchanged: Local setup remains identical"
    status, summary = run_check(
        repo,
        f"<!-- {migration_reason} -->\n{DEVELOPMENT} unchanged: No impact",
    )
    assert status == 1
    assert f"Update {MIGRATION} for deployment" in summary
    assert f"Update {DEVELOPMENT} for deployment" in summary

    status, summary = run_check(repo, f"{migration_reason}\n{reason}")
    assert status == 0
    for guide in (MIGRATION, DEVELOPMENT):
        assert f"**{guide}** — Explanation supplied" in summary


def test_accepts_content_changes_but_requires_reason_for_blank_lines(repo):
    write(repo, DEVELOPMENT, "# Development guide\n")
    commit(repo)
    write(repo, DEVELOPMENT, "# Development guide\n\n")
    write(repo, MIGRATION, "# Migration guide\n\nNew upgrade step.\n")
    write(repo, "docker-compose.yml", "services: {}\n")
    commit(repo)

    status, summary = run_check(repo)

    assert status == 1
    assert f"**{MIGRATION}** — Updated" in summary
    assert f"Update {DEVELOPMENT} for deployment" in summary


def test_rejects_missing_or_empty_guides_even_with_explanations(repo):
    write(repo, DEVELOPMENT, "# Development guide\n")
    commit(repo)
    (repo / MIGRATION).unlink()
    write(repo, DEVELOPMENT, " \n")
    commit(repo)

    status, summary = run_check(
        repo,
        f"{MIGRATION} unchanged: Existing steps still apply\n"
        f"{DEVELOPMENT} unchanged: Local setup remains identical",
    )

    assert status == 1
    for guide in (MIGRATION, DEVELOPMENT):
        assert f"Restore {guide} as a nonempty file." in summary
