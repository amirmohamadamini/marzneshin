"""Report Grype totals and enforce the package policy without logging metadata."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# CPython 3.14 commit 03cc8bb includes both HTTP parsing fixes.
HTTP_CLIENT = (
    "http/client.py",
    "3b84db73b3554288c19dde9d73df2fb92803e68af6b4357e99c70ed4097aa44a",
)
BACKPORTS = {
    ("CVE-2025-15367", "medium"): (
        "poplib.py",
        "a6ffff188814b56d95b043c31d9e0dfee51ac6d6e92afe74ab070cb6136b076f",
    ),
    ("CVE-2026-103995", "low"): HTTP_CLIENT,
    ("CVE-2026-147483", "medium"): HTTP_CLIENT,
}
# FTS5 flaws that need attacker-run SQL or a crafted database file. The panel
# uses no FTS5 and accepts neither. No SQLite release has the fixes yet. This
# covers one exact package version: remove it when the Dockerfile moves on.
SQLITE_VERSION = "3.55.0-r0"
SQLITE_ACCEPTED = {
    ("CVE-2026-154739", "high"),
    ("CVE-2026-154740", "high"),
    ("CVE-2026-154741", "medium"),
    ("CVE-2026-154742", "medium"),
    ("CVE-2026-152923", "medium"),
}


def matches_digest(path, digest):
    return (
        not path.is_symlink()
        and hashlib.sha256(path.read_bytes()).hexdigest() == digest
    )


def verified_files(files):
    """Read from a stopped container without executing the candidate."""
    container = subprocess.check_output(
        ["docker", "create", "panel-check:local"], text=True
    ).strip()
    try:
        with tempfile.TemporaryDirectory() as directory:
            for name, digest in files:
                target = Path(directory) / Path(name).name
                source = f"{container}:/usr/lib/python3.14/{name}"
                subprocess.run(
                    ["docker", "cp", source, str(target)], check=True
                )
                if not matches_digest(target, digest):
                    return False
        return True
    finally:
        subprocess.run(["docker", "rm", container], check=True)


def accepted_sqlite(advisory_id, severity, package):
    return (
        (advisory_id, severity) in SQLITE_ACCEPTED
        and package["type"] == "apk"
        and package["name"] == "sqlite-libs"
        and package["version"] == SQLITE_VERSION
    )


def evaluate(report, image=False):
    matches = report["matches"]
    if not isinstance(matches, list):
        raise ValueError("Invalid scan report")
    counts = Counter()
    files = set()
    blocked = 0
    for match in matches:
        advisory = match["vulnerability"]
        severity = advisory["severity"].lower()
        counts[severity] += 1
        if severity == "negligible":
            continue
        backport = BACKPORTS.get((advisory["id"], severity))
        package = match["artifact"]
        if (
            image
            and backport
            and report["distro"]["name"] == "alpine"
            and package["type"] == "apk"
            and package["name"] == "python3"
            and package["version"] == "3.14.11-r0"
        ):
            files.add(backport)
        elif (
            image
            and report["distro"]["name"] == "alpine"
            and accepted_sqlite(advisory["id"], severity, package)
        ):
            continue
        else:
            blocked += 1
    return counts, blocked, files


def main():
    report = json.loads(Path(sys.argv[1]).read_bytes())
    counts, blocked, files = evaluate(report, sys.argv[2:] == ["--image"])
    verified = not files or verified_files(files)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print("### Package advisory matches", file=out)
        print(f"Total {sum(counts.values())}", file=out)
        for level in ("critical", "high", "medium", "low", "negligible"):
            print(f"- {level.title()} {counts[level]}", file=out)
        if files:
            print(
                f"CPython backport file verification passed: {verified}",
                file=out,
            )
    if blocked or not verified:
        raise SystemExit("Package policy failed. Review the attached report.")


if __name__ == "__main__":
    main()
