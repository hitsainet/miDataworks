"""The published answer contract is the live app's, deterministic, and digested (023 FR-023.1, .2, .21).

- Two interpreters with different hash seeds render byte-identical text.
- The committed ``docs/schemas/midataworks-answers-v1.json`` equals the generator's rendering of the
  live app (the pin). Regenerate with ``cd backend && python -m scripts.generate_output_schemas
  --write``; ``--check`` is the same comparison.
- ``content_sha256`` recomputes from the file itself, so a hand edit without the writer is red.
- Its top-level keys are miServer's (DW1): one reader serves every app's contract. Cross-repo: skips
  loudly without miServer's file, and fails under the require switches.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from src.schemas import answers_contract
from src.schemas import contract_tools as tools
from tests.support.rev16_role_exemption import without_rev16_exemption
from tests.support.siblings import absent, sibling_repo

BACKEND = Path(__file__).resolve().parents[3]
RENDER = (
    "from scripts.generate_mcp_call_map import _test_environment\n"
    "_test_environment()\n"
    "import sys\n"
    "from src.schemas import answers_contract as a\n"
    "sys.stdout.write(a.render(a.answers_contract()))\n"
)
MISERVER_CONTRACT = "docs/schemas/miserver-answers-v1.json"


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def _render_with_seed(seed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", RENDER],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def test_two_hash_seeds_render_identical_bytes() -> None:
    first, second = _render_with_seed("1"), _render_with_seed("2")
    assert first, "the generator rendered nothing"
    assert first == second, "the contract depends on the hash seed (or a clock): FR-023.1"


def test_the_committed_contract_is_the_live_apps() -> None:
    text = answers_contract.CONTRACT_PATH.read_text(encoding="utf-8")
    failures = answers_contract.stale(text, answers_contract.answers_contract())
    assert not failures, "\n".join(failures)


def test_the_file_states_its_identity(committed: dict[str, Any]) -> None:
    assert answers_contract.CONTRACT_PATH.is_file()
    assert answers_contract.CONTRACT_PATH.parent.name == "schemas"
    assert committed["$id"] == "https://hitsai.net/schemas/midataworks-answers-v1.json"
    assert committed["kind"] == "midataworks.answer-contract/v1"
    assert "do not edit by hand" in committed["description"]


def test_the_digest_recomputes(committed: dict[str, Any]) -> None:
    assert answers_contract.problems(committed) == []
    assert committed["content_sha256"] == tools.content_digest(committed)


def test_a_hand_edit_without_the_writer_is_red(committed: dict[str, Any]) -> None:
    edited = copy.deepcopy(committed)
    first = sorted(edited["responses"])[0]
    status = sorted(k for k in edited["responses"][first] if k[:1].isdigit())[0]
    edited["responses"][first][status] = {"type": "string"}
    found = answers_contract.problems(edited)
    assert any("content_sha256" in line for line in found), found


def test_a_bad_revision_is_red(committed: dict[str, Any]) -> None:
    edited = dict(committed, revision=0)
    assert any("revision" in line for line in answers_contract.problems(edited))


def test_a_stale_file_names_the_file_and_the_command(committed: dict[str, Any]) -> None:
    body = answers_contract.body_of(committed)
    grown = copy.deepcopy(body)
    grown["responses"]["GET /api/v1/__a_route_nobody_generated"] = {"200": {"type": "object"}}
    found = answers_contract.stale(answers_contract.render(committed), grown)
    assert any(
        answers_contract.CONTRACT_FILENAME in line and answers_contract.REGENERATE in line
        for line in found
    ), found


def test_the_top_level_keys_are_miservers(committed: dict[str, Any]) -> None:
    """Read from miServer's ``origin/main`` (``git show``), not its working tree."""
    repo = sibling_repo("miServer")
    if not (repo / ".git").exists():
        absent(f"miServer is not checked out at {repo}; set MISERVER_REPO")
    shown = subprocess.run(  # noqa: S603
        ["git", "show", f"origin/main:{MISERVER_CONTRACT}"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if shown.returncode != 0:
        absent(f"miServer origin/main has no {MISERVER_CONTRACT}; fetch the checkout at {repo}")
    assert set(committed) == set(json.loads(shown.stdout))


def test_the_mirror_keeps_the_contract() -> None:
    """FR-023.23: the public mirror ships the file (its strip step keeps ``docs/schemas``), so its
    ``$id`` resolves and the pin above runs there on the same bytes."""
    from tests.support.source_tree import stripped_by_mirror

    rel = "docs/schemas/" + answers_contract.CONTRACT_FILENAME
    assert not stripped_by_mirror(rel), f"the mirror's strip step removes {rel}"


def _committed_predecessor(committed: dict[str, Any]) -> dict[str, Any] | None:
    """The newest copy in this checkout's history (HEAD's ancestry) that differs from the working file, or None.

    Commits whose copy is identical to the working file are skipped (HEAD itself, when unchanged); the first
    differing copy is returned whatever its revision, so the caller's "exactly one more" assertion holds the
    working file to it. Skipping copies by revision instead let a lowered revision (19 -> 18) pass against the
    copy before it (review 2026-12-17)."""
    rel = "docs/schemas/" + answers_contract.CONTRACT_FILENAME
    root = answers_contract.CONTRACT_PATH.parents[2]
    try:
        revs = subprocess.run(  # noqa: S603
            ["git", "log", "--format=%H", "HEAD", "--", rel],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    for rev in revs:
        shown = subprocess.run(  # noqa: S603
            ["git", "show", f"{rev}:{rel}"],  # noqa: S607
            cwd=root,
            capture_output=True,
            timeout=60,
            check=False,
        )
        if shown.returncode != 0:
            continue
        doc: dict[str, Any] = json.loads(shown.stdout)
        if doc != committed:
            return doc
    return None


def _is_shallow(root: Path) -> bool:
    """Whether this checkout's history is cut short (CI's ``fetch-depth``)."""
    try:
        out = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "--is-shallow-repository"],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return out.stdout.strip() == "true"


def _unreadable_externals(
    before: dict[str, Any], committed: dict[str, Any], resolve: tools.Resolver
) -> list[str]:
    """The ``external`` documents whose bytes changed between the two revisions and that ``resolve``
    cannot read (on either side)."""
    a, b = before.get("external") or {}, committed.get("external") or {}
    out = []
    for sid in sorted(set(a) & set(b)):
        if a[sid]["sha256"] == b[sid]["sha256"]:
            continue
        if any(resolve(sid, side[sid]["sha256"]) is None for side in (a, b)):
            out.append(sid)
    return out


def test_the_committed_contract_is_additive_over_its_predecessor(committed: dict[str, Any]) -> None:
    """Each committed revision is what the writer would have written over the one before it: the writer's own
    classification (its resolver and its proven own schemas, ENH016-DW-ANS1) finds nothing breaking, and the
    revision is exactly one more. Revision 10 rests on the ENH016-DW-ANS1 row (026's dataset-version revision);
    taking the row out of ``ADDITIVE_ROWS`` turns this red. A checkout without history (the mirror) skips.
    """
    before = _committed_predecessor(committed)
    if before is None:
        pytest.skip(
            "no earlier revision of the contract in this checkout's history (a mirror copy)"
        )
    assert committed["revision"] == before["revision"] + 1
    resolve = answers_contract.resolver(before, committed)
    unread = _unreadable_externals(before, committed, resolve)
    if unread and _is_shallow(answers_contract.CONTRACT_PATH.parents[2]):
        # 026 review F-1: CI checks out with fetch-depth 2, so a referenced document's earlier bytes
        # (026's pre-revision dataset-version file) can be outside the history, and the classifier would
        # fail closed on bytes it cannot read. Only a SHALLOW checkout skips: in a full history an
        # unreadable document is a real failure.
        pytest.skip(f"a shallow checkout lacks the bytes of {unread} (CI's fetch-depth)")
    changes = tools.classify(
        answers_contract.body_of(before),
        answers_contract.body_of(committed),
        resolve,
        answers_contract.own_schemas(),
    )
    assert changes, "a new revision with no change"
    # rev 16 introduced the role code-set marker and its first widening together under the one-sided rule
    # (operator decision 2026-12-13); every later revision is held to the both-sides rule.
    breaking = without_rev16_exemption(
        tools.breaking(changes), before["revision"], committed["revision"]
    )
    # rev 20: the operator-approved paired_rater widening (2026-12-18), exactly that value
    breaking = answers_contract.without_approved_widenings(
        breaking,
        answers_contract.body_of(before),
        answers_contract.body_of(committed),
        before["revision"],
        committed["revision"],
    )
    assert breaking == [], "\n".join(map(str, breaking))
