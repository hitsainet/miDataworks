"""The suite contract ``mistudio.mcp-client-approval/v1`` and its conformance cases, vendored
byte-identical (ENH-015 BR-14; suite P0, contract commit ``c79955e``; revision 2 re-vendored from ``471ab2e2``).

The suite repository owns ``docs/schemas/mistudio-mcp-client-approval-v1.json`` and
``…-cases-v1.json``. This repository holds the same bytes at the same paths and runs the cases
against its own implementation (``tests/unit/mcp_auth/test_conformance.py``). Pinned three ways:

- **offline** (always, the mirror too): each file is in its committed form and its
  ``content_sha256`` recomputes; the cases name the contract's digest;
- **byte-identity** against the suite's file (``MISUITE_REPO``, else this checkout's parent);
- **the source commit** ``SOURCE_COMMIT`` is an ancestor of the suite's ``origin/main``
  (``git merge-base --is-ancestor``; memory ``pin-the-producers-main-commit``): a copy vendored
  from a branch the suite never merged fails.

An absent suite checkout skips loudly; under ``MIDATAWORKS_REQUIRE_CROSS_REPO_CHECKS=1`` or
``MISTUDIO_REQUIRE_CROSS_REPO_CHECKS=1`` it fails.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tests.support.siblings import REPO, absent, suite_repo

SOURCE_COMMIT = "471ab2e2c64db586781a063527b7b16e32f096b0"  # revision 2
NAMES = ("mistudio-mcp-client-approval-v1.json", "mistudio-mcp-client-approval-cases-v1.json")
OURS = {name: REPO / "docs" / "schemas" / name for name in NAMES}
#: The digests P0 published (the suite's P0_LANDED note), so a re-vendor is a visible change here.
CONTENT_SHA256 = {
    NAMES[0]: "a0c044f99f36bb035d1dd977e63eb2a4802fb071f04d7e1ff5e3a2fe2339b97f",
    NAMES[1]: "7af23c078ec3bffcd43d7ff23f80a3ae945606d9b787ecaadcc450c0f7b296a5",
}


def _committed_form(document: dict) -> str:
    return json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def _content_digest(document: dict) -> str:
    body = {k: v for k, v in document.items() if k not in ("revision", "content_sha256")}
    return hashlib.sha256(_committed_form(body).encode("utf-8")).hexdigest()


@pytest.mark.parametrize("name", NAMES)
def test_the_vendored_file_is_in_committed_form_with_its_digest(name: str) -> None:
    text = OURS[name].read_text(encoding="utf-8")
    document = json.loads(text)
    assert text == _committed_form(document), f"{name} is not in its committed form"
    assert document["content_sha256"] == _content_digest(document) == CONTENT_SHA256[name]


def test_the_cases_name_this_contract() -> None:
    contract = json.loads(OURS[NAMES[0]].read_text(encoding="utf-8"))
    cases = json.loads(OURS[NAMES[1]].read_text(encoding="utf-8"))
    assert cases["contract"]["content_sha256"] == contract["content_sha256"]
    assert cases["contract"]["kind"] == contract["kind"] == "mistudio.mcp-client-approval/v1"
    assert contract["apps"]["midataworks"]["token_prefix"] == "mdw"
    assert contract["apps"]["midataworks"]["agent_header"] == "X-Dataworks-Agent"


def _suite() -> Path:
    suite = suite_repo()
    if not (suite / "docs" / "schemas" / NAMES[0]).is_file():
        absent(f"MISUITE_REPO: no suite checkout with docs/schemas/{NAMES[0]} at {suite}")
    return suite


@pytest.mark.parametrize("name", NAMES)
def test_the_vendored_file_equals_the_suites(name: str) -> None:
    theirs = _suite() / "docs" / "schemas" / name
    assert (
        OURS[name].read_bytes() == theirs.read_bytes()
    ), f"{OURS[name]} differs from the suite's {theirs}: re-vendor it with cp"


@pytest.mark.parametrize("name", NAMES)
def test_the_source_commit_is_on_the_suites_main_and_holds_these_bytes(name: str) -> None:
    suite = _suite()

    def git(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(suite), *args], capture_output=True, timeout=60
        )  # noqa: S603, S607

    if git("rev-parse", "--verify", "origin/main").returncode != 0:
        absent(f"the suite checkout at {suite} has no origin/main to check {SOURCE_COMMIT} against")
    ancestor = git("merge-base", "--is-ancestor", SOURCE_COMMIT, "origin/main")
    assert (
        ancestor.returncode == 0
    ), f"{SOURCE_COMMIT} is not an ancestor of the suite's origin/main: vendored from a branch?"
    shown = git("show", f"{SOURCE_COMMIT}:docs/schemas/{name}")
    assert shown.returncode == 0, shown.stderr.decode()[-500:]
    assert shown.stdout == OURS[name].read_bytes(), f"{name} is not the bytes of {SOURCE_COMMIT}"
