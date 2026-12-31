"""Answer models of the rule-signal routes (feature 023 P3, ``api/v1/endpoints/rules.py``).

Documented only (DW3): each route declares its model in ``responses`` with ``response_model=None``,
so nothing here changes what a route serves. Every field is always sent unless it is marked
``may_be_absent()`` (DW4). Maps whose keys come from data (signal ids, expression names, output
columns, veto ids, tool arguments, error details) are ``dict[str, X]``; every fixed-key object is a
model. The rule set itself is the published document ``midataworks.rule-set/v1`` (DT4).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..rules.rule_set import USES
from .answers_common import NextStep, external_ref, literal_of, may_be_absent

#: ``$id`` of ``docs/schemas/midataworks-rule-set-v1.json``.
RULE_SET_DOCUMENT_ID = (
    "https://raw.githubusercontent.com/hitsainet/miDataworks/main/docs/schemas/"
    "midataworks-rule-set-v1.json"
)

#: ``CaseSource.kind`` (``rules/rule_set.py:343``) and the cases file's ``source`` definition.
CASE_SOURCE_KINDS = (
    "published_test_value",
    "published_reference_value",
    "unissuable",
    "constructed",
)


# --- shared pieces ------------------------------------------------------------------------------


#: One ``{tool, args, why}`` step: the shared model (``answers_common.NextStep``).
RulesNextStep = NextStep


class RuleSetVersionRef(BaseModel):
    """``{name, version, sha256}`` of a stored version: ``rule_set_service.py:996,1018``."""

    name: str
    version: int
    sha256: str


class RuleSetDifferenceItem(BaseModel):
    """One JSON Pointer difference: ``rules/difference.py:78`` ``difference``."""

    op: Literal["add", "remove", "replace"]
    path: str
    #: Any: the old and new values are whatever the two documents hold at ``path``.
    old: Any = may_be_absent(description="The value in a; absent on an add.")
    new: Any = may_be_absent(description="The value in b; absent on a remove.")


class RuleSetMatch(BaseModel):
    """D53's ``match``: ``rules/rule_set.py:636`` ``match_of`` and ``rule_set_service.py:595``."""

    source: Literal["explicit", "inferred", "unparsed"]
    version: int | None
    any_of: list[str] | None
    flags: list[str]
    note: str = may_be_absent(description="Sent when the match is inferred or unparsed.")


class RuleCaseTextInput(BaseModel):
    """A case's ``{text}`` input (``rules/rule_set.py:323``; the cases file's ``input``)."""

    text: str


class RuleCaseValueInput(BaseModel):
    """A case's ``{value, before?, after?}`` input (``rules/rule_set.py:327``)."""

    value: str
    before: str = may_be_absent(description="Absent when the case states none.")
    after: str = may_be_absent(description="Absent when the case states none.")


class RuleCaseSource(BaseModel):
    """A case's ``source`` (``rules/rule_set.py:342``; the cases file's ``source``)."""

    kind: literal_of(CASE_SOURCE_KINDS)  # type: ignore[valid-type]
    citation: str | None = may_be_absent()
    retrieved: str | None = may_be_absent(description="An ISO date.")


class RuleSetCaseExpect(BaseModel):
    """A rule-set case's ``expect`` (``rules/rule_set.py:336``)."""

    #: Keyed by output column.
    outputs: dict[str, bool | int | str | None]
    vetoed: bool
    #: Keyed by expression name; each span is ``[start, end]``.
    spans: dict[str, list[list[int]]] | None = may_be_absent()


class RuleSetCase(BaseModel):
    """One embedded case of a stored document (``rules/rule_set.py:348``), as stored."""

    id: str
    input: RuleCaseTextInput | RuleCaseValueInput
    expect: RuleSetCaseExpect
    source: RuleCaseSource
    note: str


class RuleSignalVerdict(BaseModel):
    """One signal's verdict on a text: ``rules/compose.py:560`` and ``:676-689``."""

    fired: bool | None
    spans: list[list[int]] | None
    substrings: list[str] = may_be_absent(description="Absent for a code-rule signal.")
    #: Any: a candidate's outputs are what its validator declares (string or bool today).
    outputs: list[dict[str, Any]] = may_be_absent(description="Absent for a code-rule signal.")
    count: int | None = may_be_absent(description="Sent for a code-rule signal only.")
    reason: str = may_be_absent(description="Sent when a code rule failed on the text.")


class RuleExpressionVerdict(BaseModel):
    """One expression's verdict: ``rules/compose.py:574`` and ``:690-697``."""

    fired: bool | None
    spans: list[list[int]] | None
    count: int | None = may_be_absent(description="Sent when the expression names a code rule.")


class RuleDecidingSignal(BaseModel):
    """What decided a ``field`` output: ``rules/compose.py:654,725``."""

    signal: str
    field: str
    vetoes: list[str]


class RuleDecidingExpression(BaseModel):
    """What decided an expression output: ``rules/compose.py:659,740``."""

    expression: str
    fired: bool | None
    vetoes: list[str]


class RuleSetCaseActual(BaseModel):
    """A case's ``actual``: ``rule_set_service.py:335``."""

    #: Keyed by output column; Any: an output is a bool, count, text or span list by its kind.
    outputs: dict[str, Any]
    vetoed: bool


class RuleSetFailingCase(BaseModel):
    """One failing case's report: ``rule_set_service.py:321`` ``case_report``."""

    case: str
    passed: bool
    mismatches: list[str]
    expected: RuleSetCaseExpect
    actual: RuleSetCaseActual
    #: Keyed by signal id.
    signals: dict[str, RuleSignalVerdict]
    #: Keyed by output column.
    deciding: dict[str, RuleDecidingSignal | RuleDecidingExpression]


class RuleSetProblem(BaseModel):
    """One collected refusal: ``services/rules/errors.py:31`` ``problem``."""

    code: str
    message: str
    #: The refusal's free-form details (as ``error.details``), with ``next`` where an agent acts.
    details: dict[str, Any]


class RuleSetLastValidation(BaseModel):
    """``last_validation``: ``rule_set_service.py:793``."""

    source: Literal["save"]
    at: str | None
    passed: bool
    cases: int


class RuleSetCounts(BaseModel):
    """``counts`` of a listed rule set: ``rule_set_service.py:789``."""

    signals: int
    outputs: int
    vetoes: int
    cases: int


class RuleSetUsedBy(BaseModel):
    """One build that ran the version: ``rule_set_service.py:848`` ``used_by``."""

    version_id: str
    dataset_id: str
    number: int
    step_index: int
    use: literal_of(USES)  # type: ignore[valid-type]


# --- route answers ------------------------------------------------------------------------------


class RuleSetSavedAnswer(BaseModel):
    """``POST /rule-sets`` 201: ``rule_set_service.py:614`` ``saved_out``."""

    name: str
    version: int
    sha256: str
    behaviour_key: str
    created: bool
    match: RuleSetMatch
    next: RulesNextStep
    next_steps: list[RulesNextStep]


class RuleSetCloneAnswer(RuleSetSavedAnswer):
    """``POST /rule-sets/{name}/clone`` 201: ``saved_out`` plus ``rule_set_service.py:997-999``."""

    cloned_from: RuleSetVersionRef
    difference: list[RuleSetDifferenceItem]


class RuleSetValidateAnswer(BaseModel):
    """``POST /rule-sets/validate``: ``rule_set_service.py:677`` ``validate``."""

    valid: bool
    sha256: str | None
    problems: list[RuleSetProblem]
    failing_cases: list[RuleSetFailingCase]
    cases_run: int
    match: RuleSetMatch | None
    next: RulesNextStep
    next_steps: list[RulesNextStep]


class RuleSetPreviewAnswer(BaseModel):
    """``POST /rule-sets/preview``: ``rule_set_service.py:707`` ``preview``."""

    sha256: str
    spans_unit: Literal["code_points"]
    #: Keyed by signal id.
    signals: dict[str, RuleSignalVerdict]
    #: Keyed by expression name.
    expressions: dict[str, RuleExpressionVerdict]
    vetoed: bool
    #: Keyed by veto id: how many candidates it removed.
    vetoes: dict[str, int]
    #: Keyed by output column; Any: an output is a bool, count, text or span list by its kind.
    outputs: dict[str, Any]
    #: Keyed by output column.
    deciding: dict[str, RuleDecidingSignal | RuleDecidingExpression]
    next: RulesNextStep
    next_steps: list[RulesNextStep]


class RuleSetDifferenceAnswer(BaseModel):
    """``GET /rule-sets/difference``: ``rule_set_service.py:1015`` ``difference_of``."""

    a: RuleSetVersionRef
    b: RuleSetVersionRef
    difference: list[RuleSetDifferenceItem]


class RuleSetListItem(BaseModel):
    """One listed rule set: ``rule_set_service.py:833-843``."""

    name: str
    behaviour_key: str
    version: int | None
    sha256: str | None
    counts: RuleSetCounts
    last_validation: RuleSetLastValidation | None
    archived: bool


class RuleSetListAnswer(BaseModel):
    """``GET /rule-sets``: ``rule_set_service.py:803`` ``list_rule_sets``."""

    items: list[RuleSetListItem]
    page: int
    limit: int
    total: int


class RuleSetDetailAnswer(BaseModel):
    """``GET /rule-sets/{name}``: ``rule_set_service.py:871`` ``get``."""

    name: str
    version: int
    behaviour_key: str
    sha256: str
    document: dict[str, Any] = external_ref(
        RULE_SET_DOCUMENT_ID, description="The stored document as saved (midataworks.rule-set/v1)."
    )
    match: RuleSetMatch
    cases: list[RuleSetCase]
    last_validation: RuleSetLastValidation
    superseded_by: int | None
    archived: bool
    created_by: str
    created_by_origin: str
    created_at: str | None
    used_by: list[RuleSetUsedBy]
    next: RulesNextStep
    next_steps: list[RulesNextStep]


class RuleSetArchiveAnswer(BaseModel):
    """``POST /rule-sets/{name}/archive`` and ``/unarchive``: ``endpoints/rules.py:199``."""

    name: str
    behaviour_key: str
    archived: bool
    archived_at: str | None
    next: RulesNextStep
    next_steps: list[RulesNextStep]


# --- validators ---------------------------------------------------------------------------------


class ValidatorOutputDecl(BaseModel):
    """One declared output: ``rules/validators/__init__.py:59``."""

    name: str
    type: str


class ValidatorMaskShape(BaseModel):
    """``mask_shape``: ``rules/validators/__init__.py:64-74``."""

    lengths: list[int]
    layouts: list[list[int]]
    delimiters: str
    keep_leading: int
    keep_trailing: int


class ValidatorCandidateExpect(BaseModel):
    """One expected scan candidate (the cases file's ``validator_case.expect.candidates``)."""

    start: int
    end: int
    valid: bool
    reason: str
    tier: str = may_be_absent()


class ValidatorVerdictExpect(BaseModel):
    """A value case's ``expect`` (the cases file's ``validator_case.expect``, first form)."""

    valid: bool
    reason: str
    #: Keyed by the validator's declared output names (string or bool outputs).
    outputs: dict[str, str | bool] = may_be_absent()


class ValidatorScanExpect(BaseModel):
    """A scan case's ``expect`` (the cases file's ``validator_case.expect``, second form)."""

    candidates: list[ValidatorCandidateExpect]


class ValidatorCase(BaseModel):
    """One validator case of ``rule-signal-cases-v1.json`` (``validator_case``)."""

    id: str
    input: RuleCaseValueInput | RuleCaseTextInput
    expect: ValidatorVerdictExpect | ValidatorScanExpect
    source: RuleCaseSource
    note: str
    #: The validator's params for this case, keyed by its params_schema's property names.
    params: dict[str, Any] = may_be_absent()


class ValidatorSummaryAnswer(BaseModel):
    """One validator version: ``endpoints/rules.py:39`` ``_summary`` over ``declaration``."""

    id: str
    version: int
    ref: str
    description: str
    #: A JSON Schema document (its keywords and properties are the validator's own).
    params_schema: dict[str, Any]
    reasons: list[str]
    outputs: list[ValidatorOutputDecl]
    algorithms: list[str]
    institution_identifier: bool
    value_bearing: bool
    issuance_rule: str | None
    mask_shape: ValidatorMaskShape | None
    superseded_by: int | None
    valid_path: str | None
    case_count: int


class ValidatorListAnswer(BaseModel):
    """``GET /validators``: ``endpoints/rules.py:48``."""

    items: list[ValidatorSummaryAnswer]
    page: int
    limit: int
    total: int


class ValidatorDetailAnswer(ValidatorSummaryAnswer):
    """``GET /validators/{id}/versions/{version}``: ``endpoints/rules.py:60``."""

    cases: list[ValidatorCase] = Field(description="Its cases from the contract file.")
