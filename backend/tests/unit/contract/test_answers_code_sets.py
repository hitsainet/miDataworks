"""The evidence for every code set miDataworks' answer contract publishes (train CL; revision 3).

The operator's decision CLASSIFIER-EVIDENCE-ROW (2026-11-29): a free field may gain an ``enum``
inside v1 (the ``code set introduced`` row of miServer's FR-044.16, which FR-023.19 copies) only
when a test in the producer proves the set is what its own code can send, and that test fails when
the code's set grows without the contract. This is that test. Revision 3 types the D-3 inventory
(``0xcc/reviews/train_d3_2026-11-29.md`` section 3) from three registry entries in
``src/schemas/answers_code_sets.py``:

- ``src.models.source_enums.TokenTier``: a source's ``token_tier`` (the column's CHECK);
- ``src.services.behaviour.journey.StepKey``: a journey ``step`` (a ``Literal`` MyPy holds every
  ``JOURNEY`` key to);
- ``src.services.publishing.checks.Outcome``: a publish check item's ``outcome``.

The version manifest is not typed: it is an ``excluded`` attachment, and moving it to ``responses``
is a breaking row the decision does not cover (an open question in the train record).
"""

from __future__ import annotations

import copy
import json
import re
import typing
from typing import Any

import pytest
import sqlalchemy as sa

from src.schemas import answers_code_sets as sets
from src.schemas import answers_contract
from src.schemas import contract_tools as tools
from tests.support.rev16_role_exemption import EXEMPT_PATHS, without_rev16_exemption

TOKEN = "src.models.source_enums.TokenTier"
STEP = "src.services.behaviour.journey.StepKey"
OUTCOME = "src.services.publishing.checks.Outcome"
APPROVAL_ID = "src.services.approval_service.APPROVAL_ID_PATTERN"
#: ROLE-SET-WIDENING (operator, 2026-12-13): the WSP role, a ROLE code set (``x-role-code-set``).
WSP_ROLE = "src.schemas.dataset_version.WspRole"
GATE_VERDICT = "src.services.calibration.verdict.CalibrationGateVerdict"
#: Revision 4 (the operator's answer to train CL's question 6): the approval id's ``pattern``. The
#: first four are row ids; the rest are references whose column is a foreign key to
#: ``dw_approvals.id`` (``FK_COLUMNS``).
ID_DECLARED = {
    f"$defs.{node}": APPROVAL_ID
    for node in (
        "ApprovalObject.properties.id",
        "ApprovalOut.properties.id",
        "ApprovalPending.properties.approval_id",
        "ApproveBatchItem.properties.approval_id",
        "CodeRuleApprovalRow.properties.approval_id.anyOf[0]",
        "TargetOut.properties.approval_id.anyOf[0]",
        "DetectorSendAnswer.properties.approval_id.anyOf[0]",
        "DetectorSendSummary.properties.approval_id.anyOf[0]",
        "SendSummaryInSet.properties.approval_id.anyOf[0]",
        "ReproductionLinkAnswer.properties.approval_id.anyOf[0]",
        "AnnotationOut.properties.approval_id.anyOf[0]",
        "PublishOut.properties.approval_id.anyOf[0]",
    )
}
#: The tables behind the reference nodes: each ``approval_id`` must be a foreign key to the
#: approvals table, so it can hold only an id ``new_approval_id`` minted.
FK_COLUMNS = (
    "dw_code_rule_approvals",
    "dw_calibration_targets",
    "dw_detector_sends",
    "dw_reproduction_links",
    "dw_source_annotations",
    "dw_publishes",
)
#: The declared nodes, exactly (the wiring: which node, which entry, and how many).
DECLARED = {
    "$defs.SourceSummary.properties.token_tier.anyOf[0]": TOKEN,
    "$defs.SourceOut.properties.token_tier.anyOf[0]": TOKEN,
    "$defs.BehaviourJourneyStep.properties.step": STEP,
    "$defs.BehaviourNextStep.properties.step": STEP,
    "$defs.CheckRunOut.properties.results.anyOf[0].items.properties.outcome": OUTCOME,
    "$defs.WspMarkOut.properties.role": WSP_ROLE,
    "$defs.WspPartitionOut.properties.role": WSP_ROLE,
    # rev 20 (027 FR-027.10): the calibration gate's verdict
    "$defs.CalibrationGateStatus.properties.verdict": GATE_VERDICT,
}
EXPECTED = {
    TOKEN: ["per_import", "stored", "none"],
    STEP: [
        "resolve",
        "rule_set",
        "templates",
        "recipe",
        "plan",
        "generation",
        "build",
        "second_opinion",
        "agreement",
        "review",
        "sets",
        "check",
        "send",
    ],
    OUTCOME: ["green", "note", "amber", "refused"],
    APPROVAL_ID: [r"^apr_[0-9a-f]{24}$"],
    WSP_ROLE: [
        "wsp_practice",
        "wsp_heldout",
        "wsp_validation",
        "wsp_calibration",
        "wsp_hidden_regression",
    ],
    GATE_VERDICT: ["passes", "fails", "not_computed"],
}
#: Revision 2's file sha256 (D-3, ``9b086d94``): what the consumers vendor.
REVISION_2_SHA256 = "6941c28f4bcb8eb9bba5e092fa464be85a9963fea4fba5a2292a85f54f56df63"


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def _declared(doc: Any, path: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(doc, dict):
        if tools.CODE_SET in doc:
            out[path] = doc[tools.CODE_SET]
        for key, sub in doc.items():
            out.update(_declared(sub, f"{path}.{key}" if path else key))
    elif isinstance(doc, list):
        for i, item in enumerate(doc):
            out.update(_declared(item, f"{path}[{i}]"))
    return out


def _node(doc: dict[str, Any], path: str) -> dict[str, Any]:
    node: Any = doc
    for part in path.split("."):
        name, _, index = part.partition("[")
        node = node[name]
        if index:
            node = node[int(index.rstrip("]"))]
    assert isinstance(node, dict)
    return node


def test_the_committed_contract_proves_every_declaration_against_the_live_authorities(
    committed: dict[str, Any],
) -> None:
    assert tools.code_set_problems(committed, sets.live_registry()) == []


def test_the_declarations_are_revision_3s_sets_and_revision_4s_ids(
    committed: dict[str, Any],
) -> None:
    assert _declared(committed) == {**DECLARED, **ID_DECLARED}
    for path, name in DECLARED.items():
        assert sorted(_node(committed, path)["enum"]) == sorted(EXPECTED[name]), path
    for path in ID_DECLARED:
        assert _node(committed, path)["pattern"] == EXPECTED[APPROVAL_ID][0], path


def test_every_minted_approval_id_matches_the_published_pattern() -> None:
    from src.services import approval_service

    pattern = approval_service.APPROVAL_ID_PATTERN
    assert all(re.fullmatch(pattern, approval_service.new_approval_id()) for _ in range(200))


def test_each_reference_column_is_a_foreign_key_to_the_approvals(migrated_database: None) -> None:
    """In the declared metadata and in the migrated database."""
    from src.core.database import Base, get_sync_engine

    inspector = sa.inspect(get_sync_engine())
    for table in FK_COLUMNS:
        declared = Base.metadata.tables[table].c.approval_id.foreign_keys
        assert {fk.target_fullname for fk in declared} == {"dw_approvals.id"}, table
        live = [
            fk
            for fk in inspector.get_foreign_keys(table)
            if fk["constrained_columns"] == ["approval_id"]
        ]
        assert [(fk["referred_table"], fk["referred_columns"]) for fk in live] == [
            ("dw_approvals", ["id"])
        ], table


def test_a_minting_format_that_changes_is_red(
    committed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import approval_service

    monkeypatch.setattr(approval_service, "new_approval_id", lambda: "apr_" + "0" * 32)
    sets._SETS.clear()
    try:
        found = tools.code_set_problems(committed, sets.live_registry())
    finally:
        sets._SETS.clear()
    assert len(found) == len(ID_DECLARED), found


def test_each_entry_renders_what_its_authority_reads() -> None:
    assert set(sets.code_sets()) == set(EXPECTED)
    for name, entry in sets.code_sets().items():
        assert entry.authority in sets.AUTHORITIES, name
        assert sets.registry()[name] == entry.constraint()
        assert (
            frozenset(entry.values) == entry.read()
        ), f"{name}: the rendered set is not the code's"
        assert sorted(entry.values) == sorted(EXPECTED[name]), name


def test_every_step_key_is_one_journey_uses() -> None:
    """``StepKey`` is the authority (MyPy holds each ``Step(key=...)`` to it); it lists no key
    ``JOURNEY`` lacks, so the published set is exactly what ``walk`` can send."""
    from src.services.behaviour.journey import JOURNEY, StepKey

    keys = [s.key for s in JOURNEY]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(typing.get_args(StepKey))


def test_the_token_tier_check_allows_exactly_the_published_set() -> None:
    """The column's CHECK (``token_tier IS NULL OR token_tier IN (...)``), in the declared
    metadata, names the same values the contract publishes."""
    from src.models.source import Source

    table: sa.Table = Source.__table__  # type: ignore[assignment]
    found = [
        str(c.sqltext)
        for c in table.constraints
        if isinstance(c, sa.CheckConstraint) and str(c.name).endswith("token_tier_valid")
    ]
    assert len(found) == 1, found
    assert set(re.findall(r"'([^']*)'", found[0])) == set(EXPECTED[TOKEN])


def test_the_migrated_database_allows_exactly_the_published_token_tiers(
    migrated_database: None,
) -> None:
    from src.core.database import get_sync_engine

    checks = sa.inspect(get_sync_engine()).get_check_constraints("dw_sources")
    found = [c for c in checks if str(c.get("name") or "").endswith("token_tier_valid")]
    assert len(found) == 1, checks
    assert set(re.findall(r"'([^']*)'", found[0]["sqltext"])) == set(EXPECTED[TOKEN])


def _stripped(doc: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    for path in _declared(out):
        node = _node(out, path)
        for key in (*tools.CONSTRAINTS, tools.CODE_SET):
            node.pop(key, None)
    return out


def test_revision_4_is_additive_over_revision_2(committed: dict[str, Any]) -> None:
    """The real revision 2, from this repository's history (a mirror copy has none: a loud skip)."""
    rel = "docs/schemas/" + answers_contract.CONTRACT_PATH.name
    resolve = tools.git_resolver(answers_contract.CONTRACT_PATH.parents[2], {"r2": rel})
    old = resolve("r2", REVISION_2_SHA256)
    if old is None:
        pytest.skip("revision 2's bytes are not in this checkout's history (a mirror copy)")
    assert old["revision"] == 2
    # Since revision 10 the external dataset-version file differs from revision 2's: read both, as the writer
    # does, with the writer's proven own schemas (ENH016-DW-ANS1).
    changes = tools.classify(
        answers_contract.body_of(old),
        answers_contract.body_of(committed),
        answers_contract.resolver(old, committed),
        answers_contract.own_schemas(),
    )
    # rev 16 introduced the role code-set marker and its first widening together under the one-sided rule
    # (operator decision 2026-12-13); every later revision is held to the both-sides rule. 2 -> now crosses 15 -> 16.
    breaking = without_rev16_exemption(
        tools.breaking(changes), old["revision"], committed["revision"]
    )
    # rev 20: the operator-approved paired_rater widening (2026-12-18), exactly that value
    breaking = answers_contract.without_approved_widenings(
        breaking,
        answers_contract.body_of(old),
        answers_contract.body_of(committed),
        old["revision"],
        committed["revision"],
    )
    assert breaking == [], breaking
    # The WSP role already had its enum at revision 2 without the marker: an ordinary widening, exempted above.
    roles = sorted(f"{p}.enum" for p, n in DECLARED.items() if n == WSP_ROLE)
    assert set(roles) == EXEMPT_PATHS
    assert sorted(c.path for c in changes if c.row == "code set introduced") == sorted(
        [f"{p}.enum" for p, n in DECLARED.items() if n != WSP_ROLE]
        + [f"{p}.pattern" for p in ID_DECLARED]
    )
    # ... and rev 20's operator-approved paired_rater widening (2026-12-18)
    paired = sorted(p for w in answers_contract.APPROVED_WIDENINGS for p in w.paths)
    assert sorted(c.path for c in changes if c.row == "enum widened") == sorted(roles + paired)


def test_without_the_declarations_revision_3_would_be_breaking(committed: dict[str, Any]) -> None:
    undeclared = copy.deepcopy(committed)
    for path in {**DECLARED, **ID_DECLARED}:
        _node(undeclared, path).pop(tools.CODE_SET)
    bad = tools.breaking(tools.classify(_stripped(committed), undeclared))
    assert {c.row for c in bad} == {tools.INTRODUCED}
    assert sorted(c.path for c in bad) == sorted(
        [f"{p}.enum" for p in DECLARED] + [f"{p}.pattern" for p in ID_DECLARED]
    )


def test_the_code_set_growing_without_the_contract_is_red(
    committed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drift: an authority gains a value the committed contract does not list."""
    real = sets.enum_values
    monkeypatch.setattr(sets, "enum_values", lambda kind: real(kind) | {"grown"})
    found = tools.code_set_problems(committed, sets.live_registry())
    assert len(found) == 3 and all("is not the code's set" in f for f in found), found


def test_the_writer_refuses_an_unproven_declaration(tmp_path: Any) -> None:
    path = tmp_path / answers_contract.CONTRACT_PATH.name
    body = answers_contract.answers_contract()
    with pytest.raises(answers_contract.UnprovenCodeSet, match="names no registry entry"):
        answers_contract.write(body, path, code_sets={})
    short = {n: {"enum": v[:-1]} for n, v in EXPECTED.items()}
    with pytest.raises(answers_contract.UnprovenCodeSet, match="is not the code's set"):
        answers_contract.write(body, path, code_sets=short)
    assert not path.exists()


def test_the_writer_checks_the_live_registry_by_default(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / answers_contract.CONTRACT_PATH.name
    assert answers_contract.write(None, path)["revision"] == 1
    path.unlink()
    monkeypatch.setattr(sets, "registry", lambda s=None: {})
    with pytest.raises(answers_contract.UnprovenCodeSet):
        answers_contract.write(None, path)


# -- the mechanism's readers, on planted tables ---------------------------------------------------


def _table(*values: str) -> sa.Table:
    listed = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return sa.Table(
        "t",
        sa.MetaData(),
        sa.Column("status", sa.String),
        sa.CheckConstraint(f"status IN ({listed})", name="status_known"),
    )


def test_the_authority_readers() -> None:
    assert sets.literal_values(typing.Literal["a", "b"]) == {"a", "b"}
    assert sets.literal_values(typing.Optional[typing.Literal["a"]]) == {"a"}  # noqa: UP045
    assert sets.check_values(_table("a", "it's"), "status_known", "status") == {"a", "it's"}
    with pytest.raises(KeyError):
        sets.check_values(_table("a"), "other", "status")
    with pytest.raises(ValueError, match="is not"):
        sets.check_values(_table("a"), "status_known", "kind")
