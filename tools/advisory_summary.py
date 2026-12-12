"""Publish aggregate Grype report counts without echoing package metadata."""

import json
import os
import sys
from collections import Counter
from pathlib import Path


def main():
    report = json.loads(Path(sys.argv[1]).read_bytes())
    matches = report["matches"]
    if not isinstance(matches, list):
        raise ValueError("Invalid scan report")
    counts = Counter(
        match["vulnerability"]["severity"].lower() for match in matches
    )
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print("### Package advisory matches", file=out)
        print(
            f"Total {len(matches)} | Critical {counts['critical']} | High {counts['high']}",
            file=out,
        )
        print(
            "Review the attached report. Advisory counts are informational.",
            file=out,
        )
    if counts["critical"] or counts["high"]:
        print(
            "::warning::Review high or critical package advisories in the run artifact."
        )


if __name__ == "__main__":
    main()
