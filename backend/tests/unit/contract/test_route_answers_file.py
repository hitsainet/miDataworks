"""The answer corpus the MCP tests read is still the contract's (023 FTASKS 7.3, 7.5).

Every row of ``tests/fixtures/route_answers.json`` validates, in the strict form, against its route's
committed entry; and every route an MCP tool's documented call reaches that answers JSON has a row.
"""

from __future__ import annotations

import pytest

from tests.support.answer_validator import answer_check
from tests.support.route_answers import answers

ROWS = [(key, status, body) for key, by in answers().items() for status, body in by.items()]


@pytest.mark.parametrize(("key", "status", "body"), ROWS, ids=[f"{k} {s}" for k, s, _ in ROWS])
def test_each_recorded_answer_is_on_its_contract(key: str, status: str, body: object) -> None:
    assert answer_check().check(key, int(status), body) == []


def test_every_called_json_route_has_a_recorded_answer() -> None:
    from tests.integration.test_called_routes_answer import called_routes

    contract = answer_check().contract
    pending = {"$ref": "#/$defs/ApprovalPending"}
    json_routes = {
        k
        for k in called_routes()
        if any(  # a route whose own answer has a body (not only the gate's pending 202)
            s[:1].isdigit() and body != pending
            for s, body in contract["responses"].get(k, {}).items()
        )
    }
    assert sorted(json_routes - set(answers())) == []


def test_the_corpus_names_no_workstation_path() -> None:
    """The corpus ships to the public mirror: a captured temporary path (``disk_path``) is written
    as ``/tmp/pytest/…``, never the capturing machine's own (its user name, its scratch folders).
    Train D1 review, 2026-11-28: the capture had written ``/tmp/pytest-of-<user>/…``."""
    from tests.support.route_answers import PATH, TMP_PLACEHOLDER, _cut

    text = PATH.read_text(encoding="utf-8")
    assert "pytest-of-" not in text and "/home/" not in text and "/claude-" not in text
    assert (
        _cut("/tmp/pytest-of-u/pytest-7/popen-gw3/test_x0/data") == TMP_PLACEHOLDER + "test_x0/data"
    )
    assert _cut("/s/tmp/pytest-of-u/pytest-63/test_y0/data") == TMP_PLACEHOLDER + "test_y0/data"
