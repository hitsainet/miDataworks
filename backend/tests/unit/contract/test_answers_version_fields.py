"""``GET /versions/{id}?fields=`` answers ``VersionFieldsAnswer`` beside the whole ``VersionOut``
(FU-7a MCP gap (e); declared on train D1, 2026-11-28).

The trimmed answer is derived from ``VersionOut``: in the committed contract it requires exactly
``VERSION_IDENTITY`` and lists every ``VersionOut`` field, so a trim that drops the version's
identity is off the contract, and a field added to ``VersionOut`` is accepted in a trim too.
"""

from __future__ import annotations

from src.schemas.versions import VERSION_IDENTITY, VersionOut
from tests.support.answer_validator import answer_check

KEY = "GET /api/v1/versions/{version_id}"


def _defs() -> dict:
    return answer_check().contract["$defs"]


def test_the_read_answers_the_whole_version_or_its_trim() -> None:
    entry = answer_check().contract["responses"][KEY]["200"]
    members = entry.get("anyOf") or entry.get("oneOf")
    assert {m["$ref"].rsplit("/", 1)[-1] for m in members} == {"VersionOut", "VersionFieldsAnswer"}


def test_the_trim_requires_exactly_the_identity_and_lists_every_field() -> None:
    trim = _defs()["VersionFieldsAnswer"]
    assert sorted(trim["required"]) == sorted(VERSION_IDENTITY)
    assert set(trim["properties"]) == set(VersionOut.model_fields)


def test_a_trim_without_its_identity_is_off_the_contract() -> None:
    check = answer_check()
    trimmed = {
        "id": "v1",
        "dataset_id": "d1",
        "dataset_name": "humor",
        "number": 1,
        "state": "completed",
        "sensitivity": None,
        "splits": [],
    }
    assert check.check(KEY, 200, trimmed) == []
    for name in VERSION_IDENTITY:
        smaller = {k: v for k, v in trimmed.items() if k != name}
        assert check.check(KEY, 200, smaller) != [], name
