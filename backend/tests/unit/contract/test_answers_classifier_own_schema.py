"""ENH016-DW-ANS1 (operator, 2026-12-09, option (a)): "own schema revised within its version".

A schema this repository produces (its file is in this repository's ``docs/schemas/``), revised within its own
version, is additive when its byte-sync test and its added-within-v1 tests pass and its ``$id`` is unchanged. The
writer proves those conditions (``answers_contract.own_schemas()``) and passes the proven ``$id``s to the classifier
(``contract_tools.classify(..., own=...)``); the classifier then rates the revision as ONE
``own schema revised within its version`` change, unless the revision holds a change in ``NOT_WITHIN_VERSION``.

These cases are miDataworks' own (the row's synthetic pairs are not in the shared pairs file, which must stay
byte-identical to miForge's): the row on synthetic documents, each negative control (another repository's file,
a changed ``$id``, a file elsewhere, a removal, an unproven schema, an unreadable document), the real 026 revision of
``midataworks-dataset-version-v1.json`` from this repository's history, the writer, and the consumer comparison.
Controls: ``0xcc/reviews/026_implementation_controls_2026-12-09.md``, section "ENH016-DW-ANS1".
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from src.schemas import answers_contract
from src.schemas import contract_tools as tools
from src.schemas import dataset_version as dv

OURS = "https://raw.githubusercontent.com/hitsainet/miDataworks/main/docs/schemas/thing-v1.json"
FILE = "docs/schemas/thing-v1.json"
#: The dataset-version file's sha256 before 026 (021 push 1, ``388d406e``): revision 9's ``external`` entry.
PRE026_SHA256 = "2c3959d24edb4928c9e5e7946315a0495a7df898341d49a4c9cf13a3de2afb5c"
#: ... and after it (revision 15's ``external`` entry); 021 A2 revised the file again at revision 16, so the 026
#: revision is pinned by its own two shas, not by whatever the committed contract names now.
POST026_SHA256 = "38c577ffbdd8d6a362a808632327d4cc9d892e67bc9070ed7cc0e4a312e6d282"


def _schema(sid: str = OURS) -> dict[str, Any]:
    return {
        "$id": sid,
        "type": "object",
        "properties": {"code": {"$ref": "#/$defs/Caveat"}, "kind": {"type": "string"}},
        "required": ["code"],
        "$defs": {
            "Caveat": {"type": "string", "enum": ["a", "b"]},
            "Split": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "allOf": [{"if": {"properties": {"name": {"const": "x"}}}, "then": {}}],
            },
        },
    }


def _revised(doc: dict[str, Any]) -> dict[str, Any]:
    """026's shape: an enum widened, and an ``allOf`` member keyed on a property the old file lacked."""
    new = copy.deepcopy(doc)
    new["$defs"]["Caveat"]["enum"].append("c")
    new["$defs"]["Split"]["properties"]["jlens"] = {"type": ["object", "null"]}
    new["$defs"]["Split"]["allOf"].append(
        {"if": {"properties": {"jlens": {"type": "object"}}}, "then": {"required": ["name"]}}
    )
    return new


def _contract(sid: str, sha: str, file: str = FILE) -> dict[str, Any]:
    return {
        "responses": {"GET /x": {"200": {"$ref": sid}}},
        "excluded": {},
        "external": {sid: {"file": file, "sha256": sha}},
        "$defs": {},
    }


def _resolver(*docs: dict[str, Any]) -> tools.Resolver:
    by = {(d["$id"], f"sha-{i}"): d for i, d in enumerate(docs)}
    return lambda sid, sha: by.get((sid, sha))


def _rows(changes: list[tools.Change]) -> list[tuple[str, str, bool]]:
    return sorted((c.path, c.row, c.breaking) for c in changes)


def test_the_row_is_additive_and_named_by_the_operators_decision() -> None:
    assert tools.OWN_SCHEMA_REVISED == "own schema revised within its version"
    assert tools.OWN_SCHEMA_REVISED in tools.ADDITIVE_ROWS
    assert not tools.Change("p", tools.OWN_SCHEMA_REVISED).breaking
    assert set(tools.NOT_WITHIN_VERSION) == {
        "removed",
        "made required",
        "retyped",
        "sometimes absent",
        # the ANS1 tightening (026 FTASKS 8.x hand-off)
        "enum value removed",
        "constraint added",
        "closed",
    }
    assert not set(tools.NOT_WITHIN_VERSION) & tools.ADDITIVE_ROWS


def test_an_own_schema_revised_within_its_version_is_one_additive_change() -> None:
    old, new = _schema(), _revised(_schema())
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), frozenset({OURS})
    )
    assert _rows(changes) == [(f"external.{OURS}.sha256", tools.OWN_SCHEMA_REVISED, False)]


def test_negative_control_another_repositorys_schema_stays_breaking() -> None:
    """The same revision, not in ``own`` (a vendored file, or a call that proves nothing): breaking, row by row."""
    old, new = _schema(), _revised(_schema())
    for own in (frozenset(), frozenset({"https://elsewhere.example/thing-v1.json"})):
        changes = tools.classify(
            _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), own
        )
        assert _rows(changes) == [
            ("$defs.Caveat.enum", "enum widened", True),
            ("$defs.Split.allOf[1]", tools.UNLISTED, True),
        ]
    # The default is no own schema at all.
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new)
    )
    assert tools.breaking(changes)


def test_negative_control_a_changed_id_stays_breaking() -> None:
    """A new ``$id`` is another key of ``external``: the old one removed, the route's ``$ref`` retyped."""
    moved = OURS.replace("thing-v1", "thing-v2")
    old, new = _schema(), _revised(_schema(moved))
    changes = tools.classify(
        _contract(OURS, "sha-0"),
        _contract(moved, "sha-1", "docs/schemas/thing-v2.json"),
        _resolver(old, new),
        frozenset({OURS, moved}),
    )
    assert tools.breaking(changes)
    assert ("external." + OURS, "removed", True) in _rows(changes)
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}


def test_negative_control_a_document_whose_id_disagrees_with_its_entry_stays_breaking() -> None:
    """The entry keeps its key, but the file now states another ``$id``."""
    old = _schema()
    new = _revised(_schema())
    new["$id"] = OURS.replace("thing-v1", "thing-v2")
    by = {"sha-0": old, "sha-1": new}
    changes = tools.classify(
        _contract(OURS, "sha-0"),
        _contract(OURS, "sha-1"),
        lambda sid, sha: by.get(sha),
        frozenset({OURS}),
    )
    assert tools.breaking(changes)
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}


@pytest.mark.parametrize(
    "file",
    ["backend/src/schemas/vendored/thing-v1.json", "docs/schemas/other-v1.json", "thing-v1.json"],
)
def test_negative_control_a_file_outside_docs_schemas_under_its_name_stays_breaking(
    file: str,
) -> None:
    old, new = _schema(), _revised(_schema())
    changes = tools.classify(
        _contract(OURS, "sha-0", file),
        _contract(OURS, "sha-1", file),
        _resolver(old, new),
        frozenset({OURS}),
    )
    assert tools.breaking(changes)
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}


@pytest.mark.parametrize(
    ("edit", "row"),
    [
        (lambda d: d["properties"].pop("kind"), "removed"),
        (lambda d: d["required"].append("kind"), "made required"),
        (lambda d: d["properties"]["kind"].__setitem__("type", "integer"), "retyped"),
        (lambda d: d["required"].remove("code"), "sometimes absent"),
    ],
    ids=["removed", "made-required", "retyped", "sometimes-absent"],
)
def test_negative_control_a_change_no_version_absorbs_stays_breaking(edit: Any, row: str) -> None:
    """Under ``own``, a revision that also holds a removal (or the other three) is breaking: the row covers a
    revision WITHIN the version, and these make an earlier document invalid or drop what its reader relied on.
    """
    old, new = _schema(), _revised(_schema())
    edit(new)
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), frozenset({OURS})
    )
    assert row in {c.row for c in tools.breaking(changes)}
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}


@pytest.mark.parametrize(
    ("edit", "row", "where"),
    [
        (
            lambda d: d["$defs"]["Caveat"]["enum"].remove("a"),
            "enum value removed",
            "$defs.Caveat.enum",
        ),
        (
            lambda d: d["properties"]["kind"].__setitem__("pattern", "^k"),
            "constraint added",
            f"external.{OURS}.properties.kind.pattern",
        ),
        (
            lambda d: d["properties"]["kind"].__setitem__("maxLength", 8),
            "constraint added",
            f"external.{OURS}.properties.kind.maxLength",
        ),
        (
            lambda d: d.__setitem__("additionalProperties", False),
            "closed",
            f"external.{OURS}.additionalProperties",
        ),
        (
            lambda d: d["$defs"]["Split"].__setitem__("additionalProperties", False),
            "closed",
            "$defs.Split.additionalProperties",
        ),
    ],
    ids=["enum-value-removed", "pattern", "maxLength", "closed-root", "closed-definition"],
)
def test_negative_control_a_tightening_stays_breaking(edit: Any, row: str, where: str) -> None:
    """ANS1 tightening (tracked; 026 FTASKS 8.x hand-off): under ``own``, a revision that also removes an enum value,
    puts a new ``pattern`` or ``maxLength`` on an EXISTING field, or closes an object is breaking: each can make a
    document written before it invalid. Before the tightening each read as one additive own revision.
    """
    old, new = _schema(), _revised(_schema())
    edit(new)
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), frozenset({OURS})
    )
    assert (where, row, True) in _rows(changes)
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}


def test_a_new_field_with_a_pattern_is_not_a_tightening() -> None:
    """The walk covers EXISTING nodes only: a field new in the revision, with its own ``pattern``, leaves the own
    revision additive (a document written before it does not hold it)."""
    old, new = _schema(), _revised(_schema())
    new["properties"]["added"] = {"type": "string", "pattern": "^a", "maxLength": 4}
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), frozenset({OURS})
    )
    assert _rows(changes) == [(f"external.{OURS}.sha256", tools.OWN_SCHEMA_REVISED, False)]


def test_negative_control_an_unreadable_document_fails_closed() -> None:
    old = _schema()
    for resolve in (None, _resolver(old)):
        changes = tools.classify(
            _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), resolve, frozenset({OURS})
        )
        assert _rows(changes) == [(f"external.{OURS}.sha256", tools.UNLISTED, True)]


def test_an_additive_revision_keeps_the_vendored_row() -> None:
    """Nothing breaking inside: the existing row, own or not (the new row only absorbs what it must)."""
    old = _schema()
    new = copy.deepcopy(old)
    new["$defs"]["Split"]["properties"]["jlens"] = {"type": ["object", "null"]}
    for own in (frozenset(), frozenset({OURS})):
        changes = tools.classify(
            _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), own
        )
        assert _rows(changes) == [
            (f"external.{OURS}.sha256", "vendored schema revised (additive)", False)
        ]


# -- the writer's proof (answers_contract.own_schemas) -------------------------------------------------


def test_the_dataset_version_schema_is_proven_own_now() -> None:
    assert answers_contract.own_schema_problems() == {dv.SCHEMA_ID: []}
    assert answers_contract.own_schemas() == frozenset({dv.SCHEMA_ID})


def test_no_vendored_schema_is_ever_own() -> None:
    """Every ``$id`` the proof may name is one this repository publishes (its ``hitsainet/miDataworks`` path), and
    none of the files it vendors from the suite (``mistudio-*``) is among them."""
    base = "https://raw.githubusercontent.com/hitsainet/miDataworks/main/docs/schemas/"
    assert all(sid.startswith(base) for sid in answers_contract.own_schema_problems())
    for path in answers_contract.SCHEMAS_DIR.glob("mistudio-*.json"):
        sid = json.loads(path.read_text(encoding="utf-8")).get("$id")
        assert sid not in answers_contract.own_schemas(), path.name


def test_the_proof_fails_when_the_bytes_are_not_the_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Byte sync: a docs copy that is not the model's bytes is not proven (so its revision stays breaking)."""
    real = dv.render_schema_file()
    monkeypatch.setattr(dv, "render_schema_file", lambda: real.replace(b'"title"', b'"Title"', 1))
    found = answers_contract.own_schema_problems()[dv.SCHEMA_ID]
    assert any("is not the model's bytes" in line for line in found), found
    assert answers_contract.own_schemas() == frozenset()


def test_the_proof_fails_when_added_within_v1_disagrees(monkeypatch: pytest.MonkeyPatch) -> None:
    """Added within v1: a name listed there that the file still requires (or a field it drops) is not proven."""
    monkeypatch.setattr(dv, "ADDED_WITHIN_V1", (*dv.ADDED_WITHIN_V1, ("Split", "name")))
    found = answers_contract.own_schema_problems()[dv.SCHEMA_ID]
    assert "Split.required is not its fields less ADDED_WITHIN_V1" in found, found
    assert answers_contract.own_schemas() == frozenset()


def test_the_proof_fails_when_the_packaged_copy_is_not_the_models(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """026 review F-5: byte sync covers BOTH copies. A packaged copy (what the app validates with) that
    is not the model's bytes is not proven, while the docs copy is."""
    stale = tmp_path / dv.SCHEMA_FILE_NAME
    stale.write_bytes(dv.render_schema_file().replace(b'"title"', b'"Title"', 1))
    monkeypatch.setattr(dv, "PACKAGED_SCHEMA_PATH", stale)
    found = answers_contract.own_schema_problems()[dv.SCHEMA_ID]
    assert found == [f"{stale} is not the model's bytes (run `{dv.REGENERATE_COMMAND}`)"], found
    assert answers_contract.own_schemas() == frozenset()


def test_the_proof_fails_when_an_added_name_is_not_a_required_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """026 review F-4: a name listed in ``ADDED_WITHIN_V1`` that the model does not have (a typo, or a
    field renamed away) leaves ``required`` unchanged, so only the per-name check can say so."""
    monkeypatch.setattr(dv, "ADDED_WITHIN_V1", (*dv.ADDED_WITHIN_V1, ("Split", "no_such_field")))
    found = answers_contract.own_schema_problems()[dv.SCHEMA_ID]
    assert "Split.no_such_field is added within v1 but not required" in found, found
    assert answers_contract.own_schemas() == frozenset()


# -- the real 026 revision, from this repository's history ---------------------------------------------


def _real_pair() -> tuple[dict[str, Any], dict[str, Any], tools.Resolver]:
    committed = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    before = copy.deepcopy(committed)
    before["external"][dv.SCHEMA_ID]["sha256"] = PRE026_SHA256
    committed = copy.deepcopy(committed)
    committed["external"][dv.SCHEMA_ID]["sha256"] = POST026_SHA256
    resolve = answers_contract.resolver(before, committed)
    if (
        resolve(dv.SCHEMA_ID, PRE026_SHA256) is None
        or resolve(dv.SCHEMA_ID, POST026_SHA256) is None
    ):
        pytest.skip(
            "the pre-026 dataset-version bytes are not in this checkout's history (a mirror copy)"
        )
    return answers_contract.body_of(before), answers_contract.body_of(committed), resolve


def test_the_026_revision_is_the_rows_and_only_the_rows() -> None:
    """Without the row it is exactly the three changes FTASKS 4.9 recorded; with the proof, one additive change."""
    old, new, resolve = _real_pair()
    assert _rows(tools.classify(old, new, resolve)) == [
        ("$defs.Caveat.properties.code.enum", "enum widened", True),
        ("$defs.Split.allOf[2]", tools.UNLISTED, True),
        ("$defs.Split.allOf[3]", tools.UNLISTED, True),
    ]
    assert _rows(tools.classify(old, new, resolve, answers_contract.own_schemas())) == [
        (f"external.{dv.SCHEMA_ID}.sha256", tools.OWN_SCHEMA_REVISED, False)
    ]


def _planted_predecessor(tmp_path: Path) -> Path:
    committed = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    before = answers_contract.body_of(committed)
    before["external"][dv.SCHEMA_ID]["sha256"] = PRE026_SHA256
    path = tmp_path / answers_contract.CONTRACT_FILENAME
    path.write_text(
        answers_contract.render(answers_contract.finished(before, committed["revision"] - 1)),
        encoding="utf-8",
    )
    return path


def test_the_writer_passes_its_proof_and_writes_the_next_revision(tmp_path: Path) -> None:
    _real_pair()  # skips on a mirror copy
    committed = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    path = _planted_predecessor(tmp_path)
    doc = answers_contract.write(committed, path)
    assert doc["revision"] == committed["revision"]
    assert path.read_text(encoding="utf-8") == answers_contract.CONTRACT_PATH.read_text(
        encoding="utf-8"
    )


def test_the_writer_refuses_when_the_proof_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _real_pair()
    committed = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    path = _planted_predecessor(tmp_path)
    before = path.read_bytes()
    monkeypatch.setattr(
        answers_contract, "own_schema_problems", lambda: {dv.SCHEMA_ID: ["planted: not proven"]}
    )
    with pytest.raises(answers_contract.BreakingAnswerChange) as refused:
        answers_contract.write(committed, path)
    assert {c.row for c in refused.value.changes} == {"enum widened", tools.UNLISTED}
    assert "planted: not proven" in str(refused.value)
    assert path.read_bytes() == before


def _put(name: str, node: dict[str, Any]) -> Any:
    return lambda d: d["properties"].__setitem__(name, copy.deepcopy(node))


@pytest.mark.parametrize(
    ("before", "after", "row", "where"),
    [
        (
            {"const": "x"},
            {"const": "y"},
            "enum value removed",
            "properties.mode.const",
        ),
        (
            {"const": "x"},
            {"enum": ["y", "z"]},
            "enum value removed",
            "properties.mode.enum",
        ),
        (
            {"type": "array", "items": {"type": "string"}},
            {"type": "array", "items": {"type": "string", "maxLength": 3}},
            "constraint added",
            "properties.mode.items.maxLength",
        ),
        (
            {"anyOf": [{"type": "string"}, {"type": "null"}]},
            {"anyOf": [{"type": "string", "pattern": "^m"}, {"type": "null"}]},
            "constraint added",
            "properties.mode.anyOf[0].pattern",
        ),
        (
            {"type": "object", "additionalProperties": {"type": "string"}},
            {"type": "object", "additionalProperties": {"type": "string", "maxLength": 3}},
            "constraint added",
            "properties.mode.additionalProperties.maxLength",
        ),
    ],
    ids=[
        "const-changed",
        "const-left-the-enum",
        "items",
        "equal-length-anyOf",
        "additional-schema",
    ],
)
def test_a_tightening_inside_a_nested_node_stays_breaking(
    before: dict[str, Any], after: dict[str, Any], row: str, where: str
) -> None:
    """026p2 review, controls R-C1 to R-C5 (each survived before): the walk reaches a ``const``, ``items``, the members
    of equal-length ``anyOf`` lists and a schema-valued ``additionalProperties`` of an EXISTING field.
    """
    old = _schema()
    _put("mode", before)(old)
    new = _revised(old)
    _put("mode", after)(new)
    changes = tools.classify(
        _contract(OURS, "sha-0"), _contract(OURS, "sha-1"), _resolver(old, new), frozenset({OURS})
    )
    assert (f"external.{OURS}.{where}", row, True) in _rows(changes)
    assert tools.OWN_SCHEMA_REVISED not in {c.row for c in changes}
