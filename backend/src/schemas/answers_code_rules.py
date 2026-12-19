"""The answers of feature 018's code-rule routes (``api/v1/endpoints/code_rules.py``) and of
``GET /runner/contract`` (``endpoints/runner.py``), documented only (023 FTASKS 4.5 and 4.8; DW3:
nothing here is enforced at run time).

Each model describes the dict a route or the service behind it builds today; the docstrings name
where. A stored code rule's ``document`` is the published runner contract's document
(``external_ref``); its cases are stored as the contract's ``CodeRuleCase`` dumped with
``exclude_none`` (``services/code_rules/store.py:35``), so their optional fields may be absent.
The runner view is MODELLED here field by field (023 DT4): it is this deployment's view of the
contract, not the contract document.
"""

from __future__ import annotations

from typing import Annotated, Any, get_args

from pydantic import BaseModel, Field

from ..models.code_rule import APPROVAL_ACTIONS as CODE_RULE_APPROVAL_ACTIONS
from ..models.enums import ActorOrigin, values
from ..runner_contract.document import (
    CONTRACT_ID,
    CaseCount,
    CaseReason,
    CaseSource,
    LimitsFloorStatus,
)
from ..runner_contract.reasons import REASONS
from ..services.code_rules.approvals import State
from .answers_code_sets import code_set
from .answers_common import external_ref, literal_of, may_be_absent
from .answers_misc import ToolNextStep

#: The contract model's own closed set (``runner_contract/document.py:108``).
CASE_SOURCE_KINDS: tuple[str, ...] = get_args(CaseSource.model_fields["kind"].annotation)

# --- shared pieces --------------------------------------------------------------------------


class CodeRuleLimits(BaseModel):
    """The seven request limits in force (``services/code_rules/limits.py:41`` ``in_force``)."""

    call_fuel: int
    load_fuel: int
    prelude_fuel: int
    memory_bytes: int
    input_code_points: int
    output_bytes: int
    wall_ms: int


class CodeRuleDiagnostic(BaseModel):
    """The bounded diagnostic a dry run carries (``runner/server.py:195``)."""

    exception_type: str
    line: int | None
    message: str


class CodeRuleFuelUsed(BaseModel):
    """Fuel used per phase on a dry run (``runner/host.py:152``)."""

    prelude: int
    load: int
    call: int


class CodeRuleRunResult(BaseModel):
    """One call's result: a count or a reason (``runner/server.py:185`` ``_result``); a dry run
    adds the diagnostic (when there is one) and the fuel used; a stored outcome keeps only
    ``count`` or ``reason`` (``services/code_rules/cases.py:35``)."""

    count: int = may_be_absent(description="The count, when the call produced one.")
    reason: literal_of(REASONS) = may_be_absent(  # type: ignore[valid-type]
        description="Why the call produced no count."
    )
    diagnostic: CodeRuleDiagnostic = may_be_absent(
        description="A dry run only, when the code raised or was refused."
    )
    fuel_used: CodeRuleFuelUsed = may_be_absent(description="A dry run only.")


class CodeRuleCaseVerdict(BaseModel):
    """One case's verdict (``services/code_rules/cases.py:53`` ``CaseVerdict.out``)."""

    id: str
    function: str
    expected: CaseCount | CaseReason
    result: CodeRuleRunResult
    passed: bool


class CodeRuleCaseSource(BaseModel):
    """A stored case's source (the runner contract's ``CaseSource``, dumped without nulls)."""

    kind: literal_of(CASE_SOURCE_KINDS)  # type: ignore[valid-type]
    citation: str = may_be_absent()
    retrieved: str = may_be_absent(description="YYYY-MM-DD.")
    source_version_id: str = may_be_absent()


class CodeRuleStoredCase(BaseModel):
    """A stored case (``services/code_rules/store.py:35``: the contract's ``CodeRuleCase`` dumped
    with ``exclude_none``)."""

    id: str
    function: str
    #: The case's parameters: keys are the document's own ``params_schema`` properties.
    params: dict[str, Any]
    text: str
    expect: CaseCount | CaseReason
    source: CodeRuleCaseSource


class CodeRuleContractRun(BaseModel):
    """The latest contract run of a hash (``services/code_rules/contract_runs.py:31`` ``out``)."""

    contract_version: str
    bundle_digest: str
    passed: bool
    failing_case: str | None
    reason: str | None
    run_at: str | None


class CodeRuleApprovalRow(BaseModel):
    """One operator decision on a hash (``services/code_rules/approvals.py:50`` ``history``)."""

    id: int
    action: literal_of(CODE_RULE_APPROVAL_ACTIONS)  # type: ignore[valid-type]
    reason: str
    changed_by: str
    approval_id: (
        Annotated[str, code_set("src.services.approval_service.APPROVAL_ID_PATTERN")] | None
    )
    created_at: str | None


class CodeRuleApprovalSummary(BaseModel):
    """A hash's approval (``services/code_rules/views.py:136`` ``approval_summary``): the state now,
    the agent saves waiting for the operator, the latest ten decisions and how many there are."""

    state: State
    pending_approvals: list[str] = Field(description="dw_approvals ids of waiting agent saves.")
    history: list[CodeRuleApprovalRow]
    history_rows: int


# --- POST /code-rules/test ------------------------------------------------------------------


class CodeRuleTextResult(BaseModel):
    """One of the caller's texts on a dry run (``services/code_rules/dry_run.py:128``)."""

    index: int
    #: One result per function run: keys are the document's own function names.
    results: dict[str, CodeRuleRunResult]


class CodeRuleDryRunAnswer(BaseModel):
    """``POST /code-rules/test`` (``services/code_rules/dry_run.py:146`` ``run``)."""

    code_sha256: str
    contract_version: str | None
    bundle_digest: str | None
    limits: CodeRuleLimits
    cases: list[CodeRuleCaseVerdict]
    all_cases_passed: bool
    texts: list[CodeRuleTextResult]
    runner_capacity_exhausted: bool
    next: ToolNextStep
    next_steps: list[ToolNextStep]


# --- POST /code-rules -----------------------------------------------------------------------


class CodeRuleSaveAnswer(BaseModel):
    """``POST /code-rules``, the save itself (``endpoints/code_rules.py:139``); the pending
    approval an agent's save may get instead is the gate's (FTASKS 5.1)."""

    id: str
    name: str
    version: int
    behaviour_key: str
    code_sha256: str
    created: bool
    approval_state: State
    case_results: list[CodeRuleCaseVerdict]
    next: ToolNextStep
    next_steps: list[ToolNextStep]


# --- approvals -------------------------------------------------------------------------------


class CodeRuleApprovalListAnswer(CodeRuleApprovalSummary):
    """``GET /code-rules/approvals`` (``endpoints/code_rules.py:165``): the summary with the
    hash's FULL history in ``history``."""

    code_sha256: str


class CodeRuleDecisionAnswer(BaseModel):
    """``POST /code-rules/approvals/{sha}/revoke`` and ``/approve`` (``endpoints/code_rules.py:171``
    ``_decide``)."""

    code_sha256: str
    state: State
    changed: bool
    name: str
    version: int
    case_results: list[CodeRuleCaseVerdict] = may_be_absent(
        description="When an approve re-ran the stored cases (D61)."
    )


# --- reads -----------------------------------------------------------------------------------


class CodeRuleByHashAnswer(BaseModel):
    """``GET /code-rules/by-hash/{sha}`` (``services/code_rules/views.py:177`` ``by_hash``)."""

    sha256: str
    document: Any = external_ref(CONTRACT_ID, description="The hashed code-rule document.")
    canonical_utf8: str = Field(description="The exact hashed text.")
    cases: list[CodeRuleStoredCase]
    name: str
    version: int
    approval_state: State


class CodeRuleListItem(BaseModel):
    """One row of ``GET /code-rules`` (``services/code_rules/views.py:102``)."""

    name: str
    behaviour_key: str
    version: int | None
    code_sha256: str | None
    approval_state: State
    functions: list[str]
    last_case_result: CodeRuleContractRun | None
    archived: bool


class CodeRuleListAnswer(BaseModel):
    """``GET /code-rules`` (``services/code_rules/views.py:69`` ``list_code_rules``)."""

    items: list[CodeRuleListItem]
    page: int
    limit: int
    total: int
    next: ToolNextStep
    next_steps: list[ToolNextStep]


class CodeRuleUseRow(BaseModel):
    """One version whose build ran this code-rule version (``services/code_rules/views.py:50``)."""

    version_id: str
    dataset_id: str
    number: int
    step_index: int
    rule_set: str = Field(description="The rule set that called it, as name@number.")
    failed_rows: int


class CodeRuleUsedBy(BaseModel):
    """``used_by`` (``services/code_rules/views.py:24``)."""

    recorded: bool
    versions: list[CodeRuleUseRow]


class CodeRuleVersionAnswer(BaseModel):
    """``GET /code-rules/{name}/versions/{version}`` (``services/code_rules/views.py:146``
    ``get_version``)."""

    name: str
    version: int
    behaviour_key: str
    code_sha256: str
    runner_contract: str
    document: Any = external_ref(CONTRACT_ID, description="The stored code-rule document.")
    cases: list[CodeRuleStoredCase]
    approval: CodeRuleApprovalSummary
    contract_status: CodeRuleContractRun | None
    superseded_by: int | None
    archived: bool
    created_by: str
    created_by_origin: literal_of(values(ActorOrigin))  # type: ignore[valid-type]
    created_at: str | None
    used_by: CodeRuleUsedBy
    next: ToolNextStep
    next_steps: list[ToolNextStep]


class CodeRuleArchiveAnswer(BaseModel):
    """``POST /code-rules/{name}/archive`` and ``/unarchive`` (``endpoints/code_rules.py:282``
    ``_set_archived``)."""

    name: str
    behaviour_key: str
    archived: bool
    archived_at: str | None
    next: ToolNextStep
    next_steps: list[ToolNextStep]


# --- GET /runner/contract ----------------------------------------------------------------------


class RunnerLanguage(BaseModel):
    """The contract's ``language`` (``runner_contract/constants.py``)."""

    implementation: str
    version: str
    flags: list[str]
    hash_seed: int
    recursion_limit: int


class RunnerLimitsFloor(BaseModel):
    """The contract's ``limits_floor``."""

    call_fuel: int
    load_fuel: int
    prelude_fuel: int
    memory_bytes: int
    input_code_points: int
    output_bytes: int
    wasm_stack_bytes: int


class RunnerDiagnosticRule(BaseModel):
    """The contract's ``diagnostic`` (``runner_contract/constants.py:370`` ``DIAGNOSTIC``)."""

    max_message_chars: int
    fields: list[str]
    modes: list[str]


class RunnerDryRunLimits(BaseModel):
    """The dry-run settings in force (``services/code_rules/views.py:219``)."""

    per_minute: int
    max_texts: int


class RunnerCaps(BaseModel):
    """The code-rule size caps in force (``services/code_rules/views.py:223``)."""

    source_bytes: int
    functions: int
    cases: int
    param_schema_bytes: int


class RunnerContractView(BaseModel):
    """``GET /runner/contract`` (``services/code_rules/views.py:202`` ``runner_contract``): the
    published contract's values and the settings in force here. Not the contract document."""

    format: str
    contract_version: str
    language: RunnerLanguage
    stdlib_allowed: list[str]
    limits_floor: RunnerLimitsFloor
    limits_floor_status: LimitsFloorStatus
    limits_in_force: CodeRuleLimits
    count_cap: int
    reasons: list[literal_of(REASONS)]  # type: ignore[valid-type]
    diagnostic: RunnerDiagnosticRule
    dry_run: RunnerDryRunLimits
    caps: RunnerCaps
    code_rules_enabled: bool
    next: ToolNextStep
    next_steps: list[ToolNextStep]
