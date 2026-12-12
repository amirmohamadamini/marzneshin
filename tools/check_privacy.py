"""Check proposed commits without checking out or printing their contents."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

EMAIL = re.compile(r"[\w.+-]{1,64}@([\w-]+(?:\.[\w-]+)+)\b", re.IGNORECASE)
SAFE_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "users.noreply.github.com",
    "noreply.github.com",
    "users.invalid",
}
RULES = {
    "local home path": r"(?i:[a-z]:[\\/]+users[\\/]+)|/home/[\w.-]+/|/Users/[\w.-]+/",
    "phone number": r"(?<![\w/])\+[1-9](?:[ -]?\d){9,14}(?!\d)",
    "private key": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "credential": (
        r"\b(?:gh[pousr]_[\w]{32,}|github_pat_[\w]{32,}|AKIA[A-Z0-9]{16}"
        r"|sk-[\w-]{32,}|[0-9]{8,12}:[\w-]{35}\b|xox[baprs]-[\w-]{12,})"
        r"|[a-z]+://[^/\s:@]+:[^/\s@]+@(?!localhost[:/]|127\.0\.0\.1[:/])"
    ),
    "personal attribution": r"(?im)^(?:generated (?:by|with)|assisted-by|generated-by):?\s+\S",
}
PRIVATE_PATH = re.compile(
    r"(?i)(?:^|/)(?:\.(?:ssh|aws)(?:/.*)?|\.env(?!\.example$)(?:\.[^/]*)?|"
    r"id_(?:rsa|ed25519)|[^/]+\.(?:sqlite3?|db|pem|p12|pfx|key|log))$"
)
LIMIT = 5 * 1024 * 1024


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def main(base, head):
    terms = [
        t.strip().casefold()
        for t in os.getenv("PRIVACY_TERMS", "").splitlines()
        if t.strip()
    ]
    blocked = set(os.getenv("PRIVACY_TOKEN_HASHES", "").split())
    if not all(re.fullmatch(r"[a-f0-9]{64}", digest) for digest in blocked):
        raise ValueError
    findings = set()

    def check(text, source, *, pnpm_lock=False):
        for label, pattern in RULES.items():
            if re.search(pattern, text):
                findings.add((source, label))
        for match in EMAIL.finditer(text):
            # pnpm references end in a numeric release or prerelease version.
            # Still check real domains, including ones beginning with digits.
            if pnpm_lock and re.fullmatch(
                r"[0-9]+[.][0-9]+[.][0-9]+(?:-[a-zA-Z]+[.][0-9]+)?",
                match.group(1),
            ):
                continue
            if (
                match.group(1).lower() not in SAFE_DOMAINS
                and match[0] != "git@github.com"
            ):
                findings.add((source, "direct email"))
        normalized = text.casefold()
        if any(term in normalized for term in terms) or (
            blocked
            and any(
                hashlib.sha256(token.encode()).hexdigest() in blocked
                for token in re.findall(r"[a-z0-9]{4,}(?:\.md)?", normalized)
                for token in {token, token.removesuffix(".md")}
            )
        ):
            findings.add((source, "restricted term"))

    if event := os.getenv("GITHUB_EVENT_PATH"):
        pr = json.loads(Path(event).read_text(encoding="utf-8"))[
            "pull_request"
        ]
        for field in (pr["title"], pr["body"] or "", pr["head"]["ref"]):
            check(field, "PR metadata")

    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError
    base, head = [
        git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        .decode()
        .strip()
        for ref in (base, head)
    ]
    commits = git("rev-list", f"{base}..{head}").decode().splitlines()
    seen = set()
    for commit in commits:
        source = commit[:10]
        check(
            git("cat-file", "commit", commit).decode("utf-8", "replace"),
            source,
        )
        # Inspect intermediate versions too, including files later deleted.
        raw = git(
            "diff-tree",
            "--root",
            "-r",
            "-m",
            "--no-commit-id",
            "--no-renames",
            "--no-abbrev",
            "--diff-filter=AMT",
            "-z",
            commit,
        )
        fields = raw.split(b"\0")[:-1]
        for meta, path in zip(fields[::2], fields[1::2], strict=True):
            name = path.decode("utf-8", "replace")
            check(name, source)
            if PRIVATE_PATH.search(name):
                findings.add((source, "private filename"))
            oid = meta.split()[3].decode()
            pnpm_lock = name == "dashboard/pnpm-lock.yaml"
            if (oid, pnpm_lock) in seen:
                continue
            seen.add((oid, pnpm_lock))
            if int(git("cat-file", "-s", oid)) > LIMIT:
                findings.add((source, "oversized file"))
                continue
            data = git("cat-file", "blob", oid)
            try:
                content = data.decode("utf-8")
                if "\0" in content:
                    raise ValueError
            except ValueError:
                findings.add((source, "binary or non-UTF-8 file"))
                continue
            check(content, source, pnpm_lock=pnpm_lock)

    for location, reason in sorted(findings):
        print(f"Privacy review failed at {location} ({reason})")
    print(f"Checked {len(commits)} commits and {len(seen)} file versions.")
    return int(bool(findings))


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:]))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ):
        sys.exit(
            "Privacy review incomplete. Check the commit range and PR data."
        )
