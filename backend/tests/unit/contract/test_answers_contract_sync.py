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
