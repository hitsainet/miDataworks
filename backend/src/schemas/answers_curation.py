"""The answers of feature 004's curation routes (``api/v1/endpoints/curation.py``), documented
only (023 FTASKS 4.2; DW3: nothing here is enforced at run time).

Each model describes the dict a route or the service behind it builds today; the docstrings name
where. ``params`` of a stored report is a map: its keys are the report's identity parameters,
which differ by kind and gain a key only when that option was asked for (``audit_params``,
``leakage_params``), so the same route stores different key sets.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..models.curation import LevelAction, ReportKind, ReportState
from ..services.curation.trl_rules import TARGET_TYPES
from .answers_common import NextStep, literal_of, may_be_absent

# --- shared pieces --------------------------------------------------------------------------


#: One ``{tool, args, why}`` step: the shared model (``answers_common.NextStep``).
CurationNextStep = NextStep


class CompactOmittedItem(BaseModel):
    """The marker ``core/compact.py:34`` appends to a list a summary cut."""

    model_config = ConfigDict(populate_by_name=True)

    omitted: int = Field(alias="_omitted", description="How many entries were left out.")
    ask: str


class CompactOmittedKeys(BaseModel):
    """The value ``core/compact.py:29`` puts under ``_omitted`` in an object a summary cut."""

    keys: int
    ask: str


# --- version checks (POST /versions/{version_id}/checks) -----------------------------------


class VersionCheckStarted(BaseModel):
    """``POST /versions/{version_id}/checks`` (``endpoints/curation.py:232``): the job started."""

    job_id: str
    room: str
    operator: str = Field(description="The check operator as name@version.")
    next: CurationNextStep
    next_steps: list[CurationNextStep]


# --- stored reports (report_out, endpoints/curation.py:69) ---------------------------------


class ReportInputOut(BaseModel):
    """One input of a report (``services/curation/codes.py:50`` ``ReportInput.as_dict``)."""

    version_id: str
    split: str | None = may_be_absent()
    role: str | None = may_be_absent()


class ReportArtefact(BaseModel):
    """A file a report wrote (``services/curation/leakage_service.py:350``)."""

    name: str
    path: str
    sha256: str
    rows: int


class _ReportFields(BaseModel):
    """The fields of ``report_out`` (``endpoints/curation.py:69``) other than ``result``."""

    id: str
    #: The curation routes answer the curation kinds only: the J-Lens token check (026, 0053) is
    #: answered by its own route (phase 3), never through ``report_out`` here.
    kind: literal_of(  # type: ignore[valid-type]
        k.value for k in ReportKind if k is not ReportKind.JLENS_TOKEN_CHECK
    )
    state: literal_of(s.value for s in ReportState)  # type: ignore[valid-type]
    operator: str = Field(description="The report operator as name@version.")
    #: The report's identity parameters: keys differ by kind and by which options were asked.
    params: dict[str, Any]
    inputs: list[ReportInputOut]
    seed: int
    artefacts: list[ReportArtefact]
    job_id: str | None
    started_by: str
    completed_at: str | None


class ReportRunning(BaseModel):
    """``_run`` 202 (``endpoints/curation.py:127``, ``:151``): a job runs (or already ran) it."""

    outcome: Literal["running", "started"]
    job_id: str | None
    report_id: str


# --- the shortcut audit (services/curation/audit_service.py) -------------------------------


class AuditValueCounts(BaseModel):
    """One shown value of a column (``services/curation/binning.py:87``)."""

    value: str
    #: label value -> rows of this value with that label (labels are data).
    counts_by_label: dict[str, int]


class AuditPerValue(BaseModel):
    """A column's largest values and the rest (``services/curation/binning.py:86``)."""

    values: list[AuditValueCounts]
    #: label value -> rows of the values not shown; null when every value is shown.
    other: dict[str, int] | None
    other_values: int


class AuditColumn(BaseModel):
    """One audited column (``services/curation/audit_service.py:244``)."""

    column: str
    kind: Literal["derived", "metadata"]
    n_rows: int
    n_values: int
    classes: list[str]
    chance: float
    figure: float
    control_mean: float
    control_runs: int
    folds: int
    valid: bool
    invalid_reason: str | None
    per_value: AuditPerValue
    bins: list[float] | None


class AuditColumnSummary(BaseModel):
    """One audited column in a summary (``core/compact.py:52``): ``per_value`` and ``bins`` cut."""

    column: str
    kind: Literal["derived", "metadata"]
    n_rows: int
    n_values: int
    classes: list[str]
    chance: float
    figure: float
    control_mean: float
    control_runs: int
    folds: int
    valid: bool
    invalid_reason: str | None
    omitted: list[str] = Field(description="The fields this summary left out.")


class AuditExcludedColumn(BaseModel):
    """A column the audit did not score, and why (``services/curation/audit_service.py:79``)."""

    column: str
    reason: Literal[
        "label", "pair_construction", "label_derived", "label_source", "system", "content"
    ]
    source_operator: str | None = may_be_absent(
        description="pair_construction and label_derived: the operator that wrote it."
    )
    declared_by: str | None = may_be_absent(description="label_source: who declared it.")


class AuditSettings(BaseModel):
    """The audit's settings (``services/curation/audit_service.py:280``)."""

    folds: int
    control_runs: int
    tolerance_pp: float


class TextBaselineGrouped(BaseModel):
    """The leave-one-value-out figure (``services/curation/text_baseline.py:283``, ``:287``)."""

    by: str
    computed: bool
    kind: str | None = may_be_absent()
    values: int | None = may_be_absent(description="The folds: one per held-out value.")
    n: int | None = may_be_absent()
    tfidf_logreg: float | None = may_be_absent()
    reason: str | None


class TextBaselineReference(BaseModel):
    """The figure beside a reference version (``services/curation/text_baseline.py:307``)."""

    version_id: str
    computed: bool
    n: int | None = may_be_absent()
    tfidf_logreg: float | None = may_be_absent()
    reference_tfidf_logreg: float | None = may_be_absent()
    reason: str | None


class TextBaselineComputed(BaseModel):
    """The text baseline (``services/curation/text_baseline.py:250``)."""

    computed: Literal[True]
    content_columns: list[str]
    n_rows: int
    sampled: bool
    sample_note: str | None
    folds: int
    metric: str
    tfidf_logreg: float
    length_only: float
    tfidf_permuted_control: float
    wording_separates_labels: bool
    interpretation: str
    grouped: TextBaselineGrouped | None = may_be_absent()
    reference: TextBaselineReference | None = may_be_absent()


class TextBaselineNotComputed(BaseModel):
    """The text baseline that could not run (``services/curation/text_baseline.py:202``, ``:241``)."""

    computed: Literal[False]
    reason: str


TextBaseline = Annotated[
    TextBaselineComputed | TextBaselineNotComputed, Field(discriminator="computed")
]


class AuditResult(BaseModel):
    """The audit's result document (``services/curation/audit_service.py:268`` ``audit_table``)."""

    label_column: str
    label_source: str
    classes: list[str]
    #: label value -> rows (labels are data).
    class_counts: dict[str, int]
    n_rows: int
    unlabelled_rows: int
    chance: float
    columns: list[AuditColumn]
    excluded_columns: list[AuditExcludedColumn]
    #: audited column -> {value -> rows the labeler excluded} (column names and values are data).
    excluded_by_band: dict[str, dict[str, int]]
    sample_seed: int
    settings: AuditSettings
    #: binned column -> its bin edges (column names are data).
    edges: dict[str, list[float]]
    text_baseline: TextBaseline | None = may_be_absent(description="Only when it was asked for.")


class AuditResultSummary(BaseModel):
    """``detail=summary`` (``core/compact.py:46`` ``summarise_audit``): each column's bulk cut and
    every other list or object cut to its first 40 entries, a cut leaving a marker."""

    label_column: str
    label_source: str
    classes: list[str | CompactOmittedItem]
    #: label value -> rows; a cut object carries ``_omitted``.
    class_counts: dict[str, int | CompactOmittedKeys]
    n_rows: int
    unlabelled_rows: int
    chance: float
    columns: list[AuditColumnSummary]
    excluded_columns: list[AuditExcludedColumn | CompactOmittedItem]
    excluded_by_band: dict[str, dict[str, int] | CompactOmittedKeys]
    sample_seed: int
    settings: AuditSettings
    edges: dict[str, list[float | CompactOmittedItem] | CompactOmittedKeys]
    text_baseline: TextBaseline | None = may_be_absent(description="Only when it was asked for.")
    detail: str


class AuditReport(_ReportFields):
    """A stored shortcut audit (``report_out``, ``endpoints/curation.py:69``)."""

    result: AuditResult | AuditResultSummary


class AuditReportRead(_ReportFields):
    """The report beside the audit on ``GET .../shortcut-audit`` (``endpoints/curation.py:326``):
    its result is sent as ``audit``, so ``result`` is null here."""

    result: None


class AuditRunDone(BaseModel):
    """``POST .../shortcut-audit`` 200 (``endpoints/curation.py:124``, ``:140``, ``:301``)."""

    outcome: Literal["existing", "inline"]
    report: AuditReport


class AuditWarning(BaseModel):
    """A warning at the level in force (``services/curation/api.py:55``
    ``EvaluatedWarning.model_dump``)."""

    version_id: str
    column: str
    figure: float
    chance: float
    control_mean: float
    level: float
    margin_pp: float
    level_source: str
    level_set_by: str | None
    n_rows: int
    sample: bool
    message: str


class ShortcutLevelOut(BaseModel):
    """A warning level in force (``services/curation/level_service.py:40`` ``as_dict``)."""

    margin_pp: float
    source: Literal["dataset", "global", "code_default"]
    set_by: str | None
    set_at: str | None
    reason: str | None


class AuditRead(BaseModel):
    """``GET /versions/{version_id}/shortcut-audit`` (``endpoints/curation.py:324``)."""

    audit: AuditResult | AuditResultSummary
    report: AuditReportRead
    warnings: list[AuditWarning]
    invalid: list[str]
    level: ShortcutLevelOut


class AuditCellRow(BaseModel):
    """One sampled row of a cell (``services/curation/audit_service.py:533``)."""

    row_key: str | None
    occurrence: int | None
    #: The row's label value; its type is the label column's (text, number or boolean).
    label: Any
    #: content column -> its first characters (column names are data).
    excerpt: dict[str, str]


class AuditCellSamples(BaseModel):
    """``GET .../shortcut-audit/cells`` (``services/curation/audit_service.py:531``, ``:542``)."""

    rows: list[AuditCellRow]
    seed: int
    total: int
    cell_rows: int | None = may_be_absent(description="Absent when the value is not in the cell.")


# --- the profile (services/curation/profile_service.py) ------------------------------------


class FigureNotComputed(BaseModel):
    """A figure that could not be computed (``services/curation/profile_service.py:35``)."""

    status: Literal["not_computed"]
    reason: str
    action: str


class _Computed(BaseModel):
    """The fields every computed figure starts with (``profile_service.py:39``)."""

    status: Literal["computed"]
    n_rows: int
    sample: bool


class ProfileHistogram(BaseModel):
    """A histogram (``services/curation/profile_service.py:43``)."""

    unit: str
    edges: list[float]
    counts: list[int]
    median: float | None = may_be_absent(description="Absent when there is no value.")


class CountsFigure(_Computed):
    """Rows by split, source and origin (``profile_service.py:72``); keys are data."""

    by_split: dict[str, int]
    by_source: dict[str, int]
    by_origin: dict[str, int]


class ColumnNulls(BaseModel):
    """One column's empties (``profile_service.py:86``)."""

    nulls: int
    empty_strings: int


class NullsFigure(_Computed):
    """Empties per column (``profile_service.py:89``); keys are column names."""

    columns: dict[str, ColumnNulls]


class ColumnLengths(BaseModel):
    """One content column's lengths (``profile_service.py:96``)."""

    characters: ProfileHistogram
    words: ProfileHistogram


class LengthsFigure(_Computed):
    """Lengths per content column (``profile_service.py:113``); keys are column names."""

    columns: dict[str, ColumnLengths]


class ColumnTurns(BaseModel):
    """One chat column's turns (``profile_service.py:108``)."""

    turns: ProfileHistogram
    #: chat role -> turns (roles are data).
    by_role: dict[str, int]
    chat_rows: int


class TurnsFigure(_Computed):
    """Turns per chat column (``profile_service.py:119``); keys are column names."""

    columns: dict[str, ColumnTurns]


class DuplicatesFigure(_Computed):
    """Exact duplicates (``profile_service.py:133``)."""

    groups: int
    rows: int


class NearDuplicatesFigure(_Computed):
    """Lexical near duplicates (``profile_service.py:137``)."""

    basis: Literal["lexical"]
    threshold: float
    groups: int
    rows: int


class EmbeddingSpecOut(BaseModel):
    """The embeddings role's identity (``services/curation/embedding_service.py:53``)."""

    origin: str
    model: str
    max_input_chars: int | None
    input_form: str


class EmbeddingRowsSkipped(BaseModel):
    """Rows the embedding skipped, by reason (``profile_service.py:245``; the two constants of
    ``services/curation/embedding_service.py:40``, ``:43``)."""

    over_input_cap: int
    empty_input: int


class EmbeddingNearDuplicatesFigure(_Computed):
    """Near duplicates by embedding (``services/curation/profile_service.py:235``)."""

    basis: Literal["embedding"]
    threshold: float
    groups: int
    rows: int
    embedding: EmbeddingSpecOut
    pinned: bool
    rows_skipped: EmbeddingRowsSkipped


class ClusterExemplar(BaseModel):
    """A cluster's closest row (``services/curation/cluster_service.py:163``)."""

    cluster: int
    size: int
    row_key: str
    excerpt: str


class ClusterVectoriser(BaseModel):
    """The vectoriser's settings (``services/curation/cluster_service.py:41`` ``VECTORISER``)."""

    kind: str
    n_features: int
    alternate_sign: bool
    ngram_range: list[int]
    lowercase: bool


class ClustersFigure(_Computed):
    """The clustering (``cluster_service.py:170`` ``summary``, less ``n_rows``)."""

    basis: str
    method: str
    k: int
    vectoriser: ClusterVectoriser
    sizes: list[int]
    exemplars: list[ClusterExemplar]


class AuditFigure(_Computed):
    """The audit inside a profile (``services/curation/profile_service.py:290``)."""

    audit: AuditResult


class ProfileFigures(BaseModel):
    """The profile's figures (``services/curation/profile_service.py:64`` ``build_profile`` and
    ``:254`` ``compute_profile``)."""

    counts: CountsFigure
    nulls: NullsFigure
    lengths: LengthsFigure
    tokens: FigureNotComputed
    turns: TurnsFigure | FigureNotComputed
    language: FigureNotComputed
    exact_duplicates: DuplicatesFigure
    near_duplicates: NearDuplicatesFigure | FigureNotComputed
    near_duplicates_embedding: EmbeddingNearDuplicatesFigure | FigureNotComputed
    clusters: ClustersFigure | FigureNotComputed
    contamination: FigureNotComputed
    shortcut_audit: AuditFigure | FigureNotComputed


class ProfileResult(BaseModel):
    """The profile document (``services/curation/profile_service.py:163``)."""

    n_rows: int
    sample: bool
    figures: ProfileFigures


class ProfileReport(_ReportFields):
    """A stored profile (``report_out``, ``endpoints/curation.py:69``); ``GET .../profile``."""

    result: ProfileResult


class ProfileRunDone(BaseModel):
    """``POST .../profile`` 200 (``endpoints/curation.py:124``, ``:140``)."""

    outcome: Literal["existing", "inline"]
    report: ProfileReport


# --- leakage (services/curation/leakage_service.py) ----------------------------------------


class LeakageBandLayout(BaseModel):
    """The MinHash band layout (``services/curation/leakage_service.py:321``)."""

    bands: int
    rows: int


class LeakageResult(BaseModel):
    """The leakage document (``services/curation/leakage_service.py:313`` ``check_table``)."""

    sides: list[str]
    #: "side|side" -> pairs crossing those two sides (sides are data: splits or roles).
    exact_pairs: dict[str, int]
    near_pairs: dict[str, int]
    group_pairs: dict[str, int]
    pairs_artefact: str | None
    basis: Literal["lexical"]
    threshold: float
    band_layout: LeakageBandLayout
    group_column: str | None
    #: role -> that role's group column (roles are data); only when grouped per input.
    group_columns: dict[str, str | None] | None = may_be_absent()
    n_rows: int
    pairs_total: int
    #: The sides checked against other versions, only when ``against_version_ids`` was given
    #: (FU-7a gap (n), ``leakage_service.py:407``).
    subject_sides: list[str] = may_be_absent()
    #: 027 FR-027.16: the chance that a pair exactly at the threshold is a candidate under
    #: ``band_layout`` (and, confirmed exactly, reported); only under ``every_crossing_pair_exact/v2``.
    recall_at_threshold: float = may_be_absent()
    #: The sentence that says so.
    recall_note: str = may_be_absent()
    #: 027 FR-027.15: ``exact_jaccard`` when every near pair was confirmed by its exact value.
    confirmed: str = may_be_absent()


class LeakageReport(_ReportFields):
    """A stored leakage check (``report_out``, ``endpoints/curation.py:69``)."""

    result: LeakageResult


class LeakageRunDone(BaseModel):
    """``POST .../leakage`` 200 (``endpoints/curation.py:124``, ``:140``)."""

    outcome: Literal["existing", "inline"]
    report: LeakageReport


class LeakagePair(BaseModel):
    """One crossing pair (``services/curation/leakage_service.py:259``), read back from the
    report's pairs file."""

    kind: Literal["exact", "near", "group"]
    side_a: str
    side_b: str
    row_key_a: str
    row_key_b: str
    statistic: float
    shared: str
    excerpt_a: str
    excerpt_b: str
    #: 027 FR-027.15: a near pair's MinHash estimate beside its exact ``statistic`` (``None`` on
    #: exact and group pairs); absent from reports read before ``every_crossing_pair_exact/v2``.
    estimate: float | None = may_be_absent()


class LeakagePairsPage(BaseModel):
    """``GET .../leakage/pairs`` (``services/curation/leakage_service.py:376``, ``:379``)."""

    pairs: list[LeakagePair]
    total: int


# --- contamination (services/curation/contamination_service.py) ----------------------------


class ContaminationRow(BaseModel):
    """A row overlapping a benchmark (``services/curation/contamination_service.py:166``)."""

    row_key: str
    overlap: float
    item: str | None
    excerpt: str


class ContaminationBenchmark(BaseModel):
    """One benchmark's overlap (``services/curation/contamination_service.py:175``)."""

    source_id: str
    benchmark: str
    revision: str
    items: int
    #: 026 FR-026.1: benchmark items shorter than n, which no row can ever match
    items_unmeasured: int
    rows_overlapping: int
    #: 026 FR-026.1: rows shorter than n, unmeasured (never counted as not overlapping)
    rows_unmeasured: int
    #: over measured rows only; 0.0 when no row could be measured (``rows_unmeasured`` says so)
    max_overlap: float
    #: 027 FR-027.20: benchmark n-grams ignored as boilerplate (found in more than 10 of the
    #: checked version's rows); absent on a report computed before the rule
    ignored_ngrams: int | None = may_be_absent()
    rows: list[ContaminationRow]


class ContaminationResult(BaseModel):
    """The contamination document (``services/curation/contamination_service.py:186``)."""

    n: int
    n_rows: int
    #: 026 FR-026.1: rows shorter than n words, unmeasured against every benchmark
    rows_unmeasured: int
    benchmarks: list[ContaminationBenchmark]
    statistic: str


class ContaminationReport(_ReportFields):
    """A stored contamination check (``report_out``, ``endpoints/curation.py:69``)."""

    result: ContaminationResult


class ContaminationRunDone(BaseModel):
    """``POST .../contamination`` 200 (``endpoints/curation.py:124``, ``:140``)."""

    outcome: Literal["existing", "inline"]
    report: ContaminationReport


class BenchmarkEntry(BaseModel):
    """A benchmark named by a detector set (``services/curation/contamination_service.py:57``)."""

    source_id: str
    repo_id: str | None
    config: str | None
    display_name: str | None
    revision: str | None
    imported: bool
    imported_source_id: str | None
    named_by_sets: list[str]


class BenchmarkCatalogue(BaseModel):
    """``GET /curation/benchmarks`` (``endpoints/curation.py:477``): paging fields only when paged."""

    items: list[BenchmarkEntry]
    total: int | None = may_be_absent()
    page: int | None = may_be_absent()
    limit: int | None = may_be_absent()


# --- TRL validation (services/curation/trl_service.py) -------------------------------------


class TrlFailure(BaseModel):
    """One failed row (``services/curation/trl_service.py:73``, ``:101``)."""

    rule: str
    column: str
    row_key: str | None
    message: str


class TrlNotChecked(BaseModel):
    """A rule that could not be evaluated (``services/curation/trl_service.py:110``)."""

    rule: str
    reason: str


class TrlValidation(BaseModel):
    """``POST .../trl-validation`` (``services/curation/trl_service.py:36`` ``model_dump``)."""

    version_id: str
    target_type: literal_of(TARGET_TYPES)  # type: ignore[valid-type]
    trl_version: str
    valid: bool
    failures: list[TrlFailure]
    #: rule id -> failed rows (only the rules that failed appear).
    failure_counts: dict[str, int]
    not_checked: list[TrlNotChecked]
    rows: int
    variant: list[str] | None


# --- warning levels (services/curation/level_service.py) -----------------------------------


class ShortcutLevelChange(BaseModel):
    """One row of a level's history (``services/curation/level_service.py:93``)."""

    action: literal_of(a.value for a in LevelAction)  # type: ignore[valid-type]
    margin_pp: float | None
    reason: str
    set_by: str
    origin: str
    created_at: str | None


class DatasetShortcutLevel(BaseModel):
    """A dataset's level (``endpoints/curation.py:487`` ``_level_view``)."""

    effective_margin_pp: float
    source: Literal["dataset", "global", "code_default"]
    level: ShortcutLevelOut
    history: list[ShortcutLevelChange]


class GlobalShortcutLevel(BaseModel):
    """The global level (``endpoints/curation.py:494`` ``_level_view``)."""

    margin_pp: float
    source: Literal["code_default", "set"]
    level: ShortcutLevelOut
    history: list[ShortcutLevelChange]
