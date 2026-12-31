"""The writer classifies every difference and refuses a breaking one (023 FR-023.19, FTASKS 1.6, 1.7).

One synthetic before-and-after pair per row of the table (miServer FR-044.16's rows, kept identical,
DT8), from ``tests/fixtures/answer_classifier_pairs.json``, plus unlisted changes, which must come
out breaking: the classifier fails closed. Then the writer on a planted file: a removal is refused
and leaves the committed bytes as they were; an additive change raises ``revision`` by exactly one.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.schemas import answers_contract
from src.schemas import contract_tools as tools
from tests.support import classifier_pairs

PAIRS = classifier_pairs.load()
REPORTED = classifier_pairs.run(tools.classify, PAIRS)


@pytest.mark.parametrize("pair", PAIRS["pairs"], ids=[p["id"] for p in PAIRS["pairs"]])
def test_each_pair_reports_its_row(pair: dict[str, Any]) -> None:
    row, is_breaking = pair["expect"]
    rows = REPORTED[pair["id"]]
    assert [row, is_breaking] in rows, rows
    assert any(brk for _, brk in rows) is pair["breaking"], rows


#: The approval-gating rows (ENH014-CLASSIFIER-GATING, ENH014-D10-ROW3) have their pairs in
#: ``test_answers_contract_classifier_gated.py`` (miServer's cases), not in the shared pairs file,
#: which must stay byte-identical to miForge's (as miForge's own test does).
GATING_ROWS = {tools.NEWLY_GATED, tools.CONDITIONAL_FORM_ADDED, tools.NEWLY_COVERED_WITH_GATE}
#: ENH016-DW-ANS1 (operator, 2026-12-09): its cases are in ``test_answers_classifier_own_schema.py`` (they need the
#: ``own`` argument, which the shared pairs runner does not pass), for the same reason.
OWN_ROWS = {tools.OWN_SCHEMA_REVISED}
#: ENH016-APPROVAL-RESULT-UNION (suite D62, 2026-12-10): its cases are in
#: ``test_answers_contract_classifier_gated.py``, ported from miServer with its fixture.
UNION_ROWS = {tools.APPROVAL_RESULT_MEMBER_ADDED}
#: ROLE-SET-WIDENING (operator, 2026-12-13): its cases are in ``test_answers_contract_classifier_gated.py``.
ROLE_ROWS = {tools.ROLE_SET_WIDENED}
#: RESPONSE-UNION-MEMBER-ADDED (operator, Sean McIntyre, 2026-12-18): its cases are in
#: ``test_answers_contract_classifier_gated.py``, ported from miServer 74ba0182.
RESPONSE_UNION_ROWS = {tools.RESPONSE_UNION_MEMBER_ADDED}
#: APPROVAL-MARKER-MOVED-TO-NEW-ACTION (operator, Sean McIntyre, 2026-12-25, option A): its cases are in
#: ``test_answers_contract_classifier_gated.py``, ported from miServer 1a00116b.
MARKER_MOVED_ROWS = {tools.MARKER_MOVED_TO_NEW_ACTION}


def test_every_row_of_the_table_has_a_pair() -> None:
    rows = {pair["expect"][0] for pair in PAIRS["pairs"]}
    table = (
        set(tools.ADDITIVE_ROWS)
        - GATING_ROWS
        - OWN_ROWS
        - UNION_ROWS
        - ROLE_ROWS
        - RESPONSE_UNION_ROWS
        - MARKER_MOVED_ROWS
    ) | {
        "removed",
        "retyped",
        "made required",
        "enum widened",
        "sometimes absent",
        "moved between responses and excluded",
        tools.INTRODUCED,
        tools.UNLISTED,
    }
    assert rows == table


def test_only_the_named_rows_are_additive() -> None:
    assert tools.ADDITIVE_ROWS == {
        "new route",
        "new status code",
        "new optional field",
        "new always-sent field",
        "descriptive",
        "vendored schema revised (additive)",
        "code set introduced",
        # ENH014-CLASSIFIER-GATING and ENH014-D10-ROW3 (operator, 2026-11-30): every copy carries them.
        "newly gated",
        "conditional form added",
        "newly covered with its gate",
        # ENH016-APPROVAL-RESULT-UNION (suite D62, 2026-12-10): `test_answers_contract_classifier_gated.py`.
        "approval result member added",
        # ENH016-DW-ANS1 (operator, 2026-12-09): every copy carries it.
        "own schema revised within its version",
        # ROLE-SET-WIDENING (operator, 2026-12-13): `test_answers_contract_classifier_gated.py`; every copy carries it.
        "role code set widened",
        # RESPONSE-UNION-MEMBER-ADDED (operator, 2026-12-18): `test_answers_contract_classifier_gated.py`.
        "response union member added",
        # APPROVAL-MARKER-MOVED-TO-NEW-ACTION (operator, Sean McIntyre, 2026-12-25, option A):
        # `test_answers_contract_classifier_gated.py`.
        "approval marker moved to a new action",
    }
    assert tools.Change("p", tools.UNLISTED).breaking
    assert tools.Change("p", "a row nobody named").breaking


def test_a_rename_is_a_removal_plus_an_addition() -> None:
    rename = next(p for p in PAIRS["pairs"] if p.get("note", "").startswith("a rename"))
    rows = REPORTED[rename["id"]]
    assert ["removed", True] in rows and ["new optional field", False] in rows


def test_equal_documents_have_no_change() -> None:
    assert tools.classify(copy.deepcopy(PAIRS["base"]), copy.deepcopy(PAIRS["base"])) == []


def test_a_change_two_references_down_is_seen_through_equal_text() -> None:
    """The route's own schema text is equal (``$ref`` Item); the change is inside ``Sub``."""
    new = copy.deepcopy(PAIRS["base"])
    del new["$defs"]["Sub"]["properties"]["z"]
    assert ("removed", True) in {(c.row, c.breaking) for c in tools.classify(PAIRS["base"], new)}


def test_a_changed_external_document_without_a_resolver_fails_closed() -> None:
    new = copy.deepcopy(PAIRS["base"])
    new["external"]["https://example.test/doc.json"]["sha256"] = "sha-add"
    assert {(c.row, c.breaking) for c in tools.classify(PAIRS["base"], new)} == {
        (tools.UNLISTED, True)
    }


# -- the writer ---------------------------------------------------------------------------------------


def _body() -> dict[str, Any]:
    body = copy.deepcopy(PAIRS["base"])
    body["external"] = {}
    del body["$defs"]["Item"]["properties"]["doc"]
    body["$defs"]["Item"]["required"].remove("doc")
    return body


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_writer_writes_revision_1_then_refuses_a_removal(tmp_path: Path) -> None:
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    first = answers_contract.write(_body(), path, code_sets={})
    assert first["revision"] == 1
    assert first["content_sha256"] == tools.content_digest(first)
    assert answers_contract.problems(json.loads(path.read_text(encoding="utf-8"))) == []
    before = _sha(path)
    smaller = _body()
    del smaller["$defs"]["Item"]["properties"]["opt"]
    with pytest.raises(answers_contract.BreakingAnswerChange, match="midataworks-answers-v2.json"):
        answers_contract.write(smaller, path, code_sets={})
    assert _sha(path) == before


def test_the_refusal_names_each_change_and_its_row(tmp_path: Path) -> None:
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    answers_contract.write(_body(), path, code_sets={})
    smaller = _body()
    del smaller["$defs"]["Item"]["properties"]["opt"]
    with pytest.raises(answers_contract.BreakingAnswerChange) as refused:
        answers_contract.write(smaller, path, code_sets={})
    assert "$defs.Item.properties.opt: removed" in str(refused.value)


def test_an_additive_change_raises_the_revision_by_exactly_one(tmp_path: Path) -> None:
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    answers_contract.write(_body(), path, code_sets={})
    bigger = _body()
    bigger["$defs"]["Item"]["properties"]["a2"] = {"type": "integer"}
    bigger["$defs"]["Item"]["required"].append("a2")
    doc = answers_contract.write(bigger, path, code_sets={})
    assert doc["revision"] == 2
    assert json.loads(path.read_text(encoding="utf-8"))["revision"] == 2


def test_an_equal_body_writes_nothing(tmp_path: Path) -> None:
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    answers_contract.write(_body(), path, code_sets={})
    before = _sha(path)
    assert answers_contract.write(_body(), path, code_sets={})["revision"] == 1
    assert _sha(path) == before


def test_the_writer_reads_a_revised_document_from_git_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 1 (F5): the writer's re-vendor row through its own git resolver. A referenced document
    revised additively between two commits raises the revision by one; without the resolver the
    same change fails closed (the case above)."""
    import subprocess

    repo = tmp_path / "repo"
    schemas = repo / "docs" / "schemas"
    schemas.mkdir(parents=True)
    doc = schemas / "doc.json"
    sid = "https://example.test/doc.json"

    def commit(content: dict[str, Any]) -> str:
        doc.write_text(json.dumps(content, sort_keys=True), encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        return hashlib.sha256(doc.read_bytes()).hexdigest()

    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
    first = commit(PAIRS["documents"]["sha-old"])
    second = commit(PAIRS["documents"]["sha-add"])
    monkeypatch.setattr(answers_contract, "SCHEMAS_DIR", schemas)

    def body(sha: str) -> dict[str, Any]:
        out = _body()
        out["external"] = {sid: {"file": "docs/schemas/doc.json", "sha256": sha}}
        out["$defs"]["Item"]["properties"]["doc"] = {"$ref": sid}
        return out

    path = tmp_path / answers_contract.CONTRACT_FILENAME
    assert answers_contract.write(body(first), path, code_sets={})["revision"] == 1
    assert answers_contract.write(body(second), path, code_sets={})["revision"] == 2
    # Round 3 (R3-3): the resolver must find each revision by ITS sha. A third commit that removes
    # the property is a breaking change in the document, and the writer refuses it.
    third = commit(PAIRS["documents"]["sha-rm"])
    with pytest.raises(answers_contract.BreakingAnswerChange):
        answers_contract.write(body(third), path, code_sets={})
    assert json.loads(path.read_text(encoding="utf-8"))["revision"] == 2


# -- train CL: the declaration check and the open-object condition --------------------------------


def _declared(**node: Any) -> dict[str, Any]:
    doc = copy.deepcopy(PAIRS["base"])
    doc["$defs"]["Item"]["properties"]["opt"].update(node)
    return doc


@pytest.mark.parametrize(
    ("node", "registry", "problem"),
    [
        ({"enum": ["p", "q"], "x-code-set": "S"}, {"S": {"enum": ["q", "p"]}}, None),
        ({"const": "p", "x-code-set": "S"}, {"S": {"const": "p"}}, None),
        ({"pattern": "^p", "x-code-set": "S"}, {"S": {"pattern": "^p"}}, None),
        ({"enum": ["p", "q"], "x-code-set": "S"}, {}, "names no registry entry"),
        ({"enum": ["p", "q"], "x-code-set": "S"}, {"S": {"enum": ["p"]}}, "is not the code's set"),
        ({"enum": ["p"], "x-code-set": "S"}, {"S": {"enum": ["p", "q"]}}, "is not the code's set"),
        ({"const": "p", "x-code-set": "S"}, {"S": {"const": "q"}}, "is not the code's"),
        ({"pattern": "^p", "x-code-set": "S"}, {"S": {"enum": ["p"]}}, "proves"),
        ({"x-code-set": "S"}, {"S": {"enum": ["p"]}}, "needs exactly one"),
        ({"enum": ["p"], "const": "p", "x-code-set": "S"}, {"S": {"enum": ["p"]}}, "exactly one"),
        ({"enum": ["p"], "x-code-set": ""}, {}, "is not a registry name"),
        ({}, {"S": {"enum": ["p"]}}, "declared by no node"),
    ],
)
def test_code_set_problems(
    node: dict[str, Any], registry: dict[str, dict[str, Any]], problem: str | None
) -> None:
    found = tools.code_set_problems(_declared(**node), registry)
    if problem is None:
        assert found == []
    else:
        assert len(found) == 1 and problem in found[0], found


def test_a_closed_object_is_not_narrowed_by_a_new_field() -> None:
    """Gap 1's own condition: only an open object let the key through before."""
    old, new = copy.deepcopy(PAIRS["base"]), copy.deepcopy(PAIRS["base"])
    for doc in (old, new):
        doc["$defs"]["Other"]["additionalProperties"] = False
    new["$defs"]["Other"]["properties"]["e"] = {"enum": ["x"]}
    changes = tools.classify(old, new)
    assert sorted((c.row, c.breaking) for c in changes) == [("new optional field", False)]


def test_a_changed_pattern_is_unlisted_with_or_without_a_declaration() -> None:
    for declared in ({}, {tools.CODE_SET: "x.RE"}):
        old, new = _declared(pattern="^p", **declared), _declared(pattern="^q", **declared)
        assert [(c.row, c.breaking) for c in tools.classify(old, new)] == [(tools.UNLISTED, True)]


# -- review of train CL (miForge's review, relayed 2026-11-29): D3 and G5 ----------------------------


def _new_field(schema: dict[str, Any]) -> list[tuple[str, str, bool]]:
    """The changes when the open object ``Other`` gains the optional field ``e`` (gap 1)."""
    old, new = copy.deepcopy(PAIRS["base"]), copy.deepcopy(PAIRS["base"])
    new["$defs"]["Other"]["properties"]["e"] = schema
    return sorted((c.path, c.row, c.breaking) for c in tools.classify(old, new))


@pytest.mark.parametrize("declared", ["", 7, None, ["x.S"]])
def test_only_a_named_code_set_makes_a_new_constraint_additive(declared: Any) -> None:
    """D3: an ``x-code-set`` that is empty or not a string declares nothing, so the new set is the
    breaking ``constraint introduced``; a registry name (the control) makes it additive."""
    path = "$defs.Other.properties.e"
    assert _new_field({"enum": ["x"], tools.CODE_SET: declared}) == [
        (path, "new optional field", False),
        (f"{path}.enum", tools.INTRODUCED, True),
    ]
    assert _new_field({"enum": ["x"], tools.CODE_SET: "x.S"}) == [
        (path, "new optional field", False),
        (f"{path}.enum", tools.CODE_SET_INTRODUCED, False),
    ]


def test_gap_1_walks_a_new_fields_then_and_else() -> None:
    """G5: a new field's conditional branches constrain what it sends; only the ``if`` (the
    condition) is skipped."""
    path = "$defs.Other.properties.e"
    for branch in ("then", "else"):
        found = _new_field(
            {
                "type": "object",
                "if": {"properties": {"w": {"const": 1}}},
                branch: {"properties": {"v": {"enum": ["x"]}}},
            }
        )
        assert found == [
            (path, "new optional field", False),
            (f"{path}.{branch}.properties.v.enum", tools.INTRODUCED, True),
        ], branch
