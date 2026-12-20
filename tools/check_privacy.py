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
    # Links to private AI chats, sessions, tasks or project threads.
    "assistant session link": (
        r"(?i)https?://\S*?(?:/session_[a-z0-9]{8,}|[?&]thread=cmsg_"
        r"|/project/chan_|/tasks/task_|/(?:c|chat|share)/[a-z0-9-]{8,})"
    ),
}
# Generic AI tool and model names are allowed (for example in a footer such as
# "Generated with <tool>"), even when a configured hash would block them. Like
# the blocked terms, they are stored as hashes. Only these exact words are
# allowed: account names, people's names and longer words stay blocked.
ALLOWED_TOKEN_HASHES = frozenset(
    (
        "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
        "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
        "e12ce8285efc67c6d93d3a122e2589ed95089bcbb775ba5634d94e2b8385db07",
        "c9ad8f2cc1294afa0ef22fc2c019ff7243cdd272b2147ddca3f34c5036b05768",
        "5a5110ebe1544b31e6d4207a419bc1deb148735f89ae984ff0a2ab809b51f1df",
        "09cf980b5ff304ac11b7f6d2c5c263da2a867425798ef5cc5d2ebcf55c4fcd23",
        "57de4cf40144bdf7d00010f2f5557a7d642c2b9705309bfade167dd313e2ca93",
        "7d3194f79e645c42e4396dda38be04766810ec6a00d00aced3ffc2a0a1f1a9ef",
        "60965168ce762e949600281ba6d01fee136e5b6e8257b1f216f9025ed324474c",
        "3ea125d0bff386e6754b3782b300016fc79a9cf8f8669c0a5c3db64467ddb681",
        "5d72436256ada53828b51895a94bb8489e9f1ac4fe937a8024ef1594e7045ff6",
        "46a4eebd20d881ecfc0ecb54f6d8346524fadb143726d256b1a045303fc67717",
        "ebde709e306badca2f843f1ef91c7fb216a99aa4417b32fe911e15acfff8bedd",
        "5d0c0ab127fdea24d94e7e3326b6ceb965ab82ad897f9de1bd6b1a9a23f87578",
        "5792d2981981be5a2677cd353db6f55cd9d2779570061ae8d86176635b3cc745",
    )
)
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
    blocked -= ALLOWED_TOKEN_HASHES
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
