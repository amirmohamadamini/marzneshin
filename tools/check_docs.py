"""Check each affected document against the PR diff and description."""

import json
import os
import re
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

SHARED = {
    "deployment": (
        ".dockerignore",
        "Dockerfile*",
        "docker-compose*.y*ml",
        "deploy/*",
        "script.sh",
        "migrate.sh",
        "install.sh",
        "tools/migrat*.py",
        "tools/service-install.sh",
        ".github/workflows/package.yml",
    ),
    "database": ("app/db/migrations/*", "app/db/models.py", "alembic.ini"),
    "configuration": (
        ".env.example",
        "app/config/*",
        "app/marzneshin.py",
        "main.py",
        "app/marznode/*",
    ),
}
RULES = {
    "docs/migration.md": {
        **SHARED,
        "subscriptions": (
            "app/models/proxy.py",
            "app/models/settings.py",
            "app/routes/subscription.py",
            "app/utils/share.py",
            "app/templates/*",
        ),
    },
    "docs/development.md": {
        **SHARED,
        "architecture": (
            "app/routes/*",
            "app/dependencies.py",
            "app/notification/*",
            "cli/*",
            "marzneshin-cli.py",
            "dashboard/src/app.tsx",
            "dashboard/src/routes/*",
        ),
        "tooling": (
            ".github/workflows/*",
            "tools/*",
            "tests/*",
            "pyproject.toml",
            "requirements*.txt",
            "makefile",
            "dashboard/package.json",
            "dashboard/pnpm-lock.yaml",
            "dashboard/*config.*",
        ),
    },
}


def explained(body, doc):
    prefix = f"{doc} unchanged:"
    for line in body.splitlines():
        label, sep, reason = line.strip().partition(":")
        if label + sep == prefix and len(re.findall(r"\w+", reason)) >= 3:
            return True
    return False


def main():
    # The first parent of GitHub's test merge is the PR base.
    diff = subprocess.check_output(
        [
            "git",
            "diff",
            "--no-renames",
            "--name-status",
            "-z",
            "HEAD^1",
            "HEAD",
        ]
    )
    entries = os.fsdecode(diff).rstrip("\0").split("\0")
    changes = dict(zip(entries[1::2], entries[::2]))
    event = json.loads(
        Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")
    )
    body = re.sub(
        r"<!--.*?-->", "", event["pull_request"]["body"] or "", flags=re.S
    )
    failed = False
    summary = ["## Documentation review"]
    for doc, rules in RULES.items():
        reasons = ", ".join(
            category
            for category, patterns in rules.items()
            if any(
                fnmatchcase(path, pattern)
                for path in changes
                for pattern in patterns
            )
        )
        file = Path(doc)
        content = ""
        if file.is_file() and not file.is_symlink():
            content = file.read_text(encoding="utf-8").strip()
        error = None
        if not content:
            error = f"Restore {doc} as a nonempty file."
        elif doc in changes and (
            changes[doc] == "A"
            or content
            != subprocess.check_output(
                ["git", "show", f"HEAD^1:{doc}"], encoding="utf-8"
            ).strip()
        ):
            result = "Updated"
        elif not reasons:
            result = "No matching changes"
        elif explained(body, doc):
            result = "Explanation supplied. Review it in the PR description"
        else:
            error = (
                f"Update {doc} for {reasons} or add a line in the PR description "
                f"starting with '{doc} unchanged:' followed by at least three words."
            )
        if error:
            failed = True
            print(f"::error file={doc}::{error}")
        summary.append(f"- **{doc}** — {error or result}")
    Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(
        "\n".join(summary) + "\n", encoding="utf-8"
    )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
