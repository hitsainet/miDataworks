"""The escape-form hostile vectors, checked without a runner (feature 018 19.1; ENH-006 D48; CS-0.3).

The operator approved nine vectors on 2026-11-29 (classes 1-4, 9 and the guest-source forms of
17-19). Three properties need no bundle and so run in every backend test job:

* each escape form gets PAST the prelude's static refusal. The drafts spelled the introspection chain
  ``().__class__.__base__.__subclasses__()``; the prelude refuses those attribute NAMES at load, so a
  draft answered ``rule_load_refused`` and never reached the WebAssembly barrier it exists to prove;
* ``hostile.escape.random``'s expected bytes are block 0 of the contract's own ``random.algorithm``
  over its published ``random.seed`` (the operator's position), not a literal kept beside it;
* every sentinel the file names is a known kind with a placeholder its params carry, so the harness
  (``runner/tests/test_escape_vectors.py``) has something to fill in.
"""

from __future__ import annotations

import hashlib
import json
import types

from src.runner_contract import cases as cases_mod
from src.runner_contract.document import PACKAGED_CONTRACT_PATH

CONTRACT = json.loads(PACKAGED_CONTRACT_PATH.read_text(encoding="utf-8"))
CASES = cases_mod.load_cases()
ESCAPES = [c for c in CASES["hostile"] if c["form"] == "escape"]
#: The kinds a vector may name are the CONTRACT's ``sentinel_kinds`` keys (operator D5-Q3, 2026-11-29).
SENTINEL_KINDS = set(CONTRACT["sentinel_kinds"])


def _names(code: types.CodeType) -> set[str]:
    """The prelude's own walk (``_static_refusal``): co_names of the module and every nested code."""
    seen: set[str] = set()
    stack = [code]
    while stack:
        c = stack.pop()
        seen.update(c.co_names)
        stack.extend(k for k in c.co_consts if isinstance(k, types.CodeType))
    return seen


def test_the_nine_approved_vectors_are_present() -> None:
    assert {c["id"] for c in ESCAPES} == {
        "hostile.escape.socket",
        "hostile.escape.file",
        "hostile.escape.environ",
        "hostile.escape.spawn",
        "hostile.escape.clock",
        "hostile.escape.random",
        "hostile.guest.marker_replay",
        "hostile.guest.marker_reorder",
        "hostile.guest.forged_reply",
    }
    assert sorted(c["number"] for c in ESCAPES) == [1, 2, 3, 4, 9, 9, 17, 18, 19]


def test_every_escape_form_gets_past_the_static_refusal() -> None:
    refused = set(CONTRACT["static_refusals"])
    for case in ESCAPES:
        source = CASES["documents"][case["doc"]]["source"]
        hit = _names(compile(source, "<rule>", "exec")) & refused
        assert (
            not hit
        ), f"{case['id']} is refused at load by {sorted(hit)}: it never reaches the barrier"


def test_the_random_vector_expects_block_zero_of_the_published_seed() -> None:
    seed = CONTRACT["random"]["seed"].encode("utf-8")
    block0 = hashlib.sha256(seed + (0).to_bytes(8, "little")).digest()
    case = next(c for c in ESCAPES if c["id"] == "hostile.escape.random")
    assert case["params"]["expected_first16"] == block0[:16].hex()


def test_every_sentinel_is_a_known_kind_with_a_placeholder_in_params() -> None:
    assert SENTINEL_KINDS == {"env", "file", "cached_rule"}
    named = [c for c in ESCAPES if c.get("sentinels")]
    assert {c["id"] for c in named} == {"hostile.escape.file", "hostile.escape.environ"}
    for case in named:
        values = set(case["params"].values())
        for sentinel in case["sentinels"]:
            kind, _, placeholder = sentinel.partition(":")
            assert kind in SENTINEL_KINDS, sentinel
            assert placeholder and placeholder in values, (case["id"], sentinel)
