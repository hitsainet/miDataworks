"""The answers of the smaller routers (023 FTASKS 4.8), documented only (DW3: nothing here is
enforced at run time), and the ``{tool, args, why}`` step the 023 P3b ``cm`` group's modules share.

Each model describes the dict a route or the service behind it builds today; the docstrings name
where. Routes: ``GET /api/health``, ``GET /agent-access``, ``GET /behaviours/{key}/status``,
``POST /differences``, ``POST /label-runs/handoffs/{handoff_id}/review``,
``POST /calibration-sets/{set_id}/label-agreement``, ``GET /rule-derivations/{id}`` and
``POST /rule-derivations``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, WithJsonSchema

from ..models.detector_send import SEND_STATES
from ..models.enums import VersionState, values
from ..models.generation import RUN_STATES as GENERATION_RUN_STATES
from ..models.label_run import RUN_STATES as LABEL_RUN_STATES
from ..rules.rule_set import SCHEMA_ID as RULE_SET_ID
from ..services.behaviour.difference import KINDS as DIFFERENCE_KINDS
from .answers_code_sets import code_set
from .answers_common import NextStep, literal_of, may_be_absent
from .contract_tools import EXTERNAL

#: One ``{tool, args, why}`` step: the shared model (``answers_common.NextStep``).
ToolNextStep = NextStep

# --- GET /api/health ------------------------------------------------------------------------


class HealthDependency(BaseModel):
    """A dependency's state (``services/health_service.py:34`` ``_dep``): ``postgres``,
    ``redis``."""

    ok: bool
    reason: str | None


class HealthDataVolume(HealthDependency):
    """``dependencies.data_volume`` (``services/health_service.py:58``)."""

    path: str


class HealthHttpDependency(HealthDependency):
    """A sibling's ``/api/health`` probe (``services/health_service.py:70`` ``check_http``)."""

    configured: bool
    url: str = may_be_absent(description="Absent when the address is not configured.")


class HealthRoleOnPreviousAddress(BaseModel):
    """An endpoint role still on a previous miServer origin (``services/health_service.py:225``)."""

    role: str
    base_url: str
    current_address: str | None


class HealthWorkbenchDependency(HealthHttpDependency):
    """``dependencies.mistudio`` (miWorkbench; the key is frozen): the probe and where its address
    came from (``services/health_service.py:197`` ``sibling_facts``)."""

    address_source: str = Field(description="override, unset, env_legacy or env.")
    previous_origins: list[str]


class HealthServerDependency(HealthWorkbenchDependency):
    """``dependencies.millm`` (miServer; the key is frozen), with the roles still on a previous
    origin and the UI address when one is set (``services/health_service.py:323``)."""

    roles_on_previous_address: list[HealthRoleOnPreviousAddress]
    ui_url: str = may_be_absent(description="The miServer UI address, when one is configured.")


class HealthDataJuicerWorker(HealthDependency):
    """``dependencies.datajuicer_worker`` (``services/health_service.py:144``)."""

    preview_queue: bool = may_be_absent(description="When a worker consumes datajuicer.")


class HealthRunner(HealthHttpDependency):
    """``dependencies.runner`` (``services/health_service.py:84`` ``check_runner``)."""

    contract_version: str | None = may_be_absent(description="When the runner answered a body.")
    bundle_digest: str | None = may_be_absent(description="When the runner answered a body.")


class HealthDependencies(BaseModel):
    """``dependencies`` (``services/health_service.py:317``)."""

    postgres: HealthDependency
    redis: HealthDependency
    data_volume: HealthDataVolume
    millm: HealthServerDependency
    mistudio: HealthWorkbenchDependency
    datajuicer_worker: HealthDataJuicerWorker
    runner: HealthRunner


class HealthResources(BaseModel):
    """The app's own CPU, memory and disk (``services/health_service.py:113`` ``resources``)."""

    cpu_percent: float
    memory_used_bytes: int
    memory_total_bytes: int
    disk_used_bytes: int
    disk_total_bytes: int
    disk_path: str


class HealthOperatorStates(BaseModel):
    """Operators per registry state (``operators/registry.py:301`` ``summary``; ``STATES``)."""

    allowed: int
    not_allowed: int
    invalid_manifest: int
    failed_to_load: int
    duplicate: int


class HealthOperators(BaseModel):
    """``operators`` (``services/health_service.py:165`` ``operator_registry_summary``)."""

    ok: bool
    states: HealthOperatorStates = may_be_absent(description="When the registry was read.")
    reason: str = may_be_absent(description="When it was not.")


class HealthCurationSweeper(BaseModel):
    """``curation_sweeper`` (``services/health_service.py:177``)."""

    ok: bool
    last_run: str | None = may_be_absent(description="When Redis was read; null until a run.")
    reason: str = may_be_absent(description="When Redis could not be read.")


class LegacyNameInUse(BaseModel):
    """An old name in use (``core/legacy_names.py:314``)."""

    kind: str
    old: str
    new: str
    last_seen: str


class LegacyNamePair(BaseModel):
    """An old and new name set together (``core/legacy_names.py:261`` ``_pairs``)."""

    old: str
    new: str


class LegacyNames(BaseModel):
    """``legacy_names``: exactly four keys (``core/legacy_names.py:266`` ``block``; BR-023)."""

    in_use: list[LegacyNameInUse]
    also_set: list[LegacyNamePair]
    conflicts: list[LegacyNamePair]
    retired_but_set: list[str]


class LegacyNamesWatching(BaseModel):
    """What is watched for old names (``core/legacy_names.py:327``)."""

    env: int


class LegacyNamesMeta(BaseModel):
    """``legacy_names_meta`` (``core/legacy_names.py:323``)."""

    error: str | None
    observing_since: str
    in_use_window_hours: int
    watching: LegacyNamesWatching


class HealthAnswer(BaseModel):
    """``GET /api/health`` (``services/health_service.py:303`` ``health``)."""

    #: The two values ``services/health_service.py:330`` sets (round-1 nit: a closed set).
    status: Literal["ok", "degraded"] = Field(
        description="ok, or degraded when postgres, redis or the volume is down."
    )
    dependencies: HealthDependencies
    resources: HealthResources
    operators: HealthOperators
    curation_sweeper: HealthCurationSweeper
    legacy_names: LegacyNames
    legacy_names_meta: LegacyNamesMeta


# --- GET /agent-access ----------------------------------------------------------------------


class AgentAccessMcp(BaseModel):
    """The MCP server's own ``/health``, read (``endpoints/agent_access.py:26``
    ``read_mcp_health``)."""

    reachable: bool
    categories: list[str] | None
    reason: str | None
    unknown_categories: list[str] = may_be_absent(description="When /health was read.")


class AgentActivity(BaseModel):
    """The last hour's agent activity (``services/agent_activity_service.py:61``)."""

    window: str
    identities: list[str]
    sessions: int
    requests: int


class AgentAccessAnswer(BaseModel):
    """``GET /agent-access`` (``endpoints/agent_access.py:62``)."""

    mcp_public_url: str | None
    mcp: AgentAccessMcp
    #: Each gated action and what it covers: keys are the approval-action registry
    #: (``core/agent_origin.py:50`` ``APPROVAL_ACTIONS``), which gains a key with each new gate;
    #: the card lists whatever is there.
    gated_actions: dict[str, str]
    label_threshold: int
    label_window_hours: float
    approval_ttl_hours: float
    activity: AgentActivity


# --- GET /behaviours/{key}/status -----------------------------------------------------------


class BehaviourCounts(BaseModel):
    """Whole counts per object kind (``services/behaviour/status_service.py:108``)."""

    definitions_recorded: int
    rule_sets: int
    code_rules: int
    generation_templates: int
    recipes: int
    generation_runs: int
    generation_runs_completed: int
    versions: int
    label_runs: int
    label_runs_completed: int
    review_queues: int
    detector_sets: int
    detector_sends: int
    detector_sends_completed: int


class BehaviourNamedObject(BaseModel):
    """A rule set or code rule carrying the key (``services/behaviour/status_service.py:128``)."""

    name: str
    archived: bool
    created_at: str | None


class BehaviourTemplate(BaseModel):
    """A generation template carrying the key (``services/behaviour/status_service.py:144``)."""

    id: str
    name: str
    version: int
    kind: str


class BehaviourRecipe(BaseModel):
    """A recipe carrying the key (``services/behaviour/status_service.py:147``)."""

    id: str
    name: str
    archived: bool


class BehaviourGenerationRun(BaseModel):
    """A generation run carrying the key (``services/behaviour/status_service.py:149``)."""

    id: str
    mode: str
    state: literal_of(GENERATION_RUN_STATES)  # type: ignore[valid-type]
    #: The run's stored counters, as ``GenerationRunOut.counts`` serves them
    #: (``schemas/generation.py:529``): keys are the run mode's own.
    counts: dict[str, Any]


class BehaviourVersion(BaseModel):
    """A version built for the behaviour (``services/behaviour/status_service.py:152``)."""

    id: str
    dataset_id: str
    number: int
    state: literal_of(values(VersionState))  # type: ignore[valid-type]
    total_rows: int
    census_cells_short: int | None
    warnings: int


class BehaviourLabelRun(BaseModel):
    """A label run carrying the key (``services/behaviour/status_service.py:163``)."""

    id: str
    kind: str
    state: literal_of(LABEL_RUN_STATES)  # type: ignore[valid-type]
    #: The run's stored counters, as ``LabelRunOut.counts`` serves them
    #: (``schemas/labeling.py:571``): keys are outcomes and label names.
    counts: dict[str, int]


class BehaviourReviewQueue(BaseModel):
    """A review queue carrying the key (``services/behaviour/status_service.py:166``)."""

    id: str
    kind: str
    state: str


class BehaviourDetectorSet(BaseModel):
    """A detector set carrying the key (``services/behaviour/status_service.py:167``)."""

    id: str
    name: str
    archived: bool


class BehaviourDetectorSend(BaseModel):
    """A send of one of the behaviour's sets (``services/behaviour/status_service.py:169``)."""

    id: str
    set_id: str
    state: literal_of(SEND_STATES)  # type: ignore[valid-type]
    checks_refused: int
    checks: int


class BehaviourObjects(BaseModel):
    """The latest objects of each kind (``services/behaviour/status_service.py:126``)."""

    rule_sets: list[BehaviourNamedObject]
    code_rules: list[BehaviourNamedObject]
    generation_templates: list[BehaviourTemplate]
    recipes: list[BehaviourRecipe]
    generation_runs: list[BehaviourGenerationRun]
    versions: list[BehaviourVersion]
    label_runs: list[BehaviourLabelRun]
    review_queues: list[BehaviourReviewQueue]
    detector_sets: list[BehaviourDetectorSet]
    detector_sends: list[BehaviourDetectorSend]


class BehaviourJourneyStep(BaseModel):
    """One step of the journey (``services/behaviour/journey.py:164``)."""

    #: Train CL (answer contract revision 3): a ``JOURNEY`` key, ``StepKey``.
    step: str = code_set("src.services.behaviour.journey.StepKey")
    title: str
    tool: str
    also: list[str]
    done_when: str
    done: bool
    approvals: list[str]


class BehaviourNextStep(ToolNextStep):
    """The next missing step (``services/behaviour/journey.py:181``): the step's key with the call."""

    #: Train CL (answer contract revision 3): a ``JOURNEY`` key, ``StepKey``.
    step: str = code_set("src.services.behaviour.journey.StepKey")


class BehaviourStatusAnswer(BaseModel):
    """``GET /behaviours/{key}/status`` (``services/behaviour/status_service.py:56`` ``status``,
    with ``journey.walk``, ``services/behaviour/journey.py:160``)."""

    behaviour_key: str
    counts: BehaviourCounts
    objects: BehaviourObjects
    shown_per_kind: int
    journey: list[BehaviourJourneyStep]
    next: BehaviourNextStep | None = Field(description="Null when the journey is complete.")
    approvals_ahead: list[str]
    complete: bool
    next_steps: list[ToolNextStep]
    note: str


# --- POST /differences ----------------------------------------------------------------------


class RecipeCloneSide(BaseModel):
    """A recipe compared (``services/behaviour/difference.py:35``)."""

    id: str
    name: str
    #: Which id the caller gave: the recipe (its head was compared) or one revision (FU-7a gap (d)).
    given: Literal["recipe", "revision"]
    revision_id: str
    revision_number: int
    is_head: bool
    recipe_hash: str
    cloned_from_revision_id: str | None


class TemplateCloneSide(BaseModel):
    """A generation template compared (``services/behaviour/difference.py:49``)."""

    id: str
    name: str
    version: int
    content_hash: str
    cloned_from: str | None


class CloneDifferenceEntry(BaseModel):
    """One difference (``rules/difference.py``: an RFC 6901 pointer)."""

    op: str = Field(description="add, remove or replace.")
    path: str
    #: The value removed or replaced, and the value added or put in its place: any JSON value.
    old: Any = may_be_absent(description="On remove and replace.")
    new: Any = may_be_absent(description="On add and replace.")


class CloneDifferenceAnswer(BaseModel):
    """``POST /differences`` (``services/behaviour/difference.py:57`` ``difference_of``)."""

    kind: literal_of(DIFFERENCE_KINDS)  # type: ignore[valid-type]
    a: RecipeCloneSide | TemplateCloneSide
    b: RecipeCloneSide | TemplateCloneSide
    compared: list[str] = Field(description="The top-level fields compared.")
    difference: list[CloneDifferenceEntry]
    same: bool


# --- POST /label-runs/handoffs/{handoff_id}/review --------------------------------------------


class HandoffQueue(BaseModel):
    """One queue opened (``services/review/handoff.py:233``)."""

    queue_id: str
    rows: int


class HandoffRun(BaseModel):
    """One run of the hand-off (``services/review/handoff.py:235``)."""

    label_run_id: str
    target_column: str
    positive_value: str
    by: list[str]
    disagreements: int
    #: Disagreeing rows per stratum: keys are the stratum labels the rows carry.
    strata: dict[str, int]
    queues: list[HandoffQueue]


class HandoffReviewAnswer(BaseModel):
    """``POST /label-runs/handoffs/{handoff_id}/review`` (``services/review/handoff.py:153``
    ``hand_off``)."""

    handoff_id: str
    disagreements: int
    queues: int
    runs: list[HandoffRun]
    note: str


# --- POST /calibration-sets/{set_id}/label-agreement -----------------------------------------


class AgreementFigure(BaseModel):
    """Agreement over some rows with its 95% Wilson interval
    (``services/calibration/label_agreement.py:73`` ``_figure``)."""

    rows: int
    agree: int
    agreement: float | None
    ci_low: float | None
    ci_high: float | None


class AgreementTally(AgreementFigure):
    """Overall, and split by the column's yes and no
    (``services/calibration/label_agreement.py:80`` ``_out``)."""

    column_yes: AgreementFigure
    column_no: AgreementFigure


class AgreementStratum(AgreementTally):
    """One stratum (``services/calibration/label_agreement.py:199``)."""

    #: The stratum's values: keys are the ``by`` columns asked for.
    values: dict[str, str]


class CalibrationLabelAgreementAnswer(BaseModel):
    """``POST /calibration-sets/{set_id}/label-agreement``
    (``services/calibration/label_agreement.py:116`` ``agreement``)."""

    calibration_set_id: str
    version_id: str
    split: str | None
    label_column: str
    positive_value: str
    human_positive: str
    by: list[str]
    #: The values left out, per column: keys are the columns the caller named.
    exclude: dict[str, list[str]]
    labelled_rows: int
    labelled_rows_found: int
    labelled_rows_not_found: int
    rows_read: int
    rows_excluded: int
    rows_no_value: int
    #: Rows per value of the label column: keys are the values it holds.
    column_values: dict[str, int]
    overall: AgreementTally
    strata: list[AgreementStratum]
    strata_total: int
    strata_truncated: bool
    note: str


# --- /rule-derivations ----------------------------------------------------------------------


class RuleDerivationStarted(BaseModel):
    """``POST /rule-derivations`` (``services/rules/derivation_service.py:179`` ``start``)."""

    derivation_id: str
    job_id: str
    status: str = Field(description="queued.")
    next: ToolNextStep
    next_steps: list[ToolNextStep]


class RuleDerivationParams(BaseModel):
    """The recorded parameters (``services/rules/derivation_service.py:139``)."""

    text_column: str
    label_column: str
    positive_values: list[str | int | bool]
    group_column: str
    floor: float
    max_signals: int
    min_support: int
    held_out_fraction: float
    seed: int
    behaviour_key: str
    name: str
    min_held_out_per_class: int
    max_source_rows: int


class DerivationSides(BaseModel):
    """Rows on each side of the split (``rules/derivation.py:225``)."""

    derivation: int
    held_out: int


class DerivationGroups(DerivationSides):
    """Groups on each side, and on both (``rules/derivation.py:226``)."""

    on_both_sides: int


class DerivationPerClass(BaseModel):
    """Held-out rows per class (``rules/derivation.py:206``)."""

    positive: int
    negative: int


class DerivationLiteral(BaseModel):
    """One literal chosen (``rules/derivation.py:107``)."""

    literal: str
    support: int
    precision: float


class DerivationFigures(BaseModel):
    """Held-out figures, or all null when not measured (``rules/derivation.py:160``, ``:173``)."""

    precision: float | None
    recall: float | None
    coverage: float | None
    fired: int | None


class RuleDerivationResult(BaseModel):
    """The derivation's figures (``rules/derivation.py:221``)."""

    method: str
    method_version: int
    seed: int
    rows: DerivationSides
    groups: DerivationGroups
    held_out_per_class: DerivationPerClass
    literals: list[DerivationLiteral]
    #: Rows containing each literal: keys are the literals chosen.
    literal_counts: dict[str, int]
    limitation: str
    rules_sha256: str = may_be_absent(description="When a draft was made.")
    draft: DerivationFigures
    #: Per signal of the draft: keys are its signal ids (d1, d2, ...), one per literal.
    signals: dict[str, DerivationFigures]


class RuleDerivationError(BaseModel):
    """Why a derivation ended without figures (``services/rules/derivation_service.py:293``,
    ``:318``)."""

    code: str
    message: str


class RuleDerivationAnswer(BaseModel):
    """``GET /rule-derivations/{id}`` (``services/rules/derivation_service.py:303`` ``out``)."""

    id: str
    job_id: str
    source_version_id: str
    method: str
    method_version: int
    params: RuleDerivationParams
    params_sha256: str
    status: str = Field(description="The derivation's status, or its job's when the job ended.")
    state: str | None = Field(description="measured, not_measured or low_coverage once done.")
    result: RuleDerivationResult | None
    draft: Annotated[Any, WithJsonSchema({EXTERNAL: RULE_SET_ID})] | None = Field(
        description="The draft rule-set document, when one was derived."
    )
    draft_sha256: str | None
    inherited_licence_classes: list[str] | None
    error: RuleDerivationError | None
    created_at: str | None
    completed_at: str | None
    next: ToolNextStep
    next_steps: list[ToolNextStep]
