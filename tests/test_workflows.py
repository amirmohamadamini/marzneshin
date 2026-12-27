"""Rules for the GitHub workflows that their own runs cannot show."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


def jobs(text):
    """Split the jobs of a workflow by their two-space indented names."""
    parts = re.split(r"(?m)^  ([\w-]+):\n", text.split("\njobs:\n")[1])
    return dict(zip(parts[1::2], parts[2::2]))


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_actions_are_pinned_to_a_commit(path):
    uses = re.findall(r"uses: (?:&\w+ )?([\w./-]+@.*)", path.read_text())
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d[\d.]*", action)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_dependency_scripts_run_without_write_access(path):
    text = path.read_text()
    header = text.split("\njobs:\n")[0]
    for name, job in jobs(text).items():
        if re.search(r"p?npm (install|run)|pip install", job):
            assert ": write" not in job + header, name
            # The checkout must not leave its token to those scripts either.
            assert job.count("persist-credentials: false") == job.count(
                "actions/checkout@"
            )


def test_stable_images_are_built_without_a_shared_cache():
    text = (ROOT / ".github/workflows/package.yml").read_text()
    stable = text.split("- name: Build and push\n")[1].split("- name:")[0]
    assert "event_name == 'push'" in stable
    assert "no-cache: true" in stable and "cache-from" not in stable


def test_private_word_list_comes_from_a_secret():
    text = (ROOT / ".github/workflows/privacy.yml").read_text()
    assert "secrets.PRIVACY_TOKEN_HASHES" in text
