"""Report Grype totals and enforce the package policy without logging metadata."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path


# CPython 3.15 backports (upstream PRs 161761 and 161894 respectively).
BACKPORTS = {
    ("CVE-2026-115559", "medium"): (
        "imaplib.py",
        "18b47ca17656420e36eeaddcfb172751a6b88478d5761a7b4d733c590a274de9",
    ),
    ("CVE-2026-16052", "low"): (
        "http/cookies.py",
        "bcb82cbcf4002a53d00796de80ff4deadf323990e386e57b8f789db886b05588",
    ),
}


def verified_files(files):
    """Read from a stopped container without executing the candidate."""
    container = subprocess.check_output(
        ["docker", "create", "panel-check:local"], text=True
    ).strip()
    try:
        with tempfile.TemporaryDirectory() as directory:
            for name, digest in files:
                target = Path(directory) / Path(name).name
                subprocess.run(
                    [
                        "docker",
                        "cp",
                        f"{container}:/usr/lib/python3.15/{name}",
                        str(target),
                    ],
                    check=True,
                )
                if (
                    target.is_symlink()
                    or hashlib.sha256(target.read_bytes()).hexdigest()
                    != digest
                ):
                    return False
        return True
    finally:
        subprocess.run(["docker", "rm", container], check=True)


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
            and report["distro"]["name"] == "wolfi"
            and package["type"] == "apk"
            and package["name"] == "python-3.15"
            and package["version"] == "3.15.3_git20261211-r0"
        ):
            files.add(backport)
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
