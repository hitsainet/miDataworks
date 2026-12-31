"""The answers of feature 002's version read routes (``api/v1/endpoints/versions.py``) that build a
dict, documented only (023 FTASKS 4.6; DW3: nothing here is enforced at run time).

``POST /versions`` and ``GET /versions/{version_id}/manifest`` are not here (FTASKS 5.4).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from ..models.enums import EventKind, VersionState
from .answers_common import literal_of, may_be_absent
from .recipes import ValidationOut
from .versions import VERSION_IDENTITY, VersionOut, WspMarkOut

# --- POST /versions/plan (services/build_plan_service.py) ----------------------------------


class PlanColumnRolesError(BaseModel):
    """Why the column roles could not be set (``services/build_plan_service.py:200``)."""

    code: str
    message: str


class PlanBindingsError(BaseModel):
    """A binding the build would refuse (``services/build_plan_service.py`` ``resolve_bindings``;
    MCP gap W3-c): ``binding_not_found`` or ``binding_incomplete`` with the refusal's details."""

    code: str
    message: str
    #: The refusal's own details (keys are the refusal's).
    details: dict[str, Any] | None


class PlanCountedStep(BaseModel):
    """A labelling step that counts against the agent window (``build_plan_service.py:213``)."""

    step: int
    operator: str
    why: str


class PlanLabelling(BaseModel):
    """The agent labelling window (``services/build_plan_service.py:211``)."""

    counted_steps: list[PlanCountedStep]
    rows_per_step: int
    rows_counted: int
    scope: str | None
    window_hours: int
    window_total_now: int
    threshold: int
    agent_needs_approval: bool
    approval_action: Literal["agent_label_rows"]
    rule: str


class PlanRefusal(BaseModel):
    """The balancer's refusal (``services/build_plan_service.py:138``)."""

    code: str
    message: str


class PlanCell(BaseModel):
    """One (value x label) cell (``services/curation/cells.py:151``)."""

    value: str
    label: str
    before: int
    after: int


class PlanSmallestCell(BaseModel):
    """The cell that sets the cap (``services/build_plan_service.py:146``)."""

    value: str
    label: str


class PlanBalancer(BaseModel):
    """One ``cell_balancer`` step (``services/build_plan_service.py:89`` ``_balancer``)."""

    step: int
    column: str
    label_column: str
    rule: str
    computable: bool
    reason: str | None = may_be_absent(description="Only when it cannot be computed.")
    refused: PlanRefusal | None = may_be_absent(description="Only when the balancer refuses.")
    exact: bool | None = may_be_absent()
    cap: int | None = may_be_absent()
    smallest_cell: PlanSmallestCell | None = may_be_absent()
    rows_in: int | None = may_be_absent()
    rows_kept: int | None = may_be_absent()
    rows_dropped: int | None = may_be_absent()
    #: "value|label" -> the cell (values and labels are data).
    cells: dict[str, PlanCell] | None = may_be_absent()
    note: str | None = may_be_absent()


class BuildPlanAnswer(BaseModel):
    """``POST /versions/plan`` (``services/build_plan_service.py:182`` ``plan_build``)."""

    dataset_id: str
    recipe_revision_id: str
    valid: bool
    validation: ValidationOut
    rows_in: int
    #: column -> its role (column names are data); null when the roles could not be set.
    column_roles: dict[str, str] | None
    column_roles_error: PlanColumnRolesError | None = may_be_absent()
    #: Only when a requested binding cannot be resolved; ``valid`` is then false (W3-c).
    bindings_error: PlanBindingsError = may_be_absent()
    labelling: PlanLabelling
    balancers: list[PlanBalancer]
    writes: str


# --- GET /versions/{version_id}/crosstab (services/version_crosstab.py) --------------------


class CrosstabSplit(BaseModel):
    """One split's totals (``services/version_crosstab.py:94``)."""

    name: str
    rows: int
    rows_recorded: int
    combinations: int
    columns_absent: list[str]


class CrosstabCell(BaseModel):
    """One combination (``services/version_crosstab.py:103``)."""

    split: str
    #: column -> its value (columns are the ones asked for; a value keeps its column's type).
    values: dict[str, Any]
    rows: int


class CrosstabAnswer(BaseModel):
    """``GET /versions/{version_id}/crosstab`` (``services/version_crosstab.py:121``)."""

    version_id: str
    columns: list[str]
    split: str | None
    splits: list[CrosstabSplit]
    rows_total: int
    cells_total: int
    cells: list[CrosstabCell]
    cap: int
    truncated: bool
    order: str
    reads: str


# --- POST /versions/{version_id}/splits/{split}/download-url -------------------------------


class SplitDownloadUrl(BaseModel):
    """A signed split download (``services/split_download.py:122`` ``mint``)."""

    url: str
    path: str
    absolute: bool
    expires_at: int
    version_id: str
    split: str
    rows: int
    columns: list[str] | None
    format: Literal["parquet", "jsonl"]
    #: What the link's bytes are (``split_download._served``, FU-7a gaps (x), (af)).
    served: Literal["version_file", "published_file", "projection"]
    #: Known for a whole file; None for a projection or JSON Lines (written at fetch time).
    sha256: str | None
    bytes: int | None
    file_columns: list[str] | None
    #: Only when the link serves a publish's file.
    publish_id: str = may_be_absent()
    build_id: str = may_be_absent()
    repo_path: str = may_be_absent()
    note: str | None


# --- row history, drop log, events (services/lineage_service.py) ---------------------------


class RowPresence(BaseModel):
    """Where a row is in the version (``services/lineage_service.py:252`` ``_present``)."""

    version_id: str
    split: str | None
    occurrence: int | None
    source_id: str | None
    source_locator: str | None
    origin: str | None
    parent_keys: list[str] | None


class RowTrailStep(BaseModel):
    """One step of a row's history (``services/lineage_service.py:316`` ``_describe``)."""

    version_id: str
    version_number: int
    step_index: int
    operator: str | None
    operator_version: str | None
    kind: literal_of(k.value for k in EventKind)  # type: ignore[valid-type]
    from_key: str
    to_key: str | None
    reason_code: str
    reason: str
    statistic_name: str | None
    statistic_value: float | None
    statistic_text: str | None
    #: The step's threshold as its operator recorded it (keys are the operator's).
    threshold: dict[str, Any] | None


class RowOriginGenerated(BaseModel):
    """A generated row's origin (``services/lineage_service.py:309``, ``:393``)."""

    generated: Literal[True]
    parent_keys: list[str] | None


class RowOriginSource(BaseModel):
    """A source row's origin (``services/lineage_service.py:310``, ``:395``)."""

    source_id: str | None
    source_locator: str | None


class RowHistoryResult(BaseModel):
    """One row's history (``services/lineage_service.py:400`` ``row_history``)."""

    row_key: str
    status: Literal["present", "dropped", "not_found"]
    present_in: list[RowPresence]
    dropped_at: RowTrailStep | None
    trail: list[RowTrailStep]
    origin: RowOriginGenerated | RowOriginSource | None
    searched: list[str]
    version_deleted: bool


class RowHistoryAnswer(BaseModel):
    """``GET /versions/{version_id}/rows/history`` (``services/lineage_service.py:506``, ``:513``)."""

    query: str | None
    results: list[RowHistoryResult]
    searched: list[str] | None = may_be_absent(description="Only on a text search.")


class DropReasonValue(BaseModel):
    """One value a reason names, with its count (``services/step_ingest.py`` ``reason_values``)."""

    value: str
    count: int
    example: str | None


class DropReason(BaseModel):
    """A step's drops or changes for one reason (``services/step_ingest.py:246``)."""

    kind: Literal["dropped", "changed"]
    reason_code: str
    count: int
    example: str | None
    #: FU-7a gap (l): the values the reason names, when two to ``REASON_VALUES_LISTED`` (20);
    #: above that only ``values_count``; neither when one value (its example names it).
    values: list[DropReasonValue] = may_be_absent()
    values_count: int = may_be_absent()


class DropStep(BaseModel):
    """One operator step of the drop log (``services/version_finalize.py:294``)."""

    step_index: int
    operator: str | None
    operator_version: str | None
    reused: bool
    rows_in: int
    rows_out: int
    dropped: int
    changed: int
    added: int
    split_assigned: int
    reasons: list[DropReason]


class DropLogAnswer(BaseModel):
    """``GET /versions/{version_id}/drop-log`` (``services/lineage_service.py:523``)."""

    version_id: str
    total_rows: int
    steps: list[DropStep]


class RowEventOut(BaseModel):
    """One row event (``services/lineage_service.py:221`` ``_row_dict``, plus ``step_index``)."""

    row_key: str
    occurrence: int
    new_row_key: str | None
    kind: literal_of(k.value for k in EventKind)  # type: ignore[valid-type]
    reason_code: str
    reason: str
    statistic_name: str | None
    statistic_value: float | None
    statistic_text: str | None
    #: The step's threshold as its operator recorded it (keys are the operator's).
    threshold: dict[str, Any] | None
    parent_keys: list[str] | None
    execution_id: str
    step_index: int


class RowEventsPage(BaseModel):
    """``GET /versions/{version_id}/events`` (``services/lineage_service.py:548``, ``:576``)."""

    items: list[RowEventOut]
    total: int
    page: int
    limit: int


# --- GET /versions/{version_id}/lineage (services/lineage_service.py:129) ------------------


class LineageSourceInput(BaseModel):
    """A source input (``services/version_build_service.py:88`` canonical, ``lineage_service.py:134``)."""

    kind: Literal["source"]
    source_id: str
    revision: str | None = may_be_absent(description="A Hugging Face source's pin.")
    content_hash: str | None = may_be_absent(description="An upload's pin.")
    display_name: str | None
    licence_display: str | None


class LineageVersionInput(BaseModel):
    """A version input (``services/version_build_service.py:109`` canonical, ``lineage_service.py:139``)."""

    kind: Literal["version"]
    version_id: str
    manifest_sha256: str
    number: int | None
    state: str | None


LineageInput = Annotated[LineageSourceInput | LineageVersionInput, Field(discriminator="kind")]


class LineageChild(BaseModel):
    """A version built from this one (``services/lineage_service.py:179``)."""

    version_id: str
    number: int
    state: literal_of(s.value for s in VersionState)  # type: ignore[valid-type]
    relation: Literal["taught_rules_to", "input_of"]


class LineageRuleSource(BaseModel):
    """A version whose labels taught this version's rules (``services/lineage_service.py:188``)."""

    version_id: str
    number: int


class LineageStep(BaseModel):
    """One step of the build (``services/lineage_service.py:190``)."""

    index: int
    execution_id: str
    kind: str
    operator: str | None
    operator_version: str | None
    identity: str
    reused: bool
    step_seed: int | None
    rows_in: int | None
    rows_dropped: int | None
    rows_changed: int | None
    rows_added: int | None


class LineageBalancingWarning(BaseModel):
    """The label-balancing warning (``services/curation/label_balance.py:25``)."""

    code: str
    message: str


class LineageLabelBalancing(BaseModel):
    """A label-balancer step here or in an ancestor (``services/curation/label_balance.py:135``)."""

    version_id: str
    version_number: int
    inherited: bool
    step_index: int
    operator_version: str | None
    label_column: str
    rows_dropped: int | None
    warning: LineageBalancingWarning


class StoredSplit(BaseModel):
    """A split as the version stores it (``services/version_finalize.py:560``): the optional keys
    are written only when they apply."""

    name: str
    held_out: bool
    rows: int
    bytes: int
    file_sha256: str
    logical_digest: str
    path: str
    declared_empty: bool | None = may_be_absent()
    #: What directed a value-directed held-out split (``held_out_proof.py:96`` ``as_dict``), as
    #: ``SplitOut.directed_by`` publishes it.
    directed_by: dict[str, Any] | None = may_be_absent()
    #: The disjointness proof (``held_out_proof.py:170`` ``as_dict``), as ``SplitOut.proof``.
    proof: dict[str, Any] | None = may_be_absent()
    wsp: WspMarkOut | None = may_be_absent()
    #: 026: the declared J-Lens mark finalize stored (``SplitOut.jlens``).
    jlens: dict[str, Any] | None = may_be_absent()


class LineageAnswer(BaseModel):
    """``GET /versions/{version_id}/lineage`` (``services/lineage_service.py:170``)."""

    version_id: str
    inputs: list[LineageInput]
    label_balancing: list[LineageLabelBalancing]
    parent_version_id: str | None
    children: list[LineageChild]
    rule_sources: list[LineageRuleSource]
    steps: list[LineageStep]
    held_out_origin_version_id: str | None
    recipe_hash: str
    recipe_revision_id: str
    seed: int
    rowkey_scheme: str
    splits: list[StoredSplit]


# --- GET /versions/{version_id}/compare (services/compare_service.py) ----------------------


class CompareSide(BaseModel):
    """One side of a comparison (``services/compare_service.py:325``)."""

    id: str
    number: int
    total_rows: int


class CompareLabelBalance(BaseModel):
    """One label column's counts on each side (``services/compare_service.py:263``)."""

    #: label value -> rows (values are data).
    a: dict[str, int]
    b: dict[str, int]


class CompareSplit(BaseModel):
    """One split on each side (``services/compare_service.py:279``)."""

    split: str
    rows_a: int
    rows_b: int
    difference: int
    #: label column -> its counts on each side (column names are data).
    label_balance: dict[str, CompareLabelBalance]


class CompareKeys(BaseModel):
    """Row keys added, removed, kept and changed (``services/compare_service.py:248``)."""

    added: int
    removed: int
    kept: int
    changed: int
    n_a: int
    n_b: int


class CompareDrop(BaseModel):
    """Drops for one (operator, reason) on each side (``services/compare_service.py:151``)."""

    operator: str
    reason_code: str
    a: int
    b: int
    difference: int


class CompareHistogram(BaseModel):
    """A length or numeric column (``services/compare_service.py:78`` ``_histogram``)."""

    column: str
    kind: Literal["length", "numeric"]
    bins: list[float]
    a: list[int]
    b: list[int]
    n_a: int
    n_b: int


class CompareTopValues(BaseModel):
    """A categorical column (``services/compare_service.py:109`` ``_top_values``)."""

    column: str
    kind: Literal["categorical"]
    values: list[str]
    #: value -> rows ("other" for the rest; values are data).
    a: dict[str, int]
    b: dict[str, int]
    n_a: int
    n_b: int


CompareDistribution = Annotated[CompareHistogram | CompareTopValues, Field(discriminator="kind")]


class VersionCompareAnswer(BaseModel):
    """``GET /versions/{version_id}/compare`` (``services/compare_service.py:324``, plus
    ``cached`` at ``:212``, ``:220``)."""

    version_a: CompareSide
    version_b: CompareSide
    splits: list[CompareSplit]
    keys: CompareKeys
    drop_log: list[CompareDrop]
    distributions: list[CompareDistribution]
    cached: bool


def _version_fields_answer() -> type[BaseModel]:
    """``GET /versions/{id}?fields=…`` (FU-7a MCP gap (e), ``endpoints/versions.py`` ``select_fields``):
    ``VersionOut`` trimmed to the named fields plus ``VERSION_IDENTITY``. Derived from
    ``VersionOut`` itself, so a field added there is accepted here too: the identity fields are
    required, every other one may be absent."""
    fields: dict[str, Any] = {}
    for name, info in VersionOut.model_fields.items():
        if name in VERSION_IDENTITY:
            fields[name] = (info.annotation, info)
        else:
            fields[name] = (
                info.annotation,
                (
                    may_be_absent(description=info.description)
                    if info.description
                    else may_be_absent()
                ),
            )
    model: type[BaseModel] = create_model(
        "VersionFieldsAnswer",
        __doc__=_version_fields_answer.__doc__,
        __module__=__name__,
        **fields,
    )
    return model


VersionFieldsAnswer = _version_fields_answer()
