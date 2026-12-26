"""The answer contract's cross-repo checks (023 FR-023.20, DT8; FTASKS 1.8).

**Classifier parity (DT8).** miDataworks' classifier (``src/schemas/contract_tools.py``) keeps
miServer 044's row names and must answer every shared pair exactly as miServer's does. The pairs
are ``tests/fixtures/answer_classifier_pairs.json``. miServer's ``contract_tools.py`` is read from
its checkout's ``origin/main`` with ``git show`` (on it since ``4a09a469``), and run in
miServer's interpreter (``venv/bin/python`` in its checkout, else this one: the file imports only
the standard library) through ``tests/support/classifier_pairs.py``. Nothing is imported from
miServer into this process.

The sibling is found through ``tests/support/siblings.py``: absent, or without the file on its ``main``,
the test skips loudly, and fails under the require switches.

**Consumers (FR-023.20, FTASKS 8.3).** ``CONSUMERS`` names each app that vendors
``docs/schemas/midataworks-answers-v1.json``, where, and its state:

- ``pending``: it has not vendored the file yet; an absent copy passes (push 023-1);
- ``vendored``: an absent copy fails (miWorkbench since 023-2, after its 046-3; a later tests-only
  push for miAssist, after its 006-2).

A present copy is compared with the committed contract by the writer's own classifier, the copy as
the old side: equal passes; an additive difference passes and says the consumer must re-vendor (it
is behind); a breaking difference under the same major fails (it holds what this repository no
longer serves, which needs ``midataworks-answers-v2.json``). A copy under another ``$id`` fails.
"""

from __future__ import annotations

import json
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest

from src.schemas import answers_contract, contract_tools
from tests.support import classifier_pairs
from tests.support.siblings import absent, sibling_repo

OURS = Path(__file__).resolve().parents[3] / "src" / "schemas" / "contract_tools.py"
THEIRS = "miserver/api/schemas/contract_tools.py"
REF = "origin/main"


def _run(interpreter: str, classifier: Path) -> dict[str, list[list[object]]]:
    done = subprocess.run(  # noqa: S603
        [
            interpreter,
            "-I",
            str(Path(classifier_pairs.__file__)),
            str(classifier),
            str(classifier_pairs.PAIRS_PATH),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    loaded: dict[str, list[list[object]]] = json.loads(done.stdout)
    return loaded


def test_the_classifier_answers_every_pair_as_miservers_does(tmp_path: Path) -> None:
    repo = sibling_repo("miServer")
    if not (repo / ".git").exists():
        absent(f"miServer is not checked out at {repo}; set MISERVER_REPO")
    ref = REF
    shown = subprocess.run(  # noqa: S603
        ["git", "show", f"{ref}:{THEIRS}"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if shown.returncode != 0:
        absent(f"miServer {ref} has no {THEIRS}; fetch the checkout at {repo}")
    theirs = tmp_path / "miserver_contract_tools.py"
    theirs.write_bytes(shown.stdout)
    venv = repo / "venv" / "bin" / "python"
    interpreter = str(venv) if venv.exists() else sys.executable
    mine = _run(sys.executable, OURS)
    other = _run(interpreter, theirs)
    differ = {pid: (mine[pid], other.get(pid)) for pid in mine if mine[pid] != other.get(pid)}
    assert not differ, f"the classifiers differ on these pairs (ours, miServer {ref}): {differ}"
    assert set(mine) == set(other) == {p["id"] for p in classifier_pairs.load()["pairs"]}


def test_the_parity_run_reports_what_this_process_classifies() -> None:
    """The subprocess path measures the same classifier as the in-process tests: a broken load
    would make the parity vacuous."""
    from src.schemas import contract_tools

    assert _run(sys.executable, OURS) == classifier_pairs.run(
        contract_tools.classify, classifier_pairs.load()
    )


# -- the consumers (FR-023.20) -----------------------------------------------------------------------

COMMITTED = answers_contract.CONTRACT_PATH
#: app -> (its vendored path, named by this major's file, and its state).
CONSUMERS: dict[str, tuple[str, str]] = {
    # 023-2 (FTASKS 11.1): miWorkbench 046-3 vendored revision 2 (its main, cd4397c7d).
    "miWorkbench": (
        "backend/src/mcp_server/vendored/" + answers_contract.CONTRACT_FILENAME,
        "vendored",
    ),
    # 023-3 (FTASKS 12.1): miAssist 006-2 vendored revision 2 (train M-2, review/m2-2026-11-28
    # `a29cce2`; this flip pushes only after that branch is on miAssist's main).
    "miAssist": ("docs/schemas/" + answers_contract.CONTRACT_FILENAME, "vendored"),
}


def compare(committed: dict[str, Any], copy: dict[str, Any] | None, state: str) -> tuple[bool, str]:
    """(passes, why) for one consumer's copy."""
    if copy is None:
        if state == "pending":
            return True, "not vendored yet (pending)"
        return False, "the copy is missing, and the consumer is vendored"
    if copy.get("$id") != committed["$id"]:
        return False, f"the copy's $id is {copy.get('$id')!r}, not {committed['$id']!r}"
    old, new = answers_contract.body_of(copy), answers_contract.body_of(committed)
    changes = contract_tools.classify(
        old, new, answers_contract.resolver(copy, committed), answers_contract.own_schemas()
    )
    if not changes:
        return True, "equal"
    # The operator-approved widenings (`answers_contract.APPROVED_WIDENINGS`, 027 r20) are
    # additive for a consumer whose copy predates them: the writer's own gate, not a second list.
    bad = answers_contract.without_approved_widenings(
        contract_tools.breaking(changes),
        old,
        new,
        int(copy.get("revision", 0)),
        int(committed.get("revision", 0)),
    )
    if bad:
        return False, (
            f"breaking under the same major (needs {answers_contract.NEXT_MAJOR}):\n"
            + "\n".join(f"  {c}" for c in bad)
        )
    return True, (
        f"additive: the consumer must re-vendor (its revision {copy.get('revision')}, "
        f"committed {committed.get('revision')})"
    )


@pytest.mark.parametrize("app", sorted(CONSUMERS))
def test_each_consumers_copy_is_the_committed_contract_or_additively_behind(app: str) -> None:
    path, state = CONSUMERS[app]
    repo = sibling_repo(app)
    if not repo.is_dir():
        absent(f"{app} is not checked out at {repo}; set its _REPO variable")
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))
    vendored = repo / path
    copy = json.loads(vendored.read_text(encoding="utf-8")) if vendored.is_file() else None
    ok, why = compare(committed, copy, state)
    assert ok, f"{app} ({vendored}): {why}"
    if why.startswith("additive"):
        warnings.warn(f"{app}: {why}", stacklevel=1)


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(COMMITTED.read_text(encoding="utf-8"))
    return loaded


def _planted(tmp_path: Path, doc: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    path.write_text(answers_contract.render(doc), encoding="utf-8")
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def test_an_equal_copy_passes(committed: dict[str, Any], tmp_path: Path) -> None:
    assert compare(committed, _planted(tmp_path, committed), "vendored") == (True, "equal")


def test_a_copy_behind_by_an_additive_revision_passes_and_says_re_vendor(
    committed: dict[str, Any], tmp_path: Path
) -> None:
    behind = json.loads(json.dumps(committed))
    behind["responses"].pop(sorted(behind["responses"])[0])  # the committed file ADDS this route
    behind["revision"] = max(committed["revision"] - 1, 0)
    ok, why = compare(committed, _planted(tmp_path, behind), "vendored")
    assert ok and "re-vendor" in why, why


def test_a_copy_before_the_026_schema_revision_passes_and_says_re_vendor(
    committed: dict[str, Any], tmp_path: Path
) -> None:
    """ENH016-DW-ANS1 (operator, 2026-12-09): a consumer still holding revision 9 (the dataset-version file before
    026) is additively behind, by the writer's proven own schemas; it is not "breaking under the same major".
    """
    from src.schemas import dataset_version as dv

    behind = json.loads(json.dumps(committed))
    behind["external"][dv.SCHEMA_ID][
        "sha256"
    ] = "2c3959d24edb4928c9e5e7946315a0495a7df898341d49a4c9cf13a3de2afb5c"
    behind["revision"] = committed["revision"] - 1
    planted = _planted(tmp_path, behind)
    if (
        answers_contract.resolver(planted)(dv.SCHEMA_ID, behind["external"][dv.SCHEMA_ID]["sha256"])
        is None
    ):
        pytest.skip(
            "the pre-026 dataset-version bytes are not in this checkout's history (a mirror copy)"
        )
    ok, why = compare(committed, planted, "vendored")
    assert ok and "re-vendor" in why, why


def test_a_copy_holding_a_route_this_repository_dropped_fails(
    committed: dict[str, Any], tmp_path: Path
) -> None:
    ahead = json.loads(json.dumps(committed))
    ahead["responses"]["GET /api/v1/a-route-miDataworks-dropped"] = {"200": {"type": "object"}}
    ok, why = compare(committed, _planted(tmp_path, ahead), "vendored")
    assert not ok and "breaking" in why, why


def test_a_copy_under_another_id_fails(committed: dict[str, Any], tmp_path: Path) -> None:
    other = {
        **json.loads(json.dumps(committed)),
        "$id": "https://hitsai.net/schemas/elsewhere.json",
    }
    ok, why = compare(committed, _planted(tmp_path, other), "vendored")
    assert not ok and "$id" in why, why


def test_an_absent_copy_passes_only_while_pending(committed: dict[str, Any]) -> None:
    assert compare(committed, None, "pending")[0] is True
    assert compare(committed, None, "vendored")[0] is False


def test_the_states_are_this_pushs(committed: dict[str, Any]) -> None:
    """023-1 shipped both consumers pending (FR-023.20); 023-2 flipped miWorkbench to vendored (its
    046-3 is on its main); 023-3 flips miAssist (its 006-2, train M-2)."""
    assert {app: state for app, (_, state) in CONSUMERS.items()} == {
        "miWorkbench": "vendored",
        "miAssist": "vendored",
    }
    for app, (path, _) in CONSUMERS.items():
        assert Path(path).name == answers_contract.CONTRACT_FILENAME, app


# -- the shared pairs are one file (train CL) -----------------------------------------------------

MIFORGE_PAIRS = "backend/tests/support/fixtures/answer_classifier_pairs.json"


def test_the_shared_pairs_are_byte_identical_to_miforges() -> None:
    """miForge carries a byte copy of these pairs (its ``classifier_pairs.py`` header). Train CL
    added pairs 44 to 60 there first, so this pin lives in the repository that moves second: it
    reads miForge's ``origin/main``. Absent: a loud skip, a failure under the require switches."""
    repo = sibling_repo("miForge")
    if not (repo / ".git").exists():
        absent(f"miForge is not checked out at {repo}; set MIFORGE_REPO")
    shown = subprocess.run(  # noqa: S603
        ["git", "show", f"{REF}:{MIFORGE_PAIRS}"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if shown.returncode != 0:
        absent(f"miForge {REF} has no {MIFORGE_PAIRS}; fetch the checkout at {repo}")
    assert shown.stdout == classifier_pairs.PAIRS_PATH.read_bytes(), (
        f"the shared classifier pairs differ from miForge {REF}'s {MIFORGE_PAIRS}: the suite's "
        "copies must be the same bytes (add a pair in both, in one train)"
    )
