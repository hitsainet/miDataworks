"""Request, response and template bodies for feature 007 (FTDD 007 section 5.2; FTID 007 2.1).

Every request body is ``extra="forbid"``. A steering strength must be a finite number and never a
boolean (``true`` would become 1.0 silently; mirrors miServer FR-28.1.1), and a feature index may
appear once (miServer FR-28.1.6).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..models.generation import RUN_STATES as GENERATION_RUN_STATES
from ..models.minimal_pair_chain import CHAIN_STATES
from .answers_common import closed_enum
from .archive import ArchiveFields
from .behaviour import BehaviourKey
from .recipes import Substitution

#: ``detector`` only with mode ``minimal_pairs`` (009 FR-009.60) or a carrier mode (017).
TargetType = Literal["sft", "kto", "grpo_prompt", "dpo", "detector"]
#: 017 FR-017.14, FR-017.15: one carrier per plan row (slot: the text around a slot token;
#: instructed: the whole text from the row's planned cells).
CARRIER_MODES: frozenset[str] = frozenset({"carrier_slot", "carrier_instructed"})
RunMode = Literal[
    "standard", "steered_pairs", "minimal_pairs", "carrier_slot", "carrier_instructed"
]


def _not_bool(value: Any, name: str) -> Any:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not a boolean")
    return value


# --- templates ------------------------------------------------------------------------------


class RuleSetPin(BaseModel):
    """A stored rule-set version the template check runs (017 FR-017.16; 016's pin)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    version: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


#: 017 FR-017.16: what a template is checked against when it is saved (nothing is stored).
CheckRuleSets = Annotated[list[RuleSetPin], Field(default_factory=list, max_length=16)]
CheckPhrases = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=500)]],
    Field(default_factory=list, max_length=256),
]


class Sampling(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float = Field(0.8, ge=0.0, le=2.0)
    top_p: float = Field(1.0, gt=0.0, le=1.0)
    max_tokens: int = Field(512, gt=0, le=8192)


class TemplateBody(BaseModel):
    """A generation template: prompt text with ``{column}`` placeholders, sampling, structure."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=20_000)
    system: str | None = Field(None, max_length=20_000)
    sampling: Sampling = Field(default_factory=Sampling)
    structured_output: Literal["none", "json_schema"] = "none"
    json_schema: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _schema_when_structured(self) -> TemplateBody:
        if self.structured_output == "json_schema" and not self.json_schema:
            raise ValueError("structured_output json_schema needs a json_schema")
        if self.structured_output == "none" and self.json_schema is not None:
            raise ValueError("a json_schema is sent only with structured_output json_schema")
        return self


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120, pattern=r"^[a-z0-9][a-z0-9_./-]{0,119}$")
    kind: Literal["expand", "respond"]
    description: str | None = Field(None, max_length=2000)
    body: TemplateBody
    #: 017 FR-017.9: not part of ``content_hash``.
    behaviour_key: BehaviourKey | None = None
    #: 017 FR-017.16: refuse the template when a signal of these rule sets fires on it, or it
    #: holds one of these phrases (``slot_template_has_element``).
    check_rule_sets: CheckRuleSets
    check_phrases: CheckPhrases


class TemplateClone(BaseModel):
    """A clone keeps the source's ``behaviour_key`` unless the request names one (``null``
    clears it)."""

    model_config = ConfigDict(extra="forbid")

    body: TemplateBody | None = None
    description: str | None = Field(None, max_length=2000)
    behaviour_key: BehaviourKey | None = None
    check_rule_sets: CheckRuleSets
    check_phrases: CheckPhrases
    #: 017 FR-017.59: JSON Pointer substitutions into the body (``body`` if given, else the
    #: source's), applied in order.
    substitutions: list[Substitution] = Field(default_factory=list, max_length=200)


class TemplateOut(BaseModel):
    id: str
    name: str
    version: int
    ref: str
    kind: str
    description: str | None
    body: dict[str, Any]
    content_hash: str
    builtin: bool
    cloned_from: str | None
    behaviour_key: str | None = None
    used: bool
    placeholders: list[str]
    created_by: str
    created_by_origin: str
    created_at: datetime


class TemplateList(BaseModel):
    items: list[TemplateOut]
    total: int
    page: int
    limit: int


# --- steering settings ----------------------------------------------------------------------


class InlineFeature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    strength: float

    @field_validator("index", mode="before")
    @classmethod
    def _index_not_bool(cls, value: Any) -> Any:
        return _not_bool(value, "features[].index")

    @field_validator("strength", mode="before")
    @classmethod
    def _strength_not_bool(cls, value: Any) -> Any:
        return _not_bool(value, "features[].strength")

    @field_validator("strength")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("features[].strength must be a finite number")
        return value


class NoSteering(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["none"] = "none"


class ProfileSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["profile"]
    profile_name: str = Field(min_length=1, max_length=200)


class InlineSetting(BaseModel):
    """An inline set. ``sae_id`` is required here although miServer may infer it: without it the
    steering-set hash cannot be computed, and every response would be a hash mismatch
    (deviation from FTDD 007 section 5.2, recorded)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["inline"]
    sae_id: str = Field(min_length=1, max_length=100)
    features: list[InlineFeature] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _unique(self) -> InlineSetting:
        seen: set[int] = set()
        for feature in self.features:
            if feature.index in seen:
                raise ValueError(f"features lists index {feature.index} more than once")
            seen.add(feature.index)
        return self


class JlensProfileSetting(BaseModel):
    """026 FR-026.42 (R10): a J-Lens intervention profile ACTIVE in miServer (048), named by its
    id. miDataworks never activates it and sends no steering field for it: miServer applies its
    active profile, and every response must report exactly this profile in ``X-miLLM-Steering``."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["jlens"]
    profile_id: str = Field(min_length=1, max_length=100)


SteeringSetting = Annotated[
    NoSteering | ProfileSetting | InlineSetting | JlensProfileSetting,
    Field(discriminator="kind"),
]


# --- runs -----------------------------------------------------------------------------------


class TemplateMap(BaseModel):
    """017 TD-017.10: the respond template for each value of one plan column (genre, usually)."""

    model_config = ConfigDict(extra="forbid")

    column: str = Field(min_length=1, max_length=200)
    templates: dict[str, Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        min_length=1, max_length=256
    )


class CarrierCell(BaseModel):
    """One census cell (FR-017.17): what a top-up run generates for."""

    model_config = ConfigDict(extra="forbid")

    genre: str = Field(min_length=1, max_length=200)
    placement: str = Field(min_length=1, max_length=16)
    framing: str = Field(min_length=1, max_length=200)
    length_band: str = Field(min_length=1, max_length=200)


class RespondsTo(BaseModel):
    """017 FR-017.20: a top-up run answers the cells an earlier version came up short in."""

    model_config = ConfigDict(extra="forbid")

    version_id: str = Field(min_length=1, max_length=64)
    cells: list[CarrierCell] = Field(min_length=1, max_length=4096)


class GenerationRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: ``minimal_pairs`` (009 FR-009.60): one minimal edit per seed row, written into the prompt
    #: column of a ``detector`` dataset; the minimal-pair chain verifies each with a judge run.
    #: ``carrier_slot`` / ``carrier_instructed`` (017): one carrier per row of a carrier plan.
    mode: RunMode = "standard"
    input_version_id: str = Field(min_length=1, max_length=64)
    prompt_column: str = Field(min_length=1, max_length=200)
    seed_splits: list[str] = Field(min_length=1, max_length=32)
    #: Required except for a carrier mode, which takes every plan row (TD-017.9): there it may be
    #: left out, or must equal the plan rows the run takes.
    sample_size: int | None = Field(None, ge=1, le=100_000)
    seed: int | None = Field(None, ge=0, lt=2_147_483_648)
    n_responses: int = Field(1, ge=1, le=16)
    expand_template_id: str | None = Field(None, max_length=40)
    respond_template_id: str | None = Field(None, max_length=40)
    generator_setting: SteeringSetting = Field(default_factory=NoSteering)
    setting_a: SteeringSetting | None = None
    setting_b: SteeringSetting | None = None
    chosen_side: Literal["a", "b"] | None = None
    target_type: TargetType
    #: 017 FR-017.9, OQ-017-4 (a): recorded at start; authoritative over the derived list.
    behaviour_key: BehaviourKey | None = None
    #: 017 carrier modes only (TD-017.6, TD-017.10, FR-017.16, FR-017.20).
    generator_model_id: str | None = Field(None, min_length=1, max_length=200)
    template_map: TemplateMap | None = None
    rule_sets: list[RuleSetPin] = Field(default_factory=list, max_length=16)
    responds_to: RespondsTo | None = None

    @model_validator(mode="after")
    def _carrier_shape(self) -> GenerationRunCreate:
        carrier_fields = {
            name: getattr(self, name)
            for name in ("generator_model_id", "template_map", "responds_to")
            if getattr(self, name) is not None
        }
        if self.rule_sets:
            carrier_fields["rule_sets"] = self.rule_sets
        if self.mode not in CARRIER_MODES:
            if carrier_fields:
                raise ValueError(
                    f"{sorted(carrier_fields)} belong to the carrier modes (carrier_slot, "
                    "carrier_instructed)"
                )
            if self.sample_size is None:
                raise ValueError("sample_size is required (how many seed rows to draw)")
            return self
        if self.template_map is None or self.generator_model_id is None:
            raise ValueError(
                "a carrier run needs template_map (a respond template per value of a plan "
                "column) and generator_model_id (the model that writes the carriers)"
            )
        if self.expand_template_id is not None or self.respond_template_id is not None:
            raise ValueError(
                "a carrier run takes its templates from template_map, not expand_template_id "
                "or respond_template_id"
            )
        if self.n_responses != 1:
            raise ValueError("a carrier run writes one carrier per plan row")
        if self.target_type != "detector":
            raise ValueError("carriers build detector rows: target_type must be 'detector'")
        return self

    @model_validator(mode="after")
    def _mode_shape(self) -> GenerationRunCreate:
        if self.mode == "steered_pairs":
            if self.setting_a is None or self.setting_b is None:
                raise ValueError("a steered-pair run needs setting_a and setting_b")
            if self.chosen_side is None:
                raise ValueError("a steered-pair run needs chosen_side ('a' or 'b')")
            if self.n_responses != 1:
                raise ValueError("a steered-pair run generates one response per side")
            if self.respond_template_id is None:
                raise ValueError("a steered-pair run needs a respond template")
            if self.target_type != "dpo":
                raise ValueError("steered pairs build DPO rows: target_type must be 'dpo'")
        else:
            if self.setting_a is not None or self.setting_b is not None or self.chosen_side:
                raise ValueError("setting_a, setting_b and chosen_side belong to steered pairs")
        if self.mode == "minimal_pairs":
            if self.respond_template_id is None or self.expand_template_id is not None:
                raise ValueError("a minimal-pair run edits each seed: one respond template only")
            if self.n_responses != 1:
                raise ValueError("a minimal-pair run writes one counterpart per seed row")
            if self.target_type != "detector":
                raise ValueError(
                    "minimal pairs build detector rows: target_type must be 'detector'"
                )
        elif self.target_type == "detector" and self.mode not in CARRIER_MODES:
            raise ValueError(
                "a detector dataset takes generated rows only as minimal pairs or carriers"
            )
        if (
            self.mode not in CARRIER_MODES
            and self.expand_template_id is None
            and self.respond_template_id is None
        ):
            raise ValueError("name an expand template, a respond template, or both")
        if len(set(self.seed_splits)) != len(self.seed_splits):
            raise ValueError("seed_splits lists a split more than once")
        return self


class GenerationPlanIn(GenerationRunCreate):
    """``POST /generation-runs/plan`` only: a run's body plus ``assume_model`` (MCP gap G-b,
    2026-11-25). ``POST /generation-runs`` takes :class:`GenerationRunCreate`, which forbids it, so
    a run is never started on an assumption."""

    #: Plan as if this model were resident in miServer: it must be the model the run needs (the
    #: generation role's, or a carrier run's ``generator_model_id``). The plan then makes every
    #: check it can without the model and lists the ones it skipped (``PlanOut.assumption``).
    assume_model: str | None = Field(None, min_length=1, max_length=200)


class HeldOutStatus(BaseModel):
    present: bool
    splits: list[str]
    origin_version_id: str | None
    next_step: dict[str, Any] | None = None


class SnapshotOut(BaseModel):
    side: str
    kind: str
    profile_id: str | None
    profile_name: str | None
    profile_updated_at: str | None
    intensity: float | None
    model_id: str | None
    sae_id: str | None
    layer: int | None
    features: list[list[float]]
    sent_features: list[list[float]]
    set_hash: str | None
    snapshot_hash: str | None = None


class PlanOut(BaseModel):
    """``POST /generation-runs/plan``: guards passed, counts and identities; nothing written."""

    mode: str
    target_type: str
    held_out: HeldOutStatus
    seed_rows_available: int
    seed_rows_selected: int
    responses_per_prompt: int
    expected_requests: int
    stages: list[str]
    engine_path: str
    server_kind: str
    resident_model: str | None
    #: The revision of the RUN's model (``model_revision_of``: the generation role's model, or a
    #: carrier run's ``generator_model_id``), never ``resident_model``'s unless they are the same
    #: model. None: not reported (P-13).
    model_revision: str | None
    #: MCP gap W3-b (2026-11-26): whose revision ``model_revision`` is, and where it was read:
    #: ``resident`` (the loaded row), ``listed`` (miServer's listed row of that name, the row it will
    #: load), ``endpoint`` (TEI ``/info``), or None when no revision is reported.
    model_revision_of: str | None = None
    model_revision_source: Literal["resident", "listed", "endpoint"] | None = None
    generation_endpoint: dict[str, Any]
    snapshots: list[SnapshotOut]
    differing_index: int | None
    generator_identities: list[dict[str, str]]
    judge_identity: dict[str, str] | None
    independence: Literal["independent", "not_checked"]
    pinned_expected: bool | None
    warnings: list[dict[str, Any]]
    #: 017 carrier modes: the generator, the template per plan value, the slot rule and the top-up.
    carrier: dict[str, Any] | None = None
    #: 017 FR-017.19: rows, and run hours at the rate measured for this behaviour and generator
    #: (``rows_per_run_hour`` null = "not measured", never zero).
    estimate: dict[str, Any] | None = None
    #: MCP gap G-b (2026-11-25): what a plan with ``assume_model`` assumed and which checks it
    #: could not make without the model resident; null when nothing was assumed. When ``assumed``,
    #: also ``revision`` and ``revision_source`` (MCP gap W3-b): the assumed model's OWN revision
    #: from miServer's listed row (``listed``), or null and null when miServer lists none.
    assumption: dict[str, Any] | None = None


class RunTiming(BaseModel):
    """When the run happened, from its own row and its jobs' start and completion times.

    ``queued_at`` is when the run was created; ``started_at`` when its first job began work;
    ``finished_at`` the run's ``completed_at`` (set for every terminal state). ``active_seconds``
    sums the jobs' working spans, so a resumed run does not count the gap between attempts."""

    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    queued_seconds: float | None
    total_seconds: float | None
    active_seconds: float | None
    attempts: int


class NamedVersion(BaseModel):
    """A version by the name people use: its dataset's name and its number (the id is secondary)."""

    id: str
    dataset_id: str
    dataset_name: str
    number: int
    created_at: datetime | None = None


class TemplateRef(BaseModel):
    id: str
    name: str
    version: int
    kind: str
    description: str | None
    #: The template's sampling (temperature, top_p, max_tokens) as it was sent for every row.
    sampling: dict[str, Any] | None = None


class CarrierTemplate(BaseModel):
    """017 FTASKS 17.8 (c): one entry of a carrier run's ``template_map`` by name: the plan
    value, the template that writes its rows (``None`` when the template row is gone; its id
    stays)."""

    value: str
    template_id: str
    template: TemplateRef | None = None


class RunProgress(BaseModel):
    """017 FTASKS 17.8 (a): the unfinished run's job progress (what the Operations drawer
    reads): ``percent`` 0-100 and the job's message, e.g. "17800 of 21900 prompts done."."""

    job_id: str
    percent: float
    message: str | None = None


class RunBehaviour(BaseModel):
    """The behaviour a run's data is for, and where that was found (015 behaviour key).

    ``source`` names the record that says so: a detector set built from the run's dataset (its
    behaviour key and what a positive label means), or the rubric of the minimal-pair chain the run
    belongs to. ``key`` is ``None`` when that record has no behaviour key set yet."""

    key: str | None
    meaning: str | None
    #: ``run``: the key recorded on the run at start (017 OQ-017-4 (a)), authoritative.
    source: Literal["run", "detector_set", "rubric"]
    source_id: str
    source_name: str


class ChainRef(BaseModel):
    """The minimal-pair chain a run is the generate stage of (009)."""

    id: str
    state: str = closed_enum(CHAIN_STATES)
    stage: str
    rubric_id: str | None
    rubric_name: str | None
    flip_from: str | None
    flip_to: str | None
    pair_version: NamedVersion | None


class GenerationRunOut(ArchiveFields):
    id: str
    mode: str
    target_type: str
    state: str = closed_enum(GENERATION_RUN_STATES)
    input_version_id: str
    held_out_origin_version_id: str
    held_out_splits: list[str]
    prompt_column: str
    seed_splits: list[str]
    sample_size: int
    seed: int
    n_responses: int
    expand_template_id: str | None
    respond_template_id: str | None
    stages: list[str]
    generation_endpoint: dict[str, Any]
    server_kind: str
    generator_identities: list[dict[str, Any]]
    judge_identity: dict[str, Any] | None
    independence_checked_at: datetime | None
    chosen_side: str | None
    engine_path: str
    steering_supported: bool
    pinned: bool | None
    revision_reported: bool | None
    model_revision: str | None
    failure_reason: str | None
    error: dict[str, Any] | None
    warnings: list[dict[str, Any]]
    counts: dict[str, Any]
    snapshots: list[SnapshotOut]
    started_by: str
    started_by_origin: str
    created_at: datetime
    completed_at: datetime | None
    job_ids: list[str]
    current_job_id: str | None
    room: str
    resumable: bool
    #: At-a-glance context (operator request 2026-10-21): when, what for, from what, and what it
    #: produced. Read from rows that already exist; ``None`` or empty when there is nothing to say.
    timing: RunTiming | None = None
    input_version: NamedVersion | None = None
    expand_template: TemplateRef | None = None
    respond_template: TemplateRef | None = None
    behaviour: RunBehaviour | None = None
    behaviours: list[RunBehaviour] = Field(default_factory=list)
    #: 017 FR-017.9 (OQ-017-4 (a)): the key recorded at start. When set it is ``behaviour``; when
    #: a derived record names another key, ``behaviour_note`` names both (nothing is changed).
    behaviour_key: str | None = None
    behaviour_note: str | None = None
    #: 017 carrier modes (FR-017.14 - FR-017.20); null for the older modes.
    generator_model_id: str | None = None
    template_map: dict[str, Any] | None = None
    #: 017 FTASKS 17.8 (c): ``template_map`` with each template by name, in value order.
    carrier_templates: list[CarrierTemplate] = Field(default_factory=list)
    #: 017 FTASKS 17.8 (a): the current job's progress while the run is unfinished, else None.
    progress: RunProgress | None = None
    slot_token: str | None = None
    #: 017 TD-017.12: the width the run recorded at start and keeps on resume (a setting).
    requests_in_flight: int = 1
    #: FU-7a gap (ac): requests in flight now: that width while the run is running, else 0.
    requests_in_flight_now: int = 0
    responds_to: dict[str, Any] | None = None
    minimal_pair_chain: ChainRef | None = None
    candidate_versions: list[NamedVersion] = Field(default_factory=list)
    approval_id: str | None = None


class GenerationRunList(BaseModel):
    items: list[GenerationRunOut]
    total: int
    page: int
    limit: int


class RecordOut(BaseModel):
    stage: str
    record_index: int
    seed_position: int
    row_key: str | None
    seed_row_key: str
    prompt_row_key: str
    response_index: int
    side: str | None
    template_id: str | None
    model_id: str | None
    model_revision: str | None
    requested_set_hash: str | None
    reported_steering: str | None
    steering_check: str
    check_reasons: list[str]
    seed_sent: int | None
    seed_confirmed: bool | None
    latency_ms: int | None
    finish_reason: str | None
    outcome: str
    reason_code: str | None
    chunk_index: int
    prompt: str | None = None
    text: str | None = None
    #: FU-7a (2026-11-27): a slot carrier's garbled copies of the token as written, when ``text``
    #: holds the canonical token in their place; null on every other record.
    slot_repaired_from: list[str] | None = None
    #: FU-7a gap (t), only with ``messages=true``: the chat messages this record's request sent,
    #: rendered from its template and its seed row as the run rendered them.
    messages: list[dict[str, Any]] | None = None
    #: W3-d: a request skipped for the endpoint's failure is sent again on resume as a NEW record
    #: (records are append-only). ``attempt`` is 0 for a request's first record, 1 for its first
    #: retry ...; ``retry_of`` names the record a retry supersedes, ``superseded_by`` the retry
    #: that superseded this one (the run's counts read only the latest attempt).
    attempt: int = 0
    retry_of: int | None = None
    superseded_by: int | None = None


class RecordPage(BaseModel):
    items: list[RecordOut]
    total: int
    page: int
    #: Why ``messages`` is null on the items of a ``messages=true`` read, when it is.
    messages_note: str | None = None
    limit: int


class PairOut(BaseModel):
    prompt_row_key: str
    pair_index: int
    record_index_a: int
    record_index_b: int
    chosen_side: str
    shared_seed: int
    prompt: str | None = None
    text_a: str | None = None
    text_b: str | None = None
    steering_a: str | None = None
    steering_b: str | None = None


class PairPage(BaseModel):
    items: list[PairOut]
    total: int
    page: int
    limit: int


class OutcomeCounts(BaseModel):
    """A group's records by outcome (MCP gap W3-a, 2026-11-26). A ``generated`` record is a
    kept one: it becomes a candidate row. ``kept_share`` is ``generated / records``, or None for
    an empty group. ``reasons`` counts each discard or skip reason code."""

    records: int
    generated: int
    discarded: int
    skipped: int
    kept_share: float | None
    reasons: dict[str, int] = Field(default_factory=dict)


class TemplateBreakdown(OutcomeCounts):
    stage: str
    template_id: str | None
    template_name: str | None = None
    template_version: int | None = None


class ValueBreakdown(OutcomeCounts):
    stage: str
    #: The seed row's value of ``column`` (``null`` when the row holds none).
    value: str | None


class GenerationBreakdownOut(BaseModel):
    """``GET /generation-runs/{run_id}/breakdown`` (MCP gap W3-a, 2026-11-26): a run's records
    counted by outcome per template and per value of one input column, with no row text. Counted
    from the records the database holds, so it agrees with the run's own ``counts``."""

    run_id: str
    mode: str
    state: str
    by_template: list[TemplateBreakdown]
    #: The input column the values are read from: the request's ``column``, else the run's
    #: ``template_map.column`` (a carrier run's genre), else None.
    column: str | None = None
    #: Where each record's value came from: ``seeds`` (the run's own seeds file, the values it
    #: sent), or ``input_version`` (the input version's row with the seed's row key: the copy with
    #: the lowest occurrence, the run's own seeding rule). None when no column is broken down.
    column_read_from: Literal["seeds", "input_version"] | None = None
    by_value: list[ValueBreakdown] | None = None
    #: Why ``by_value`` is None, when it is.
    by_value_note: str | None = None


# --- compare, independence, preview -----------------------------------------------------------


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    setting_a: SteeringSetting
    setting_b: SteeringSetting


class CompareOut(BaseModel):
    one_axis: bool
    differing: list[dict[str, Any]]
    differing_index: int | None
    not_comparable: list[str]
    snapshots: list[SnapshotOut]
    message: str
    code: str | None


class IndependenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["standard", "steered_pairs", "minimal_pairs"] = "standard"
    generator_setting: SteeringSetting = Field(default_factory=NoSteering)
    setting_a: SteeringSetting | None = None
    setting_b: SteeringSetting | None = None
    #: 017 FR-017.42: ``classifier`` compares the classifier role with the generators of
    #: ``generator_run_ids`` (their recorded identities), instead of the judge with the generation
    #: endpoint's settings.
    role: Literal["judge", "classifier"] = "judge"
    generator_run_ids: list[str] | None = Field(None, min_length=1, max_length=64)


class IndependenceOut(BaseModel):
    #: None: not decided (no judge configured; a classifier that does not disclose its model).
    independent: bool | None
    judge_identity: dict[str, str] | None
    generator_identities: list[dict[str, str]]
    conflicts: list[dict[str, Any]]
    inherited_from: str | None
    message: str
    #: 017 FR-017.42: which role was compared, and for the classifier what its endpoint discloses
    #: (``model_id`` "not reported" when it names no model a generator could be compared with).
    role: str = "judge"
    classifier_identity: dict[str, str] | None = None
    disclosed: bool | None = None


class PreviewRequest(BaseModel):
    """Either bare ``prompts`` (a template that reads only ``{prompt}``), or REAL seed rows of a
    version (``input_version_id`` + ``prompt_column`` + ``seed_splits``), chosen and rendered the
    way a run chooses and renders them. A preview never renders a placeholder empty."""

    model_config = ConfigDict(extra="forbid")

    prompts: list[str] | None = Field(None, min_length=1, max_length=5)
    input_version_id: str | None = Field(None, min_length=1, max_length=64)
    prompt_column: str | None = Field(None, min_length=1, max_length=200)
    seed_splits: list[str] | None = Field(None, min_length=1, max_length=32)
    #: Seed rows to draw (default: the preview's maximum); rows mode only.
    sample_size: int | None = Field(None, ge=1, le=5)
    respond_template_id: str | None = Field(None, max_length=40)
    setting: SteeringSetting = Field(default_factory=NoSteering)
    #: The sampling seed and, in rows mode, the seed-row selection seed (as a run's ``seed``).
    seed: int | None = Field(None, ge=0, lt=2_147_483_648)

    @field_validator("prompts")
    @classmethod
    def _non_empty(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        if any(not p.strip() for p in value):
            raise ValueError("each prompt needs text")
        if any(len(p) > 20_000 for p in value):
            raise ValueError("a prompt is longer than 20,000 characters")
        return value

    @model_validator(mode="after")
    def _one_source(self) -> PreviewRequest:
        rows = self.input_version_id is not None
        if rows == (self.prompts is not None):
            raise ValueError("give either prompts or input_version_id (seed rows), not both")
        if rows and (self.prompt_column is None or self.seed_splits is None):
            raise ValueError("a preview from seed rows needs prompt_column and seed_splits")
        if not rows and (
            self.prompt_column is not None
            or self.seed_splits is not None
            or self.sample_size is not None
        ):
            raise ValueError("prompt_column, seed_splits and sample_size need input_version_id")
        return self


class PreviewItem(BaseModel):
    prompt: str
    #: The seed row's key, in a preview drawn from seed rows; ``None`` for a bare prompt.
    row_key: str | None = None
    text: str | None
    model: str | None
    finish_reason: str | None
    reported_steering: str | None
    steering_check: str
    check_reasons: list[str]
    seed_sent: int | None
    seed_confirmed: bool | None
    latency_ms: int | None
    error: str | None


class PreviewOut(BaseModel):
    items: list[PreviewItem]
    snapshot: SnapshotOut
    server_kind: str
    model_id: str
    stopped_early: bool
    #: The seed that chose the seed rows (rows mode), so the same rows can be drawn again.
    selection_seed: int | None = None


class CandidateBuildRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int | None = Field(None, ge=0, lt=2_147_483_648)


# --- diversity ------------------------------------------------------------------------------


class DiversityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str | None = Field(None, min_length=1, max_length=200)
    #: 017 FR-017.47: break the report down by these columns (``generator``, ``genre`` ...).
    breakdown_by: list[str] | None = Field(None, min_length=1, max_length=4)


class DiversityAccepted(BaseModel):
    job_id: str
    room: str
    column: str
    existing_report_id: str | None = None


class DiversityReportOut(BaseModel):
    id: str
    version_id: str
    reference_version_id: str | None
    column: str
    method_hash: str
    #: 1 for reports written before 2026-10-19 (single-split positive control), 2 since
    #: (``split_half_calibration_v2``), 3 when the largest share reads a refit on both samples'
    #: distinct texts (``union_distinct_refit_v1``, proposed 2026-10-19); read from ``method``,
    #: where a v1 report has no such field.
    method_version: int
    method: dict[str, Any]
    splits: list[str]
    sample_size: int
    seed: int
    embedding_identity: dict[str, Any] | None
    clustering: dict[str, Any]
    figures: dict[str, Any]
    checks: list[dict[str, Any]]
    verdict: str
    reason: str | None
    job_id: str | None
    created_by: str
    created_by_origin: str
    created_at: datetime
