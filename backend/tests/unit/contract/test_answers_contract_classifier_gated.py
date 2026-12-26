"""The approval-gating classifier rows in miDataworks' copy (`src/schemas/contract_tools.py`): ENH014-CLASSIFIER-GATING's
two and ENH014-D10-ROW3 (operator, 2026-11-30). Suite decisions ENH014-CLASSIFIER-GATING and ENH014-D10-ROW3 give every
app's copy these rows; train PW2 had judged them "not applicable" here, and the gap failed closed (triage, 2026-12-01).

The cases are miServer's (`tests/unit/api/test_answers_contract_classifier_gated.py` at miServer `origin/main`), word
for word, on miDataworks' two-section document (the same layout as miServer's), plus the producer test on this repo's
committed `midataworks-answers-v1.json`:
- **newly gated**: a covered route gains its `x-approval-action` marker in the SAME change that adds its pending 202;
- **conditional form added**: an `allOf` gains a member conditioned on ONE discriminator value the old document never
  named;
- **newly covered with its gate**: a route moving from `excluded` to `responses` with its marker, a pending 202 as its
  only JSON answer, and its old media type still answered (`x-variants`).

Every other change of a marker or of an `allOf`'s length stays unlisted, so breaking. Controls (record
`0xcc/reviews/train_enh015_midataworks_2026-12-01.md`): each row out of `ADDITIVE_ROWS`; the 202 condition dropped; the
old-document check dropped from `conditional_members`; `_gate_arrival`'s marker, only-202 and media-type checks.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.schemas import contract_tools as tools

CONTRACT = Path(__file__).resolve().parents[4] / "docs" / "schemas" / "midataworks-answers-v1.json"

PENDING = {"$ref": "#/$defs/Pending"}


def _doc() -> dict:
    return {
        "responses": {
            "DELETE /s/{}": {"200": {"$ref": "#/$defs/Deleted"}},
            "POST /m": {
                "200": {"$ref": "#/$defs/Deleted"},
                "202": PENDING,
                "x-approval-action": "model_load",
            },
        },
        "excluded": {},
        "$defs": {
            "Deleted": {"type": "object", "properties": {"n": {"type": "integer"}}},
            "Pending": {"type": "object", "properties": {"approval_id": {"type": "string"}}},
            "Read": {
                "type": "object",
                "properties": {"action": {"type": "string"}, "result": {}},
                "allOf": [_form("model_load", "Deleted")],
            },
        },
    }


def _form(action: str, ref: str) -> dict:
    return {
        "if": {"properties": {"action": {"const": action}}, "required": ["action"]},
        "then": {"properties": {"result": {"$ref": f"#/$defs/{ref}"}}},
    }


def _rows(old: dict, new: dict) -> set[tuple[str, str, bool]]:
    return {(c.path, c.row, c.breaking) for c in tools.classify(old, new)}


def test_a_route_that_becomes_gated_with_its_pending_202_is_additive():
    old, new = _doc(), _doc()
    new["responses"]["DELETE /s/{}"].update({"202": PENDING, "x-approval-action": "session_delete"})
    rows = _rows(old, new)
    assert ("responses.DELETE /s/{}.x-approval-action", "newly gated", False) in rows
    assert ("responses.DELETE /s/{}.202", "new status code", False) in rows
    assert not tools.breaking(tools.classify(old, new))


def test_the_marker_without_a_new_202_is_breaking():
    old, new = _doc(), _doc()
    new["responses"]["DELETE /s/{}"]["x-approval-action"] = "session_delete"
    assert ("responses.DELETE /s/{}.x-approval-action", "unlisted change", True) in _rows(old, new)


def test_the_marker_on_a_route_that_already_answered_202_is_breaking():
    """PW1-S-b review (control M12 survived): "newly gated" needs the 202 to be NEW in the same change. A route that
    already answered a 202 of its own (an accepted job) and gains the marker would change what that 202 means.
    """
    old, new = _doc(), _doc()
    old["responses"]["DELETE /s/{}"]["202"] = {"$ref": "#/$defs/Deleted"}
    new["responses"]["DELETE /s/{}"].update(
        {"202": {"$ref": "#/$defs/Deleted"}, "x-approval-action": "session_delete"}
    )
    assert ("responses.DELETE /s/{}.x-approval-action", "unlisted change", True) in _rows(old, new)
    assert tools.breaking(tools.classify(old, new))


def test_a_marker_changed_or_removed_is_breaking():
    old, new = _doc(), _doc()
    new["responses"]["POST /m"]["x-approval-action"] = "model_unload"
    assert ("responses.POST /m.x-approval-action", "unlisted change", True) in _rows(old, new)
    gone = _doc()
    del gone["responses"]["POST /m"]["x-approval-action"]
    assert ("responses.POST /m.x-approval-action", "unlisted change", True) in _rows(_doc(), gone)


def test_a_new_actions_result_form_is_additive():
    old, new = _doc(), _doc()
    new["$defs"]["Read"]["allOf"].insert(0, _form("a_new_action", "Deleted"))
    rows = _rows(old, new)
    assert ("$defs.Read.allOf[0]", "conditional form added", False) in rows
    assert not tools.breaking(tools.classify(old, new))


def test_a_form_for_a_value_the_old_document_named_is_breaking():
    """`model_load` already existed: its results were constrained by nothing new before, so a second form narrows
    objects that could exist."""
    old = _doc()
    old["$defs"]["Read"]["allOf"] = []
    old["responses"]["POST /m"][
        "x-approval-action"
    ] = "model_load"  # the value is named in the old document
    new = copy.deepcopy(old)
    new["$defs"]["Read"]["allOf"] = [_form("model_load", "Deleted")]
    assert ("$defs.Read.allOf[0]", "unlisted change", True) in _rows(old, new)


def test_an_added_member_of_another_shape_is_breaking():
    old, new = _doc(), _doc()
    new["$defs"]["Read"]["allOf"].append({"required": ["result"]})
    assert ("$defs.Read.allOf[1]", "unlisted change", True) in _rows(old, new)


@pytest.mark.parametrize(
    "case, member",
    [
        (
            "a condition that does not require its property",
            {"if": {"properties": {"action": {"const": "a_new_action"}}}, "then": {}},
        ),
        # miForge PW4 review control CLS15 (2026-11-30): a `required` naming ANOTHER property. The condition then also
        # holds for an object without `action`, so it is no discriminator; miServer's copy refused it, and no case said so.
        (
            "a condition that requires another property",
            {
                "if": {"properties": {"action": {"const": "a_new_action"}}, "required": ["result"]},
                "then": {},
            },
        ),
        (
            "a condition on a non-string value",
            {"if": {"properties": {"action": {"const": 7}}, "required": ["action"]}, "then": {}},
        ),
        (
            "a condition on two properties",
            {
                "if": {
                    "properties": {
                        "action": {"const": "a_new_action"},
                        "status": {"const": "done"},
                    },
                    "required": ["action", "status"],
                },
                "then": {},
            },
        ),
        (
            "a condition with an else",
            {
                "if": {"properties": {"action": {"const": "a_new_action"}}, "required": ["action"]},
                "then": {},
                "else": {},
            },
        ),
    ],
)
def test_an_added_member_that_is_no_discriminator_is_breaking(case, member):
    old, new = _doc(), _doc()
    new["$defs"]["Read"]["allOf"].append(member)
    assert ("$defs.Read.allOf[1]", "unlisted change", True) in _rows(old, new), case


def test_an_old_member_still_compares_and_a_dropped_one_is_breaking():
    old, new = _doc(), _doc()
    new["$defs"]["Read"]["allOf"] = [
        _form("model_load", "Pending"),
        _form("a_new_action", "Deleted"),
    ]
    rows = _rows(old, new)
    assert ("$defs.Read.allOf[0].then.properties.result.$ref", "retyped", True) in rows
    dropped = _doc()
    dropped["$defs"]["Read"]["allOf"] = [_form("x_one", "Deleted"), _form("x_two", "Deleted")]
    assert ("$defs.Read.allOf", "unlisted change", True) in _rows(_doc(), dropped)


# ── ENH014-D10-ROW3: "newly covered with its gate" ─────────────────────────────────────────────────────────────


def _excluded_doc() -> dict:
    doc = _doc()
    doc["excluded"] = {
        "GET /e/{}": {"media_type": "text/plain", "reason": "The report, plain text"}
    }
    return doc


def _gated(entry: dict | None = None) -> dict:
    """The entry the writer emits for a route that gains its gate: the marker, the pending 202, and the media type
    the route already answered, now a variant (`answers_contract.contract_from`)."""
    return entry or {
        "202": PENDING,
        "x-approval-action": "session_delete",
        "x-variants": {"text/plain": "The report, plain text"},
    }


def _moved(entry: dict) -> dict:
    new = _excluded_doc()
    del new["excluded"]["GET /e/{}"]
    new["responses"]["GET /e/{}"] = entry
    return new


MOVED = "moved between responses and excluded"


def test_a_route_that_leaves_excluded_with_its_gate_is_additive():
    rows = _rows(_excluded_doc(), _moved(_gated()))
    assert rows == {("responses.GET /e/{}", "newly covered with its gate", False)}
    assert not tools.breaking(tools.classify(_excluded_doc(), _moved(_gated())))
    assert tools.NEWLY_COVERED_WITH_GATE in tools.ADDITIVE_ROWS


@pytest.mark.parametrize(
    "case, entry",
    [
        # the negative pair the ruling names: the move WITHOUT its gate (no marker, then no pending 202)
        ("no marker", {"202": PENDING, "x-variants": {"text/plain": "r"}}),
        (
            "no pending 202",
            {"x-approval-action": "session_delete", "x-variants": {"text/plain": "r"}},
        ),
        # and the gate with something else: a typed body for an answer the route already sent is a retyping
        (
            "a JSON 200 besides the 202",
            {
                "200": {"$ref": "#/$defs/Deleted"},
                "202": PENDING,
                "x-approval-action": "session_delete",
                "x-variants": {"text/plain": "r"},
            },
        ),
        ("the old media type dropped", {"202": PENDING, "x-approval-action": "session_delete"}),
        (
            "another media type",
            {
                "202": PENDING,
                "x-approval-action": "session_delete",
                "x-variants": {"text/csv": "r"},
            },
        ),
        (
            "a marker that is not a name",
            {
                "202": PENDING,
                "x-approval-action": ["session_delete"],
                "x-variants": {"text/plain": "r"},
            },
        ),
    ],
)
def test_a_move_out_of_excluded_without_exactly_its_gate_stays_breaking(case, entry):
    old, new = _excluded_doc(), _moved(entry)
    assert ("responses.GET /e/{}", MOVED, True) in _rows(old, new), case
    assert tools.breaking(tools.classify(old, new)), case


def test_a_route_with_no_body_cannot_arrive_under_row_3():
    """miForge's row 3 (PW4 review §2.2) admits a no-body route through its writer's `x-no-body`. miServer's writer
    has no no-body route: `contract_from` refuses a route with no 2xx body ("declares no 2xx body at all"), so an
    `excluded` row always names a media type. A row without one (`media_type: null`) moving with its gate stays
    breaking here (fails closed): admitting it would need the writer's no-body form first."""
    old = _excluded_doc()
    old["excluded"]["GET /e/{}"] = {"media_type": None, "reason": "no body"}
    for entry in (
        _gated(),
        {"202": PENDING, "x-approval-action": "session_delete", "x-no-body": ["204"]},
    ):
        new = copy.deepcopy(old)
        del new["excluded"]["GET /e/{}"]
        new["responses"]["GET /e/{}"] = entry
        assert ("responses.GET /e/{}", MOVED, True) in _rows(old, new), entry


def test_the_reverse_move_stays_breaking_even_from_a_gated_route():
    """A gated route leaving `responses` for `excluded` loses its typed answers: breaking, whatever it carried."""
    old = _moved(_gated())
    new = _excluded_doc()
    assert _rows(old, new) == {("excluded.GET /e/{}", MOVED, True)}


def test_the_gated_entry_is_followed_into_its_definitions():
    """The pending 202's definition is compared like any other reference: a changed `Pending` is still seen."""
    new = _moved(_gated())
    new["$defs"]["Pending"]["properties"]["approval_id"] = {"type": "integer"}
    rows = _rows(_excluded_doc(), new)
    assert ("responses.GET /e/{}", "newly covered with its gate", False) in rows
    assert ("$defs.Pending.properties.approval_id.type", "retyped", True) in rows


def _committed() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def test_the_producers_own_document_moves_one_of_its_excluded_routes_under_the_row():
    """Producer test (ENH014-D10-ROW3): the committed `midataworks-answers-v1.json`, with one of its own `excluded`
    routes gated the way the writer writes a gate (a registered action, the document's own pending envelope, the old
    media type kept as a variant), classifies as the row and nothing else. Both of miServer's excluded routes are
    reads with no gate today, so the move is built from the document's pieces rather than regenerated (miServer's
    words; miDataworks' excluded routes likewise have no gate)."""
    from src.core.agent_origin import APPROVAL_ACTIONS

    old = _committed()
    assert old["excluded"], "the committed contract has no excluded route: this test sees nothing"
    key, row = next(
        (k, r) for k, r in sorted(old["excluded"].items()) if isinstance(r["media_type"], str)
    )
    pending = next(
        v["202"]
        for v in old["responses"].values()
        if v.get("202") == {"$ref": "#/$defs/ApprovalPending"}
    )
    action = sorted(APPROVAL_ACTIONS)[0]
    new = copy.deepcopy(old)
    del new["excluded"][key]
    new["responses"][key] = {
        "202": pending,
        "x-approval-action": action,
        "x-variants": {row["media_type"]: row["reason"]},
    }
    assert _rows(old, new) == {(f"responses.{key}", "newly covered with its gate", False)}
    # The negative pair on the same document: without the marker, and without the old media type.
    unmarked = copy.deepcopy(new)
    del unmarked["responses"][key]["x-approval-action"]
    assert _rows(old, unmarked) == {(f"responses.{key}", MOVED, True)}
    retyped = copy.deepcopy(new)
    del retyped["responses"][key]["x-variants"]
    assert _rows(old, retyped) == {(f"responses.{key}", MOVED, True)}


def test_the_three_rows_are_additive_and_named_as_miserver_names_them():
    assert (
        tools.NEWLY_GATED == "newly gated"
        and tools.CONDITIONAL_FORM_ADDED == "conditional form added"
    )
    assert tools.NEWLY_COVERED_WITH_GATE == "newly covered with its gate"
    assert {
        tools.NEWLY_GATED,
        tools.CONDITIONAL_FORM_ADDED,
        tools.NEWLY_COVERED_WITH_GATE,
    } <= tools.ADDITIVE_ROWS
    assert tools.APPROVAL_MARKER == "x-approval-action"


# --- ENH016-APPROVAL-RESULT-UNION (suite D62, operator, 2026-12-10) ------------------------------
# An approval action's stored-result union may GAIN a member; removing or changing one stays
# breaking. Ported from miServer `9a0f18ab` (`test_answers_contract_classifier_gated.py`).


def _union_doc(*members: str, defs: tuple[str, ...] = ("JLensOverride", "WatchlistArmed")) -> dict:
    union = [{"$ref": f"#/$defs/{m}"} for m in members] + [{"type": "null"}]
    d: dict = {
        "responses": {"POST /a": {"200": {"$ref": "#/$defs/ApprovalRead"}}},
        "excluded": {},
        "$defs": {
            name: {"type": "object", "properties": {"x": {"type": "integer"}}} for name in defs
        },
    }
    d["$defs"]["ApprovalRead"] = {
        "type": "object",
        "properties": {"action": {"type": "string"}, "result": {}},
        "allOf": [
            {
                "if": {
                    "properties": {"action": {"const": "jlens_ungated_use"}},
                    "required": ["action"],
                },
                "then": {"properties": {"result": {"anyOf": union}}},
            }
        ],
    }
    return d


def test_an_approval_result_union_that_gains_a_member_is_additive():
    old, new = _union_doc("JLensOverride"), _union_doc("JLensOverride", "WatchlistArmed")
    assert _rows(old, new) == {
        (
            "$defs.ApprovalRead.allOf[0].then.properties.result.anyOf[1]",
            tools.APPROVAL_RESULT_MEMBER_ADDED,
            False,
        )
    }


def test_an_approval_result_union_that_loses_a_member_is_breaking():
    old, new = _union_doc("JLensOverride", "WatchlistArmed"), _union_doc("WatchlistArmed")
    assert tools.breaking(tools.classify(old, new))


def test_a_gained_member_beside_a_removed_one_is_breaking():
    old = _union_doc("JLensOverride")
    new = _union_doc(
        "WatchlistArmed",
        "JLensOverride2",
        defs=("JLensOverride", "WatchlistArmed", "JLensOverride2"),
    )
    assert tools.breaking(tools.classify(old, new))


def test_a_kept_members_definition_that_changed_is_still_classified():
    old, new = _union_doc("JLensOverride"), _union_doc("JLensOverride", "WatchlistArmed")
    new["$defs"]["JLensOverride"]["properties"]["x"] = {"type": "string"}
    assert tools.breaking(tools.classify(old, new))


def test_a_new_members_definition_is_followed():
    """The added member's referenced definition is compared old against new (``follow``): a new
    member naming a definition the old document lacks is classified, never skipped."""
    old = _union_doc("JLensOverride", defs=("JLensOverride",))
    new = _union_doc("JLensOverride", "WatchlistArmed")
    rows = _rows(old, new)
    assert any(path == "$defs.WatchlistArmed" for path, _, _ in rows)


def test_a_union_gaining_a_member_outside_an_approval_result_stays_breaking():
    old, new = _union_doc("JLensOverride"), _union_doc("JLensOverride", "WatchlistArmed")
    for d in (old, new):
        d["$defs"]["Other"] = d["$defs"].pop("ApprovalRead")
        d["responses"]["POST /a"]["200"] = {"$ref": "#/$defs/Other"}
    assert tools.breaking(tools.classify(old, new))


# --- ROLE-SET-WIDENING (operator, 2026-12-13, ET) -------------------------------------------------
# Widening a producer-declared role code set (``x-code-set`` + ``x-role-code-set: true``) is additive,
# because consumers must refuse a role they do not know (miDataworks FR-021.34). Any other enum widened
# stays breaking. The same cases are in every copy of the classifier.

ROLE_PATH = "$defs.Mark.properties.role.enum"


def _role_doc(values: list[str], **marks: object) -> dict:
    node: dict = {"type": "string", "enum": values, **marks}
    return {
        "responses": {"GET /m": {"200": {"$ref": "#/$defs/Mark"}}},
        "excluded": {},
        "$defs": {"Mark": {"type": "object", "properties": {"role": node}, "required": ["role"]}},
    }


ROLE_MARKS = {tools.CODE_SET: "x.Role", tools.ROLE_CODE_SET: True}


def test_a_role_code_set_that_gains_a_value_is_additive():
    old = _role_doc(["a", "b"], **ROLE_MARKS)
    new = _role_doc(["a", "b", "c"], **ROLE_MARKS)
    rows = _rows(old, new)
    assert (ROLE_PATH, tools.ROLE_SET_WIDENED, False) in rows
    assert not tools.breaking(tools.classify(old, new)), rows
    # the marker kept on both sides: the same
    assert not tools.breaking(tools.classify(_role_doc(["a"], **ROLE_MARKS), new))


def test_declaring_the_role_set_and_widening_it_in_one_revision_is_breaking():
    # The marker must be on BOTH sides: adding it and a value in one change is an ordinary widening.
    old = _role_doc(["a", "b"])
    new = _role_doc(["a", "b", "c"], **ROLE_MARKS)
    assert (ROLE_PATH, "enum widened", True) in _rows(old, new)
    assert tools.breaking(tools.classify(old, new))
    # the marker dropped in the same change as a widening: breaking too
    assert tools.breaking(tools.classify(_role_doc(["a"], **ROLE_MARKS), _role_doc(["a", "b"])))


@pytest.mark.parametrize(
    "marks",
    [
        {},
        {tools.CODE_SET: "x.Role"},
        {tools.ROLE_CODE_SET: True},
        {tools.CODE_SET: "x.Role", tools.ROLE_CODE_SET: "yes"},
    ],
    ids=["undeclared", "code-set-only", "role-marker-only", "marker-not-true"],
)
def test_an_ordinary_enum_widening_stays_breaking(marks):
    old, new = _role_doc(["a", "b"]), _role_doc(["a", "b", "c"], **marks)
    assert (ROLE_PATH, "enum widened", True) in _rows(old, new)
    assert tools.breaking(tools.classify(old, new))


def test_a_role_set_that_loses_a_value_is_breaking():
    old = _role_doc(["a", "b"], **ROLE_MARKS)
    for values in (["a"], ["a", "c"]):
        assert tools.breaking(tools.classify(old, _role_doc(values, **ROLE_MARKS)))


def test_the_role_marker_must_be_the_registrys():
    doc = _role_doc(["a"], **ROLE_MARKS)
    assert not tools.code_set_problems(doc, {"x.Role": {"enum": ["a"], tools.ROLE_CODE_SET: True}})
    assert tools.code_set_problems(doc, {"x.Role": {"enum": ["a"]}})
    assert tools.code_set_problems(_role_doc(["a"], **{tools.ROLE_CODE_SET: True}), {})


# --- rev 16's grandfathered role widening is keyed to the (15, 16) step only ---------------------


def _rev16_shaped(revision_before: int, revision_after: int) -> list:
    from tests.support.rev16_role_exemption import without_rev16_exemption

    path = "$defs.WspMarkOut.properties.role.enum"

    def doc(values: list[str], **marks: object) -> dict:
        node: dict = {"type": "string", "enum": values, **marks}
        return {
            "responses": {"GET /m": {"200": {"$ref": "#/$defs/WspMarkOut"}}},
            "excluded": {},
            "$defs": {"WspMarkOut": {"type": "object", "properties": {"role": node}}},
        }

    # rev 16's shape: the marker added and a value added in one revision
    changes = tools.classify(doc(["a", "b"]), doc(["a", "b", "c"], **ROLE_MARKS))
    assert (path, "enum widened") in {(c.path, c.row) for c in changes}
    return without_rev16_exemption(tools.breaking(changes), revision_before, revision_after)


def test_the_rev16_exemption_covers_its_own_step():
    assert _rev16_shaped(15, 16) == []
    assert _rev16_shaped(2, 17) == []  # a comparison containing the 15 -> 16 step


@pytest.mark.parametrize("pair", [(16, 17), (17, 18), (14, 15)])
def test_the_same_shape_in_any_other_revision_is_breaking(pair):
    assert _rev16_shaped(*pair), pair


# --- rev 20's operator-approved widening is narrow: one step, two paths, one value ----------------


def _rule_doc(values: list[str], defn: str = "CalibrationStatus", prop: str = "rule") -> dict:
    node = {"anyOf": [{"type": "string", "enum": values}, {"type": "null"}]}
    return {
        "responses": {"GET /c": {"200": {"$ref": f"#/$defs/{defn}"}}},
        "excluded": {},
        "$defs": {defn: {"type": "object", "properties": {prop: node}}},
    }


RULES_R19 = ["operator_target", "held_out_rater", "default_c3"]


def _approved(old: dict, new: dict, before: int = 19, after: int = 20) -> list:
    from src.schemas import answers_contract

    bad = tools.breaking(tools.classify(old, new))
    assert bad, "the widening must be rated breaking before the row applies"
    return answers_contract.without_approved_widenings(bad, old, new, before, after)


def test_the_paired_rater_widening_is_approved_at_its_step():
    assert _approved(_rule_doc(RULES_R19), _rule_doc([*RULES_R19, "paired_rater"])) == []


def test_another_value_on_the_same_path_stays_breaking():
    assert _approved(_rule_doc(RULES_R19), _rule_doc([*RULES_R19, "something_else"]))
    assert _approved(_rule_doc(RULES_R19), _rule_doc([*RULES_R19, "paired_rater", "x"]))


def test_another_enum_widened_by_the_same_value_stays_breaking():
    old = _rule_doc(["a"], defn="LabelRunOut", prop="state")
    assert _approved(old, _rule_doc(["a", "paired_rater"], defn="LabelRunOut", prop="state"))


def test_the_same_widening_in_another_revision_stays_breaking():
    old, new = _rule_doc(RULES_R19), _rule_doc([*RULES_R19, "paired_rater"])
    assert _approved(old, new, 20, 21)


def test_the_writer_applies_the_approved_row(tmp_path):
    """The writer itself honours the newest approved row (rev 22's ``family_alias_write``,
    TD-027-1; before it rev 20's paired_rater): from the revision before it, without the row's
    values, the live contract writes as the row's revision (the row's wiring at ``write``, not
    only in the tests)."""
    import copy as _copy

    from src.schemas import answers_contract

    widening = max(answers_contract.APPROVED_WIDENINGS, key=lambda w: w.step)
    before, after = widening.step
    live = answers_contract.answers_contract()
    old = _copy.deepcopy(live)
    for path in widening.paths:
        node = answers_contract._at(old, path)
        node[:] = [v for v in node if v not in widening.added]
    target = tmp_path / answers_contract.CONTRACT_FILENAME
    target.write_text(
        answers_contract.render(answers_contract.finished(old, before)), encoding="utf-8"
    )
    assert answers_contract.write(path=target)["revision"] == after


def test_the_family_alias_widening_is_approved_narrowly():
    """TD-027-1: rev 22 may add exactly ``family_alias_write`` to the pending answer's action."""
    from src.schemas import answers_contract

    (row,) = [w for w in answers_contract.APPROVED_WIDENINGS if w.step == (21, 22)]
    assert row.added == frozenset({"family_alias_write"})
    assert row.paths == frozenset({"$defs.ApprovalPending.properties.action.enum"})


# -- RESPONSE-UNION-MEMBER-ADDED (operator, Sean McIntyre, 2026-12-18; ENH-018 049-C) -------------
# miServer's cases (74ba0182) plus the 049 review's F1: an answer that was X and becomes
# anyOf [X, Y], or oneOf [X, Y] where Y is a $ref to a schema whose schema_version const differs
# from X's, is additive; any other change beside it stays breaking.
ROUTE = "DELETE /s/{}"
STATUS = "200"
PATH = f"responses.{ROUTE}.{STATUS}"
ANSWER = {"$ref": "#/$defs/Deleted"}
V1 = {"$ref": "#/$defs/V1"}
V2 = {"$ref": "#/$defs/V2"}
V2_ID = "https://hitsai.net/schemas/x-v2.json"
V2_DOC = {
    "$id": V2_ID,
    "$ref": "#/$defs/XV2",
    "$defs": {"XV2": {"type": "object", "properties": {"schema_version": {"const": "2"}}}},
}


def _vdoc() -> dict:
    doc = _doc()
    for v in ("1", "2", "3"):
        doc["$defs"][f"V{v}"] = {
            "type": "object",
            "properties": {"schema_version": {"const": v}, "n": {"type": "integer"}},
        }
    doc.setdefault("external", {})
    _answer(doc, copy.deepcopy(V1))
    return doc


def _answer(doc: dict, schema: dict) -> None:
    doc["responses"][ROUTE][STATUS] = schema


def _union_rows(old: dict, new: dict, resolve=None) -> set:
    return {(c.path, c.row, c.breaking) for c in tools.classify(old, new, resolve)}


def test_the_response_union_row_is_additive_and_named_as_miservers() -> None:
    assert tools.RESPONSE_UNION_MEMBER_ADDED in tools.ADDITIVE_ROWS
    assert tools.RESPONSE_UNION_MEMBER_ADDED == "response union member added"


def test_an_any_of_member_added_is_additive() -> None:
    old, new = _doc(), _doc()
    _answer(new, {"anyOf": [copy.deepcopy(ANSWER), {"$ref": "#/$defs/Pending"}]})
    rows = _union_rows(old, new)
    assert rows == {(f"{PATH}.anyOf[1]", tools.RESPONSE_UNION_MEMBER_ADDED, False)}, rows


def test_a_one_of_member_of_another_schema_version_is_additive() -> None:
    old, new = _vdoc(), _vdoc()
    _answer(new, {"oneOf": [copy.deepcopy(V1), copy.deepcopy(V2)]})
    rows = _union_rows(old, new)
    assert rows == {(f"{PATH}.oneOf[1]", tools.RESPONSE_UNION_MEMBER_ADDED, False)}, rows


def test_a_one_of_member_in_an_external_document_is_read_through_the_resolver() -> None:
    old, new = _vdoc(), _vdoc()
    _answer(new, {"oneOf": [copy.deepcopy(V1), {"$ref": V2_ID}]})
    new.setdefault("external", {})[V2_ID] = {"file": "docs/schemas/x-v2.json", "sha256": "ab"}

    def resolve(sid: str, sha: str):
        return copy.deepcopy(V2_DOC) if (sid, sha) == (V2_ID, "ab") else None

    rows = _union_rows(old, new, resolve)
    assert (f"{PATH}.oneOf[1]", tools.RESPONSE_UNION_MEMBER_ADDED, False) in rows, rows
    assert not any(b for *_, b in rows), rows
    # Without the document its version cannot be read: fail closed.
    assert any(b for *_, b in _union_rows(old, new, None))


def test_a_one_of_widening_an_existing_union_is_additive() -> None:
    old, new = _vdoc(), _vdoc()
    _answer(old, {"oneOf": [copy.deepcopy(V1)]})
    _answer(new, {"oneOf": [copy.deepcopy(V1), copy.deepcopy(V2)]})
    rows = _union_rows(old, new)
    assert rows == {(f"{PATH}.oneOf[1]", tools.RESPONSE_UNION_MEMBER_ADDED, False)}, rows


def test_a_response_union_still_follows_its_old_member() -> None:
    """The old member's text is equal; a definition it references that changed is still seen."""
    old, new = _vdoc(), _vdoc()
    _answer(new, {"oneOf": [copy.deepcopy(V1), copy.deepcopy(V2)]})
    new["$defs"]["V1"]["properties"]["n"] = {"type": "string"}
    assert any(b for *_, b in _union_rows(old, new))


@pytest.mark.parametrize(
    "members",
    [
        [{"$ref": "#/$defs/V2"}, {"$ref": "#/$defs/Read"}],  # old member changed, one added
        [{"$ref": "#/$defs/V2"}, {"$ref": "#/$defs/V3"}],  # old member dropped, versions distinct
        [
            {"$ref": "#/$defs/V1"},
            {"$ref": "#/$defs/V2", "title": "t"},
        ],  # added member not a bare $ref
        [{"$ref": "#/$defs/V2"}],  # replaced, nothing added
        [{"$ref": "#/$defs/V1"}],  # no member added
        [{"$ref": "#/$defs/V1"}, {"$ref": "#/$defs/V1"}],  # F1: duplicate member
        [{"$ref": "#/$defs/V1"}, {}],  # F1: an added member that accepts anything
        [
            {"$ref": "#/$defs/V1"},
            {"$ref": "#/$defs/V1", "title": "t"},
        ],  # F1: the same schema retitled
        [
            {"$ref": "#/$defs/V1"},
            {"$ref": "#/$defs/V1b"},
        ],  # F1: an added member of the SAME version
        [
            {"$ref": "#/$defs/V1"},
            {"$ref": "#/$defs/Pending"},
        ],  # F1: an added member with no version
    ],
    ids=[
        "member-changed",
        "member-dropped-versioned",
        "ref-with-siblings",
        "member-replaced",
        "none-added",
        "duplicate",
        "empty-member",
        "retitled",
        "same-version",
        "no-version",
    ],
)
def test_a_one_of_that_could_match_twice_or_changes_a_member_stays_breaking(members: list) -> None:
    old, new = _vdoc(), _vdoc()
    new["$defs"]["V1b"] = copy.deepcopy(new["$defs"]["V1"])
    _answer(new, {"oneOf": members})
    assert any(b for *_, b in _union_rows(old, new))


def test_a_duplicate_any_of_member_stays_breaking() -> None:
    old, new = _doc(), _doc()
    _answer(new, {"anyOf": [copy.deepcopy(ANSWER), copy.deepcopy(ANSWER)]})
    assert any(b for *_, b in _union_rows(old, new))


def test_a_response_union_that_drops_an_old_member_stays_breaking() -> None:
    old, new = _vdoc(), _vdoc()
    _answer(old, {"anyOf": [copy.deepcopy(V1), copy.deepcopy(V2)]})
    _answer(new, {"anyOf": [copy.deepcopy(V1), {"$ref": "#/$defs/Read"}]})
    assert any(b for *_, b in _union_rows(old, new))


def test_a_union_with_other_keys_beside_it_stays_breaking() -> None:
    old, new = _vdoc(), _vdoc()
    _answer(new, {"type": "object", "oneOf": [copy.deepcopy(V1), copy.deepcopy(V2)]})
    assert any(b for *_, b in _union_rows(old, new))


def test_a_union_widened_outside_a_route_answer_stays_breaking() -> None:
    old, new = _doc(), _doc()
    new["$defs"]["Pending"] = {
        "anyOf": [copy.deepcopy(old["$defs"]["Pending"]), {"type": "string"}]
    }
    assert any(b for *_, b in _union_rows(old, new))


# F1 extension: disjointness by discriminator const (`schema_version` or `kind`); a member that is
# itself a union contributes each branch.
def _branch(**consts: str) -> dict:
    return {"type": "object", "properties": {k: {"const": v} for k, v in consts.items()}}


def _cluster_doc(old_union: list) -> dict:
    doc = _vdoc()
    doc["$defs"].update(
        {
            "CV1": _branch(schema_version="1", kind="mistudio.cluster-definition"),
            "CB1": _branch(kind="mistudio.cluster-bundle"),
            "CV2": _branch(schema_version="2", kind="mistudio.cluster-definition"),
            "CV2x": _branch(schema_version="2", kind="mistudio.cluster-definition"),
            "KA": _branch(kind="k"),
            "KB": _branch(kind="k"),
            "CU1": {"oneOf": old_union},
        }
    )
    _answer(doc, {"$ref": "#/$defs/CU1"})
    return doc


CLUSTER_V1 = [{"$ref": "#/$defs/CV1"}, {"$ref": "#/$defs/CB1"}]


def test_a_cluster_union_gaining_a_v2_of_another_kind_is_additive() -> None:
    old, new = _cluster_doc(CLUSTER_V1), _cluster_doc(CLUSTER_V1)
    _answer(new, {"oneOf": [{"$ref": "#/$defs/CU1"}, {"$ref": "#/$defs/CV2"}]})
    rows = _union_rows(old, new)
    assert rows == {(f"{PATH}.oneOf[1]", tools.RESPONSE_UNION_MEMBER_ADDED, False)}, rows


def test_the_same_kind_and_no_schema_version_stays_breaking() -> None:
    old, new = _cluster_doc(CLUSTER_V1), _cluster_doc(CLUSTER_V1)
    _answer(old, {"$ref": "#/$defs/KA"})
    _answer(new, {"oneOf": [{"$ref": "#/$defs/KA"}, {"$ref": "#/$defs/KB"}]})
    assert any(b for *_, b in _union_rows(old, new))


def test_a_nested_branch_matching_the_new_member_stays_breaking() -> None:
    nested = [{"$ref": "#/$defs/CB1"}, {"$ref": "#/$defs/CV2x"}]
    old, new = _cluster_doc(nested), _cluster_doc(nested)
    _answer(new, {"oneOf": [{"$ref": "#/$defs/CU1"}, {"$ref": "#/$defs/CV2"}]})
    assert any(b for *_, b in _union_rows(old, new))


def test_two_added_members_that_overlap_each_other_stay_breaking() -> None:
    old, new = _vdoc(), _vdoc()
    new["$defs"]["V2b"] = copy.deepcopy(new["$defs"]["V2"])
    _answer(new, {"oneOf": [copy.deepcopy(V1), copy.deepcopy(V2), {"$ref": "#/$defs/V2b"}]})
    assert any(b for *_, b in _union_rows(old, new))


# ── APPROVAL-MARKER-MOVED-TO-NEW-ACTION (operator, Sean McIntyre, 2026-12-25, option A; from miServer 1a00116b) ──
# miForge's save-base route leaves `gpu_start` for a new `base_save` under v1. The marker change is additive only when
# the new action is new, takes over every result member the old action held for the route, and the old action keeps
# them (an approval row filed before still validates). Everything else about a marker change stays breaking.

H = "#/$defs/{}__history"


def _union_form(action: str, *refs: str) -> dict:
    members = [{"$ref": H.format(r)} for r in refs] + [{"type": "null"}]
    return {
        "if": {"properties": {"action": {"const": action}}, "required": ["action"]},
        "then": {"properties": {"result": {"anyOf": members}}},
    }


def _moved_doc(
    marker: str = "gpu_start", forms: list | None = None, batch: list | None = None
) -> dict:
    defs = {
        "Pending": {"type": "object", "properties": {"approval_id": {"type": "string"}}},
        "Saved": {"type": "object", "properties": {"id": {"type": "string"}}},
        "Saved__history": {"type": "object", "properties": {"id": {"type": "string"}}},
        "Run__history": {"type": "object", "properties": {"run": {"type": "string"}}},
        "PendingOrSaved": {"anyOf": [{"$ref": "#/$defs/Pending"}, {"$ref": "#/$defs/Saved"}]},
        "Read": {
            "type": "object",
            "properties": {"action": {"type": "string"}, "result": {}},
            "allOf": forms if forms is not None else [_union_form("gpu_start", "Saved", "Run")],
        },
    }
    if batch is not None:
        defs["Batch"] = {
            "type": "object",
            "properties": {"action": {"type": "string"}},
            "allOf": batch,
        }
    return {
        "responses": {
            "POST /save": {"202": {"$ref": "#/$defs/PendingOrSaved"}, "x-approval-action": marker}
        },
        "excluded": {},
        "$defs": defs,
    }


TAKEN_OVER = [_union_form("gpu_start", "Saved", "Run"), _union_form("base_save", "Saved")]
MARKER_PATH = "responses.POST /save.x-approval-action"


def test_a_marker_moved_to_a_new_action_that_takes_over_the_routes_result_is_additive():
    old, new = _moved_doc(), _moved_doc("base_save", TAKEN_OVER)
    rows = _rows(old, new)
    assert (MARKER_PATH, tools.MARKER_MOVED_TO_NEW_ACTION, False) in rows
    assert ("$defs.Read.allOf[1]", "conditional form added", False) in rows
    assert not tools.breaking(tools.classify(old, new))


def test_the_row_holds_across_every_approval_definition():
    old = _moved_doc(batch=[_union_form("gpu_start", "Saved", "Run")])
    assert not tools.breaking(
        tools.classify(old, _moved_doc("base_save", TAKEN_OVER, batch=list(TAKEN_OVER)))
    )
    # One definition (the batch answer) left without the takeover: breaking.
    half = _moved_doc("base_save", TAKEN_OVER, batch=[_union_form("gpu_start", "Saved", "Run")])
    assert (MARKER_PATH, "unlisted change", True) in _rows(old, half)


def test_a_marker_moved_to_an_action_the_old_document_named_is_breaking():
    existing = [_union_form("gpu_start", "Saved", "Run"), _union_form("delete", "Run")]
    old = _moved_doc(forms=existing)
    new = _moved_doc(
        "delete", [_union_form("gpu_start", "Saved", "Run"), _union_form("delete", "Run", "Saved")]
    )
    assert (MARKER_PATH, "unlisted change", True) in _rows(old, new)


def test_a_marker_moved_without_the_result_takeover_is_breaking():
    new = _moved_doc(
        "base_save", [_union_form("gpu_start", "Saved", "Run"), _union_form("base_save", "Run")]
    )
    assert (MARKER_PATH, "unlisted change", True) in _rows(_moved_doc(), new)
    bare = _moved_doc("base_save", [_union_form("gpu_start", "Saved", "Run")])
    assert (MARKER_PATH, "unlisted change", True) in _rows(_moved_doc(), bare)


def test_the_old_action_losing_the_routes_member_is_breaking():
    new = _moved_doc(
        "base_save", [_union_form("gpu_start", "Run"), _union_form("base_save", "Saved")]
    )
    rows = _rows(_moved_doc(), new)
    assert (MARKER_PATH, "unlisted change", True) in rows
    assert tools.breaking(tools.classify(_moved_doc(), new))


def test_a_marker_moved_when_the_old_action_held_nothing_for_the_route_is_breaking():
    old = _moved_doc(forms=[_union_form("gpu_start", "Run")])
    new = _moved_doc(
        "base_save", [_union_form("gpu_start", "Run"), _union_form("base_save", "Run")]
    )
    assert (MARKER_PATH, "unlisted change", True) in _rows(old, new)


def test_a_marker_removed_stays_breaking_even_beside_a_new_form():
    new = _moved_doc("base_save", TAKEN_OVER)
    del new["responses"]["POST /save"]["x-approval-action"]
    assert (MARKER_PATH, "unlisted change", True) in _rows(_moved_doc(), new)
