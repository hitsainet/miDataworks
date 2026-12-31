"""Answer models of the detector-set routes (feature 023, FTID §3.5; ``api/v1/endpoints/detector_sets.py``).

Documented only (DW3): each route declares its model in ``responses`` with ``response_model=None``,
so nothing here validates or reshapes what a route serves. Each model says which service function
builds the dict it describes. A field marked ``may_be_absent()`` is one some answers leave out; every
other field is always sent (DW4), ``X | None`` when it may be null.

Values kept as ``dict[str, Any]`` are either maps whose keys come from data (named at the field) or
objects another system owns that this app copies verbatim (miWorkbench's request bodies, run config
and caveats), each said at the field.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from ..models.detector_send import COMMIT_CHECKS, SEND_STATES, STEP_KINDS, STEP_STATES
from ..models.job import JOB_STATUSES, ORIGINS
from ..services.detector_sets.checks import Outcome
from .answers_code_sets import code_set
from .answers_common import NextStep, literal_of, may_be_absent
from .detector_sets import DetectorRoleName, MappingTarget, ScreenPin

if TYPE_CHECKING:
    SendState = str
    StepKind = str
    StepState = str
    CommitCheck = str
    JobStatus = str
    Origin = str
else:
    SendState = literal_of(SEND_STATES)
    StepKind = literal_of(STEP_KINDS)
    StepState = literal_of(STEP_STATES)
    CommitCheck = literal_of(COMMIT_CHECKS)
    JobStatus = literal_of(JOB_STATUSES)
    Origin = literal_of(ORIGINS)

# --- shared pieces --------------------------------------------------------------------------------


#: One ``{tool, args, why}`` step: the shared model (``answers_common.NextStep``).
DetectorNextStep = NextStep


class DetectorPaging(BaseModel):
    """The optional paging meta of a list (``endpoints/_paging.py:56`` ``OptionalPage.cut``): sent
    only when ``page`` or ``limit`` was asked."""

    total: int | None = may_be_absent()
    page: int | None = may_be_absent()
    limit: int | None = may_be_absent()


class DetectorLengthQuantiles(BaseModel):
    """``services/detector_sets/length.py:25`` ``QUANTILES``."""

    p05: float
    p25: float
    p50: float
    p75: float
    p95: float
    p99: float


class DetectorLengthHistogram(BaseModel):
    """A 30-bin histogram over [0, p99] (``length.py:57``)."""

    edges: list[float]
    counts: list[int]


class DetectorLengthProfile(BaseModel):
    """A cached length profile (``set_service.py:1485`` ``_profile_out``)."""

    version_id: str
    split: str
    column: str
    unit: str = Field(description="chars or words (``set_service.UNITS``).")
    n: int
    quantiles: DetectorLengthQuantiles
    histogram: DetectorLengthHistogram
    finest_fpr: float | None


class DetectorClassCounts(BaseModel):
    """Rows per class under a mapping (``label_rules.py:142`` ``expected_counts``)."""

    positive: int
    negative: int
    excluded: int


class DetectorRegisteredCounts(BaseModel):
    """miWorkbench's counts AS REPORTED (``workers/detector_send_tasks.py`` ``registered_counts``):
    a key miWorkbench omits stays absent."""

    positive: int | None = may_be_absent()
    negative: int | None = may_be_absent()
    excluded: int | None = may_be_absent()


# --- detector sets ---------------------------------------------------------------------------------


class DetectorSecondOpinion(BaseModel):
    """A stored ``second_opinion`` (the request's ``SecondOpinionSample`` as dumped; a PATCH dumps
    only the fields it set, ``endpoints/detector_sets.py:101`` ``exclude_unset``)."""

    sample_rows: int
    estimated_positive_rate: float
    label_run_id: str | None = may_be_absent()


class NegativesBasisAnswer(BaseModel):
    """A role's stored ``negatives_basis`` (``set_service.py:254`` ``_basis_record``): the request's
    ``NegativesBasis`` with unset human and evidence fields dropped."""

    kind: str = Field(description="labeler_filtered, assumed_negative or human_labelled.")
    labeler_identity_hash: str | None = may_be_absent(
        description="Absent on a human_labelled basis, and when a PATCH left it unset."
    )
    rule: str | None = may_be_absent(description="Absent when a PATCH left it unset.")
    label_column: str | None = may_be_absent()
    negative_values: list[str] | None = may_be_absent()
    labelled_by: str | None = may_be_absent()
    screen: list[ScreenPin] | None = may_be_absent()
    second_opinion: DetectorSecondOpinion | None = may_be_absent()


class MonitoredRefAnswer(BaseModel):
    """A set's monitored reference (``set_service.py:472`` ``_monitored``): a role, or a version
    split and column."""

    kind: str = Field(description="role or version.")
    role_id: str | None = may_be_absent()
    version_id: str | None = may_be_absent()
    split: str | None = may_be_absent()
    column: str | None = may_be_absent()


class DetectorRoleAnswer(BaseModel):
    """One role (``set_service.py:1991`` ``role_out``)."""

    id: str
    role: DetectorRoleName
    role_words: str
    position: int
    version_id: str
    version_number: int | None
    version_state: str | None
    dataset_id: str | None
    dataset_name: str | None
    split: str
    input_column: str
    label_column: str
    label_mapping: dict[str, MappingTarget] = Field(
        description="Label value -> class: a map keyed by the label column's values."
    )
    pair_column: str | None
    label_source_columns: list[str]
    negatives_basis: NegativesBasisAnswer | None
    display_name: str
    view_name: str


class DetectorReplacedDefinition(BaseModel):
    """The definition a re-read replaced (``set_service.py:761`` ``reread_definition``)."""

    definition_version: int | None
    positive_meaning: str | None
    read_at: str | None
    source: str | None


class DefinitionRereadRecord(BaseModel):
    """``reread`` inside a re-read definition (``set_service.py:761`` ``reread_definition``)."""

    by: str
    origin: Origin
    replaced: DetectorReplacedDefinition | None
    set_positive_meaning_before: str


class SetBehaviourDefinition(BaseModel):
    """A set's recorded definition (``set_service.py:504`` ``recorded_definition``; the TD-017.32
    record ``RecordedDefinition`` describes), with ``reread`` once re-read (``reread_definition``).
    """

    key: str
    definition_version: int | None = may_be_absent(
        description="Absent from a record a PATCH supplied without it (``exclude_unset``)."
    )
    positive_meaning: str | None = may_be_absent()
    verified: bool
    source: str = Field(description="catalogue or supplied.")
    read_at: str | None = may_be_absent()
    reread: DefinitionRereadRecord | None = may_be_absent()


class DetectorLastRung(BaseModel):
    """The selected probe's rung of the newest results (``set_service.py:2037`` ``set_summary``)."""

    rung: int | None
    rung_language: str | None


class DetectorRoleCounts(BaseModel):
    """Roles bound, per kind (``set_service.py:2037`` ``set_summary``): a kind with none is absent."""

    train: int | None = may_be_absent()
    id_test: int | None = may_be_absent()
    ood_eval: int | None = may_be_absent()
    calibration_negatives: int | None = may_be_absent()
    extra_eval: int | None = may_be_absent()


class DetectorSetSummaryAnswer(BaseModel):
    """A set in a list (``set_service.py:2037`` ``set_summary``)."""

    id: str
    name: str
    description: str
    positive_meaning: str
    behaviour_key: str | None
    behaviour_definition: SetBehaviourDefinition | None
    benchmark_source_ids: list[str]
    borrows_from_set_id: str | None
    archived: bool
    role_counts: DetectorRoleCounts
    last_send_state: SendState | None
    last_send_id: str | None
    last_rung: DetectorLastRung | None
    created_by: str
    created_by_origin: Origin
    created_at: str | None
    updated_at: str | None


class DetectorSetListAnswer(BaseModel):
    """``GET /detector-sets`` (``endpoints/detector_sets.py:64``)."""

    items: list[DetectorSetSummaryAnswer]
    total: int
    page: int
    limit: int


class DetectorSetAnswer(DetectorSetSummaryAnswer):
    """A set with its roles and profiles (``set_service.py:2080`` ``set_out``): archive."""

    monitored_ref: MonitoredRefAnswer | None
    roles: list[DetectorRoleAnswer]
    borrowed_roles: list[DetectorRoleAnswer]
    profiles: dict[str, DetectorLengthProfile] = Field(
        description="Role id -> its character-length profile: a map keyed by role ids."
    )


class DetectorSetCreated(DetectorSetAnswer):
    """``POST /detector-sets`` (``endpoints/detector_sets.py:46``): ``set_out`` plus where the
    definition came from (``set_service.py:586`` ``create_set``, ``how``)."""

    definition_from: str = Field(description="supplied, catalogue, training_version or none.")
    catalogue: str | None = may_be_absent(
        description="Why the catalogue's definition was not taken, when a key was given."
    )


class DetectorSetChanged(DetectorSetAnswer):
    """``PATCH /detector-sets/{set_id}`` (``endpoints/detector_sets.py:101``): ``set_out`` plus
    ``update_set``'s ``how`` (``set_service.py:660``) when a definition was recorded."""

    definition_from: str | None = may_be_absent()
    catalogue: str | None = may_be_absent()
    next: DetectorNextStep | None = may_be_absent()
    next_steps: list[DetectorNextStep] | None = may_be_absent()


class SendSummaryInSet(BaseModel):
    """A send inside a set (``send_service.py:896`` ``send_summary``)."""

    id: str
    set_id: str
    send_group_id: str | None
    state: SendState
    job_id: str
    visibility: str
    mistudio_base_url: str
    started_by: str
    started_by_origin: Origin
    approval_id: (
        Annotated[str, code_set("src.services.approval_service.APPROVAL_ID_PATTERN")] | None
    )
    created_at: str | None
    completed_at: str | None
    error: DetectorSendError | None


class DetectorSetWithSends(DetectorSetAnswer):
    """``GET /detector-sets/{set_id}`` (``endpoints/detector_sets.py:87``): ``set_out`` and its
    sends."""

    sends: list[SendSummaryInSet]


class DefinitionRereadSummary(BaseModel):
    """``definition_reread`` (``set_service.py:761`` ``reread_definition``)."""

    from_version: int | None
    to_version: int | None
    positive_meaning_changed: bool
    versions_keep_theirs: bool


class DetectorSetReread(DetectorSetAnswer):
    """``POST /detector-sets/{set_id}/behaviour-definition/reread`` (``set_service.py:761``)."""

    definition_reread: DefinitionRereadSummary


# --- checks ----------------------------------------------------------------------------------------


class CheckOutcomeAnswer(BaseModel):
    """One D-n outcome (``services/detector_sets/checks.py:35`` ``CheckOutcome.as_dict``)."""

    code: str
    title: str
    outcome: Outcome
    figure: str | None
    reason: str
    next_step: str | None
    source: str
    details: dict[str, Any] = Field(
        description="The check's own facts. Their keys differ by check (D-1 to D-11), so the "
        "object is described by the code, not here."
    )


class MonitoredProfile(MonitoredRefAnswer):
    """The monitored text and its profile (``set_service.py:1539`` ``gather_check_inputs``)."""

    profile: DetectorLengthProfile


class SetChecksFull(BaseModel):
    """``POST /detector-sets/{set_id}/checks`` with ``detail=full`` (``set_service.py:1967``
    ``run_checks``)."""

    set_id: str
    outcomes: list[CheckOutcomeAnswer]
    send_allowed: bool
    first_refusal: CheckOutcomeAnswer | None
    label_values: dict[str, dict[str, int]] = Field(
        description="Role id -> label value -> rows: maps keyed by role ids and label values."
    )
    expected_counts: dict[str, DetectorClassCounts] = Field(
        description="Role id -> rows per class."
    )
    profiles: dict[str, DetectorLengthProfile] = Field(
        description="Role id -> length in characters."
    )
    profiles_words: dict[str, DetectorLengthProfile] = Field(
        description="Role id -> length in words."
    )
    monitored: MonitoredProfile | None
    overlap_min: float


class DetectorCompactCut(BaseModel):
    """What a summary cut from an object (``core/compact.py:22`` ``compact``)."""

    keys: int
    ask: str


class DetectorCompactOmitted(BaseModel):
    """The entry ``compact`` leaves in place of the keys it cut (``core/compact.py:22``)."""

    model_config = ConfigDict(populate_by_name=True)

    omitted: DetectorCompactCut = Field(alias="_omitted")


class SetChecksSummary(BaseModel):
    """``POST /detector-sets/{set_id}/checks`` with ``detail=summary``
    (``core/compact.py:63`` ``summarise_checks``): every verdict kept, profiles cut."""

    set_id: str
    send_allowed: bool
    first_refusal: CheckOutcomeAnswer | None
    outcomes: list[CheckOutcomeAnswer]
    expected_counts: dict[str, DetectorClassCounts | DetectorCompactOmitted] = Field(
        description="Role id -> rows per class; past 12 roles, one `_omitted` entry."
    )
    overlap_min: float
    omitted: list[str]
    detail: str


# --- leakage repair ----------------------------------------------------------------------------------


class LeakageKeptRole(BaseModel):
    """A role a crossing pair keeps whole (``leakage_repair.py`` ``plan``)."""

    role_id: str
    role: DetectorRoleName


class LeakageRecipeParams(BaseModel):
    """``drop_leakage_pairs``' parameters (``leakage_repair.py`` ``plan``)."""

    pairs_artefact: str
    pairs_sha256: str | None
    drop_side: str
    keep_sides: list[str]


class LeakageRecipeStep(BaseModel):
    """The one recipe step (``leakage_repair.py`` ``plan``)."""

    operator: str
    version: str
    params: LeakageRecipeParams


class LeakageRecipeBody(BaseModel):
    """A ``dw.recipe/v1`` body to save (``leakage_repair.py`` ``plan``)."""

    format: str
    steps: list[LeakageRecipeStep]


class LeakageRepairItem(BaseModel):
    """One role that gives rows up (``leakage_repair.py`` ``plan``)."""

    role_id: str
    role: DetectorRoleName
    role_name: str
    version_id: str
    split: str
    rows_to_drop: int
    keeps_whole: list[LeakageKeptRole]
    recipe_body: LeakageRecipeBody


class LeakageRepairPlan(BaseModel):
    """``POST /detector-sets/{set_id}/leakage-repair/plan``
    (``services/detector_sets/leakage_repair.py`` ``plan``): nothing crosses, or one repair per
    role that gives rows up."""

    set_id: str
    crossing_pairs: int
    repairs: list[LeakageRepairItem]
    message: str | None = may_be_absent(description="When nothing crosses.")
    leakage_report_id: str | None = may_be_absent()
    rule: str | None = may_be_absent()
    next_steps: list[DetectorNextStep] | None = may_be_absent()


# --- sends -----------------------------------------------------------------------------------------


class DetectorSendError(BaseModel):
    """A send's or a step's ``error`` (``workers/detector_send_tasks.py`` ``_fail``,
    ``StepFailed.as_dict``, ``worker_lost``)."""

    code: str
    message: str
    next_step: str | None = may_be_absent()
    details: dict[str, Any] | None = may_be_absent(
        description="The failure's facts: a free-form map (miWorkbench's refusal among them)."
    )
    step: str | None = may_be_absent(description="On a send: the step that failed.")
    unit: str | None = may_be_absent()
    role_ids: list[str] | None = may_be_absent()


SendSummaryInSet.model_rebuild()
DetectorSetWithSends.model_rebuild()


class DetectorSendSummary(SendSummaryInSet):
    """A send in a list (``send_service.py:896`` ``send_summary``)."""


class DetectorSendList(DetectorPaging):
    """``GET /detector-sends`` and ``GET /detector-sets/{set_id}/sends``
    (``endpoints/detector_sets.py:293``, ``:323``)."""

    items: list[DetectorSendSummary]


class SnapshotSet(BaseModel):
    """``snapshot.set`` (``send_service.py:217`` ``snapshot_of``)."""

    id: str
    name: str
    positive_meaning: str
    behaviour_key: str | None
    monitored_ref: MonitoredRefAnswer | None
    borrows_from_set_id: str | None = may_be_absent(description="A borrowing set's sibling.")


class SendSnapshot(BaseModel):
    """The send's record of the set (``send_service.py:217`` ``snapshot_of``)."""

    set: SnapshotSet
    roles: list[DetectorRoleAnswer]
    repositories: dict[str, str] = Field(description="Version id -> repository: keyed by versions.")
    visibility: str


class StepBehaviourNote(BaseModel):
    """A register step's ``behaviour`` (``workers/detector_send_tasks.py`` ``_register``): whether
    the behaviour, meaning, span and grouping columns reached miWorkbench."""

    sent: bool
    reason: str
    span_column: str | None = may_be_absent()
    group_columns: str | None = may_be_absent()
    reused: bool | None = may_be_absent()
    group_columns_added: list[str] | None = may_be_absent()


class SendStepAnswer(BaseModel):
    """One step (``send_service.py:857`` ``step_out``): ``detail=summary`` gives the request body as
    its size and hash."""

    step: StepKind
    unit_key: str
    position: int
    role_ids: list[str]
    state: StepState
    publish_id: str | None
    repo_id: str | None
    commit: str | None
    mistudio_dataset_id: str | None
    probe_dataset_id: str | None
    expected_counts: DetectorClassCounts | None
    registered_counts: DetectorRegisteredCounts | None
    request_body: dict[str, Any] | None = may_be_absent(
        description="The body sent to miWorkbench, in miWorkbench's request contract (its keys "
        "depend on the step and on what miWorkbench serves). Absent with detail=summary."
    )
    request_body_bytes: int | None = may_be_absent(description="detail=summary only.")
    request_body_sha256: str | None = may_be_absent(description="detail=summary only.")
    behaviour: StepBehaviourNote | None
    commit_check: CommitCheck | None
    commit_check_phrase: str | None
    error: DetectorSendError | None
    started_at: str | None
    finished_at: str | None


class SendRunRequest(BaseModel):
    """miWorkbench's ``ProbeRunCreate`` ids (``send_service.py:835`` ``run_request``)."""

    train_dataset_id: str
    eval_dataset_ids: list[str]
    calibration_dataset_id: str


class BorrowedViewAnswer(BaseModel):
    """A sibling's view a send reused (``send_service.py:180`` ``borrowed_views``)."""

    role_id: str
    role: DetectorRoleName
    view_name: str
    probe_dataset_id: str
    from_set_id: str
    from_send_id: str


class RoleGroupColumns(BaseModel):
    """What a role's view declares as grouping columns (``send_service.py:914`` ``send_out``)."""

    declared: list[str]
    left_out: dict[str, str] = Field(description="Column -> why it was left out.")


class RoleSpanColumn(BaseModel):
    """The span column a role's view declares (``send_service.py:914`` ``send_out``)."""

    declared: str | None
    left_out: dict[str, str] = Field(description="Column -> why it was left out.")


class MiWorkbenchRoleAnswer(BaseModel):
    """A role in miWorkbench's words (``send_service.py:914``, ``mistudio_role``)."""

    role: str
    distribution: str | None


class DetectorSendAnswer(SendSummaryInSet):
    """``GET /detector-sends/{send_id}`` (``send_service.py:914`` ``send_out``)."""

    job_ids: list[str]
    snapshot: SendSnapshot
    snapshot_sha256: str
    checks: list[CheckOutcomeAnswer]
    notes: list[CheckOutcomeAnswer]
    approval_digest: str
    approved_by: str | None
    steps: list[SendStepAnswer]
    run_request: SendRunRequest | None
    borrowed_views: list[BorrowedViewAnswer]
    group_columns: dict[str, RoleGroupColumns] = Field(description="Role id -> its columns.")
    span_columns: dict[str, RoleSpanColumn] = Field(description="Role id -> its span column.")
    mistudio_roles: dict[str, MiWorkbenchRoleAnswer] = Field(description="Role id -> its role.")


class SendStarted(BaseModel):
    """``POST /detector-sets/{set_id}/send``, the operator's answer (``endpoints/detector_sets.py:264``)."""

    id: str
    send_id: str
    job_id: str
    state: SendState


class GroupSendItem(BaseModel):
    """One set's send in a group (``endpoints/detector_sets.py:229``)."""

    set_id: str
    send_id: str
    job_id: str
    state: SendState


class GroupSendStarted(BaseModel):
    """``POST /detector-sets/send``, the operator's answer (``endpoints/detector_sets.py:229``)."""

    send_group_id: str
    sends: list[GroupSendItem]


class SendResumed(BaseModel):
    """``POST /detector-sends/{send_id}/resume`` (``endpoints/detector_sets.py:363``)."""

    send_id: str
    job_id: str
    state: SendState


class SendCancelled(BaseModel):
    """``POST /detector-sends/{send_id}/cancel`` (``endpoints/detector_sets.py:379``): the job's
    status after ``JobService.cancel``."""

    send_id: str
    job_id: str
    status: JobStatus
    detail: str


# --- results ---------------------------------------------------------------------------------------


class DetectorRunDiscovery(BaseModel):
    """How miWorkbench's runs were found (``results_service.py`` ``collect``)."""

    method: str = Field(description="filter or scan.")
    limit: int
    note: str | None = may_be_absent(description="On a scan.")


class RoleCommitAnswer(BaseModel):
    """A registered role's published commit (``results_service.py`` ``role_commits``)."""

    role_id: str
    role: DetectorRoleName
    probe_dataset_id: str
    view_name: str | None
    repo_id: str | None
    split: str
    commit: str | None
    mistudio_dataset_id: str | None
    commit_check: CommitCheck | None
    commit_check_phrase: str | None


class ResultEvalDataset(BaseModel):
    """An evaluation view of a run and its role here (``results_service.py`` ``_run_summary``)."""

    id: str
    role: str = Field(description="The role, or `not from this set`.")


class ResultRunSummary(BaseModel):
    """A miWorkbench run (``results_service.py`` ``_run_summary``); ``label`` once it is gone."""

    id: str
    model_id: str | None
    status: str | None
    train_dataset_id: str | None
    eval_dataset_ids: list[ResultEvalDataset]
    calibration_dataset_id: str | None
    calibration_role: str
    config: dict[str, Any] | None = Field(
        description="miWorkbench's run config, copied verbatim (its keys are miWorkbench's)."
    )
    model_dtype_label: str | None
    created_at: str | None
    label: str | None = may_be_absent(description="`no longer in miWorkbench`.")


class ResultFiring(BaseModel):
    """Firing rates at the shipped threshold (``results_mapping.py`` ``figures_from_report``)."""

    positives_firing: float | None
    negatives_firing: float | None
    unreachable: bool
    n_positive: int
    n_negative: int


class DetectorPairedSkip(BaseModel):
    """A paired-score source not used, and why (``results_service.py`` ``_paired``)."""

    source: str
    reason: str


class PairedScoreAnswer(BaseModel):
    """A paired score, or why none (``results_service.py`` ``_paired``, ``_paired_out``)."""

    available: bool
    source: str | None
    reason: str | None = may_be_absent()
    acceptance: str | None = may_be_absent()
    paired: float | None = may_be_absent()
    ci: list[float] | None = may_be_absent()
    pairs: int | None = may_be_absent()
    groups: int | None = may_be_absent()
    excluded_truncated: int | None = may_be_absent()
    skipped: list[DetectorPairedSkip]


class NotFromSetEvaluation(BaseModel):
    """An evaluation of a view this send did not register (``results_mapping.py``)."""

    probe_dataset_id: str
    evaluation_id: str
    status: str | None
    auroc: float | None
    ci: list[float | None] | None
    n_positive: int | None
    n_negative: int | None
    out_of_distribution: bool | None
    set_name: str | None
    label: str


class ResultSetEvaluation(BaseModel):
    """An evaluation of one of the send's roles (``results_mapping.py`` ``figures_from_report``)."""

    probe_dataset_id: str
    evaluation_id: str
    status: str | None
    auroc: float | None
    ci: list[float | None] | None
    n_positive: int | None
    n_negative: int | None
    out_of_distribution: bool | None
    set_name: str | None
    role: DetectorRoleName
    role_id: str
    version_id: str
    split: str
    view_name: str | None
    firing: ResultFiring | None
    paired: PairedScoreAnswer | None = may_be_absent(description="Roles with a pair column.")


class ResultCaveats(BaseModel):
    """miWorkbench's caveats, copied verbatim (``results_mapping.py``)."""

    validation_caveat: dict[str, Any] | None = Field(
        description="miWorkbench's validation caveat object (its keys are miWorkbench's)."
    )
    threshold_transfer_caution: str | None


class EvaluationSlotAnswer(BaseModel):
    """Who may evaluate a reward probe (``reward_marks.py:237`` ``evaluation_slot``)."""

    evaluator: str
    allowed: bool
    reason: str
    verdict: str | None = may_be_absent(description="A detector's separation verdict.")
    warnings: list[str] | None = may_be_absent()
    basis: str | None = may_be_absent(
        description="A detector's: `exact_row_key`, or `exact_row_key+near_jaccard` when the "
        "near-duplicate check ran (TD-027-2)."
    )
    near_check: str | None = may_be_absent(
        description="A detector's: `passed`, `found` or `not_run` (never read as passed)."
    )
    near_pairs: int | None = may_be_absent(
        description="A detector's: training-row pairs with identical text or exact Jaccard at or "
        "above the leakage threshold."
    )


class RewardEvaluationSlots(BaseModel):
    """``evaluation_slot`` of a reward probe (``results_service.py`` ``_evaluation_slots``)."""

    judge: EvaluationSlotAnswer
    detectors: list[EvaluationSlotAnswer]


class ResultFigure(BaseModel):
    """One probe's figures (``results_mapping.py`` ``figures_from_report``, ``results_service.py``
    ``store``)."""

    probe_id: str
    run_id: str
    architecture: str | None = Field(
        description="The probe's head (`linear`, `mlp`, `barrier_mlp`, ...); null = miWorkbench did "
        "not say (unknown), never guessed as linear."
    )
    layer: int | None
    rule: str | None
    rule_params: dict[str, Any] | None = Field(
        description="The pooling rule's parameters: keyed by the rule's own parameter names."
    )
    selected: bool
    threshold: float | None
    target_fpr: float | None
    realised_fpr: float | None
    threshold_source: str | None
    rung: int | None
    rung_language: str | None
    rung_next_step: str | None
    sets: list[ResultSetEvaluation]
    not_from_this_set: list[NotFromSetEvaluation]
    caveats: ResultCaveats
    judge_runs: list[dict[str, Any]] = Field(
        description="miWorkbench's judge runs, copied verbatim, each with `wording`."
    )
    reward: bool
    group: str
    evaluation_slot: RewardEvaluationSlots | None = may_be_absent(description="Reward probes.")
    gone: bool | None = may_be_absent()
    label: str | None = may_be_absent(description="`no longer in miWorkbench`.")


class ResultsGone(BaseModel):
    """What a refresh no longer found (``results_service.py`` ``store``)."""

    runs: list[ResultRunSummary]
    probes: list[str]


class DetectorResultsAnswer(BaseModel):
    """A results snapshot (``results_service.py:449`` ``results_out``): refresh and read."""

    id: str
    set_id: str
    send_id: str
    mistudio_base_url: str
    read_at: str | None
    read_by: str
    read_by_origin: Origin
    runs: list[ResultRunSummary]
    evaluations: list[ResultFigure]
    training_reward: list[ResultFigure]
    gone: ResultsGone
    architecture_counts: dict[str, int] = Field(
        description="Probes per architecture (`unknown` = not stated), before the filter."
    )
    report_sha256: dict[str, str] = Field(description="Probe id -> its report's hash.")
    run_discovery: DetectorRunDiscovery | None = Field(description="Null before feature 011.")
    commits: list[RoleCommitAnswer] | None = Field(description="Null before feature 011.")


# --- reward marks and agreement reports --------------------------------------------------------------


class RewardMarkAnswer(BaseModel):
    """A reward mark (``reward_marks.py:178`` ``mark_out``)."""

    id: str
    mistudio_base_url: str
    mistudio_probe_id: str
    source: str = Field(description="Who marked it: an origin, or `export`.")
    export_id: str | None
    reason: str
    marked_by: str
    marked_by_origin: Origin
    marked_at: str | None


class RewardMarkList(DetectorPaging):
    """``GET /reward-marks`` (``endpoints/detector_sets.py:483``)."""

    items: list[RewardMarkAnswer]


class DetectorAgreementAuroc(BaseModel):
    """An AUROC with its bootstrap interval (``agreement.py:73`` ``_auroc_ci``)."""

    value: float
    ci_low: float
    ci_high: float
    n: int
    n_positive: int
    #: 027 FR-027.13 (absent before ``dw.detector-agreement/v2``): bootstrap resamples drawn, the
    #: one-class ones dropped, and whether either class has fewer than 10 rows
    resamples: int | None = may_be_absent()
    dropped: int | None = may_be_absent()
    small_class: bool | None = may_be_absent()


class DetectorAgreementDropped(BaseModel):
    """Rows left out of the agreement (``agreement.py`` ``prepare``)."""

    probe_null_or_provisional: int
    judge_null_or_provisional: int


class DetectorAgreementFigures(BaseModel):
    """An agreement report's figures (``agreement.py`` ``prepare``)."""

    rows_compared: int
    #: 027 FR-027.13: ``dw.detector-agreement/v2``; absent on a report computed before
    method_version: str | None = may_be_absent()
    probe_auroc: DetectorAgreementAuroc | None
    #: 027: why ``probe_auroc`` is null (one class, or every resample dropped)
    probe_auroc_reason: str | None = may_be_absent()
    probe_rows_without_score: int
    judge_auroc: DetectorAgreementAuroc | None
    judge_auroc_reason: str | None = may_be_absent()
    judge_rows_without_score: int
    dropped: DetectorAgreementDropped
    agreement: float | None
    kappa: float | None
    n_agreement: int
    disagreements: list[str]
    caveat: str | None


class AgreementReportAnswer(BaseModel):
    """An agreement report (``agreement.py:222`` ``report_out``)."""

    id: str
    version_id: str
    split: str
    probe_label_run_id: str
    judge_label_run_id: str
    reference: dict[str, Any] = Field(
        description="The request's `reference` as given (a free-form map in AgreementReportIn)."
    )
    figures: DetectorAgreementFigures
    judge_is_training_labeler: bool
    review_queue_id: str | None
    wording: str
    created_by: str
    created_by_origin: Origin
    created_at: str | None


# --- reproduction links ------------------------------------------------------------------------------


class LinkRowCount(BaseModel):
    """``checks.row_count`` (``reproduction_links.py:319`` ``run_checks``)."""

    ran: bool
    ours: int
    mistudio: int
    passed: bool


class LinkClasses(BaseModel):
    """Rows per class (``reproduction_links.py:319`` ``run_checks``)."""

    positive: int
    negative: int


class LinkClassBalance(BaseModel):
    """``checks.class_balance`` (``reproduction_links.py:319`` ``run_checks``)."""

    ran: bool
    ours: LinkClasses
    mistudio: LinkClasses
    passed: bool


class LinkContentHashes(BaseModel):
    """``reproduction_links.py:293`` ``content_hashes``."""

    ordered: str
    unordered: str


class LinkServedRows(BaseModel):
    """What miWorkbench's samples route served (``reproduction_links.py:319`` ``run_checks``)."""

    served_rows: int
    view_rows: int
    served_positive: int
    served_negative: int


class LinkContentCheck(BaseModel):
    """``checks.content`` (``reproduction_links.py:319`` ``run_checks``): ran, or why not."""

    ran: bool
    order: str
    reason: str | None
    served: LinkServedRows | None = may_be_absent()
    ours_sha256: LinkContentHashes | None = may_be_absent()
    mistudio_sha256: LinkContentHashes | None = may_be_absent()
    ordered_match: bool | None = may_be_absent()
    unordered_match: bool | None = may_be_absent()
    passed: bool | None = may_be_absent()


class LinkConflictingKey(BaseModel):
    """A row key whose copies carry both classes (``key_labels.py:33`` ``summary``)."""

    row_key: str
    positive: int
    negative: int


class LinkConflicts(BaseModel):
    """``key_labels.py:33`` ``summary`` ``conflicting``."""

    count: int
    rows: int
    keys: list[LinkConflictingKey]


class LinkRowKeys(BaseModel):
    """``checks.row_keys`` (``reproduction_links.py`` ``create``, ``key_labels.summary``)."""

    ran: bool
    rows: int
    row_keys: int
    keys_with_copies: int
    conflicting: LinkConflicts
    passed: bool


class LinkChecks(BaseModel):
    """A link's stored checks (``reproduction_links.py:319`` ``run_checks``); a link stored before
    the checks has none of them."""

    row_count: LinkRowCount | None = may_be_absent()
    class_balance: LinkClassBalance | None = may_be_absent()
    content: LinkContentCheck | None = may_be_absent()
    level: str | None = may_be_absent()
    row_keys: LinkRowKeys | None = may_be_absent()


class LinkLastRoles(BaseModel):
    """Rows by the role of their last turn (``reproduction_links.py`` ``last_roles``)."""

    user: int
    assistant: int
    other: int


class LinkMiWorkbenchForm(BaseModel):
    """How miWorkbench scored the rows (``reproduction_links.py:538`` ``scoring_form``); a link
    stored before the render form was read carries only the first fields."""

    input_kinds: dict[str, int] = Field(description="Input kind -> rows (miWorkbench's kinds).")
    scope: str
    described_as: str
    template_hash: str | None = may_be_absent()
    max_length: int | str | None = may_be_absent(description="A number, or `not reported`.")
    render_form: dict[str, Any] | None = may_be_absent(
        description="miWorkbench's recorded render form, copied verbatim (its keys are miWorkbench's)."
    )
    render_form_recorded: bool | None = may_be_absent()
    render_form_source: str | None = may_be_absent()
    render_served: bool | None = may_be_absent()
    mistudio_render_served: bool | None = may_be_absent()


class LinkMiServerForm(BaseModel):
    """How miServer will score the rows (``reproduction_links.py:538`` ``scoring_form``)."""

    input_form: str
    described_as: str
    last_roles: LinkLastRoles | None = may_be_absent()


class LinkScoringForm(BaseModel):
    """``scoring_form`` (``reproduction_links.py:598`` ``scoring_form_out``): what
    ``scoring_form`` stored; ``scoring_form_out`` passes an empty one through as it is."""

    mistudio: LinkMiWorkbenchForm | None = may_be_absent()
    millm: LinkMiServerForm | None = may_be_absent()
    agreement: str | None = may_be_absent()
    reason: str | None = may_be_absent()
    token_ids_compared: bool | None = may_be_absent()
    note: str | None = may_be_absent(description="A stored description the run shows is wrong.")


class LinkEvidence(BaseModel):
    """The evidence a link names (``reproduction_links.py:845`` ``link_out``)."""

    report_sha256: str | None


class ReproductionLinkAnswer(BaseModel):
    """A reproduction link (``reproduction_links.py:845`` ``link_out``)."""

    id: str
    mistudio_base_url: str
    mistudio_probe_id: str
    mistudio_run_id: str | None
    probe_dataset_id: str
    evaluation_id: str | None
    view_name: str | None
    role: str
    version_id: str
    split: str
    input_column: str
    label_column: str
    label_mapping: dict[str, str] = Field(description="Label value -> class.")
    mistudio_auroc: float
    mistudio_ci: list[float]
    n_positive: int
    n_negative: int
    check_level: str
    checks: LinkChecks
    scoring_form: LinkScoringForm
    evidence: LinkEvidence
    created_by: str
    created_by_origin: Origin
    approval_id: (
        Annotated[str, code_set("src.services.approval_service.APPROVAL_ID_PATTERN")] | None
    )
    approved_by: str | None
    created_at: str | None
    used_by_label_runs: list[str]


class ReproductionLinkList(DetectorPaging):
    """``GET /reproduction-links`` (``endpoints/detector_sets.py:644``)."""

    items: list[ReproductionLinkAnswer]
