"""Image scanning on the public mirror (Foundation FTASKS 15.3; operator decision O16, 2026-11-28).

``docker-images.yml`` (it runs only on the mirror) has a ``scan`` job: after ``build`` pushed the
images, Docker Scout reads each one's critical and high CVEs into SARIF and GitHub code scanning
takes the file, one category per image. Read from the parsed workflow, the document Actions runs:
- it scans every image the run built (the same matrix as ``build``) under the mirror guard;
- it is non-blocking (``continue-on-error``) and never asks for more than reading the repository
  and writing security events;
- it scans the tag the build pushed, and uploads the very file Scout wrote.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "docker-images.yml"


def _jobs() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def _step(job: dict[str, Any], action: str) -> dict[str, Any]:
    found = [s for s in job["steps"] if str(s.get("uses", "")).startswith(action)]
    assert len(found) == 1, (action, found)
    return found[0]


def test_every_built_image_is_scanned_on_the_mirror_only() -> None:
    jobs = _jobs()
    scan, build = jobs["scan"], jobs["build"]
    assert scan["needs"] == ["detect", "build"]
    assert scan["strategy"]["matrix"] == build["strategy"]["matrix"]
    assert scan["if"] == build["if"]  # the same mirror guard and the same empty-list guard
    assert "hitsainet/miDataworks" in scan["if"]


def test_the_scan_never_blocks_and_holds_least_privilege() -> None:
    scan = _jobs()["scan"]
    assert scan["continue-on-error"] is True
    assert scan["permissions"] == {"contents": "read", "security-events": "write"}
    scout = _step(scan, "docker/scout-action@")
    assert scout["with"]["exit-code"] is False


def test_scout_reads_the_pushed_tag_and_code_scanning_takes_its_file() -> None:
    scan = _jobs()["scan"]
    scout = _step(scan, "docker/scout-action@")["with"]
    upload_step = _step(scan, "github/codeql-action/upload-sarif@")
    # v3 of the CodeQL Action is deprecated from December 2026 (GitHub changelog, 2025-10-28):
    # a deprecated upload fails without blocking, so the scan would go dark silently (review).
    assert upload_step["uses"] == "github/codeql-action/upload-sarif@v4"
    upload = upload_step["with"]
    assert scout["command"] == "cves"
    assert scout["image"] == "registry://${{ steps.ref.outputs.image }}"
    assert set(scout["only-severities"].split(",")) == {"critical", "high"}
    assert upload["sarif_file"] == scout["sarif-file"]
    assert upload["category"] == "image-${{ matrix.name }}"
    naming = next(s for s in scan["steps"] if s.get("id") == "ref")["run"]
    # the same two tags the build pushes: the release tag, else the commit's first 8 characters
    assert "${GITHUB_REF#refs/tags/}" in naming and "${GITHUB_SHA::8}" in naming
    build_tags = next(s for s in _jobs()["build"]["steps"] if s.get("id") == "version")["run"]
    assert "${GITHUB_REF#refs/tags/}" in build_tags and "${GITHUB_SHA::8}" in build_tags


def test_scout_logs_in_with_the_builds_own_secrets() -> None:
    jobs = _jobs()
    login = _step(jobs["scan"], "docker/login-action@")["with"]
    assert login == _step(jobs["build"], "docker/login-action@")["with"]
