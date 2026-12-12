import json
import sys

import pytest

from tools import advisory_summary as policy


def report(level, version="3.15.3_git20261211-r0"):
    return {
        "distro": {"name": "wolfi"},
        "matches": [
            {
                "vulnerability": {"id": "CVE-2026-115559", "severity": level},
                "artifact": {
                    "type": "apk",
                    "name": "python-3.15",
                    "version": version,
                },
            }
        ],
    }


@pytest.mark.parametrize(
    "level", ["Critical", "High", "Medium", "Low", "Unknown"]
)
def test_source_blocks_advisories(level):
    assert policy.evaluate(report(level))[1] == 1


def test_image_requires_exact_backport():
    assert policy.evaluate(report("Medium", "other"), True)[1] == 1
    assert policy.evaluate(report("High"), True)[1] == 1
    assert policy.evaluate(report("Negligible"), True)[1] == 0
    with pytest.raises(ValueError):
        policy.evaluate({"matches": {}})


@pytest.mark.parametrize("verified", [True, False])
def test_backport_requires_file_verification(tmp_path, monkeypatch, verified):
    source = tmp_path / "report.json"
    source.write_text(json.dumps(report("Medium")))
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(sys, "argv", ["check", str(source), "--image"])
    monkeypatch.setattr(policy, "verified_files", lambda files: verified)
    if verified:
        policy.main()
    else:
        with pytest.raises(SystemExit):
            policy.main()
    assert "Medium 1" in summary.read_text()
