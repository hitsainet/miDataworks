"""Feature 026 (J-Lens Sets): the recipe-level declaration and the J-Lens requests and answers.

``JlensDeclaration`` is what a recipe body's ``jlens`` holds (FTDD §4.4, FR-026.9): which kind of
set the recipe builds, for which model, the evaluation versions to check overlap against (at most
:data:`MAX_OVERLAP_VERSIONS`), and per-kind parameters. It is closed (``extra="forbid"``): a field
Pydantic dropped would be missing from the recipe hash while present in the file.

The fitting floor of 100 rows is NOT a schema bound: a declaration with ``n`` below it is refused
``jlens_fit_corpus_too_small`` with the count and the floor (R7), so the caller learns both.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from .answers_common import NextStep, may_be_absent
from .curation import check_n_min
from .dataset_version import BandBasis
from .versions import InputRef

#: The leakage cap, shared with ``LeakageRun.against_version_ids`` (PD-026-9).
MAX_OVERLAP_VERSIONS = 15

NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FitCorpusParams(_Closed):
    n: PositiveInt
    min_chars: NonNegativeInt
    max_chars: PositiveInt
    seed: NonNegativeInt
    #: FR-026.14: the declared cap on concept rows (default 0.10, D32)
    concept_share_cap: Annotated[float, Field(ge=0, le=1)] = 0.10
    #: Written by the plan and build routes (R6, FTID I17); absent until then, and a build
    #: without it is refused ``jlens_band_unmeasured``.
    band_basis: BandBasis | None = None


class MinimalPairsParams(_Closed):
    uses: Annotated[list[Literal["swap", "clamp"]], Field(min_length=1)]
    latent: bool = False
    split_roles: dict[str, Literal["dev", "test", "all"]] = Field(default_factory=dict)


class WatchlistCalibrationParams(_Closed):
    watchlist_name: NonEmpty
    scoring_definition: NonEmpty
    #: FR-026.29: the judge runs whose labels the set carries, named in the mark (``judges``)
    judge_label_run_ids: list[NonEmpty] = Field(default_factory=list, max_length=8)


class ReplicationEvalParams(_Closed):
    eval_set: NonEmpty


class EmptyParams(_Closed):
    pass


class _DeclarationBase(_Closed):
    model_id: NonEmpty
    subject_model: NonEmpty | None = None
    overlap_with: Annotated[list[NonEmpty], Field(max_length=MAX_OVERLAP_VERSIONS)] = Field(
        default_factory=list
    )


class FitCorpusDeclaration(_DeclarationBase):
    set_kind: Literal["fit_corpus"]
    params: FitCorpusParams


class MinimalPairsDeclaration(_DeclarationBase):
    set_kind: Literal["minimal_pairs"]
    params: MinimalPairsParams


class WatchlistCalibrationDeclaration(_DeclarationBase):
    set_kind: Literal["watchlist_calibration"]
    params: WatchlistCalibrationParams


class ReplicationEvalDeclaration(_DeclarationBase):
    set_kind: Literal["replication_eval"]
    params: ReplicationEvalParams


class ControlVocabularyDeclaration(_DeclarationBase):
    set_kind: Literal["control_vocabulary"]
    params: EmptyParams = Field(default_factory=EmptyParams)


class AnnotationFeaturesParams(_Closed):
    sae_id: NonEmpty
    pulled_from: Literal["upload", "miworkbench"]


class AnnotationLabelsParams(_Closed):
    sae_id: NonEmpty
    judge_label_run_ids: Annotated[list[NonEmpty], Field(min_length=1, max_length=8)]


class AnnotationFeaturesDeclaration(_DeclarationBase):
    set_kind: Literal["annotation_features"]
    params: AnnotationFeaturesParams


class AnnotationLabelsDeclaration(_DeclarationBase):
    set_kind: Literal["annotation_labels"]
    params: AnnotationLabelsParams


JlensDeclaration = Annotated[
    FitCorpusDeclaration
    | MinimalPairsDeclaration
    | WatchlistCalibrationDeclaration
    | ControlVocabularyDeclaration
    | AnnotationFeaturesDeclaration
    | AnnotationLabelsDeclaration
    | ReplicationEvalDeclaration,
    Field(discriminator="set_kind"),
]


# --- requests and answers of the phase 2 routes (FTDD §5.1; FTASKS 9.4) ------------------------


#: ``services/jlens/overlap.N_MIN``, the ``n_min`` the overlap check reads with when a request
#: names none (pinned by ``tests/unit/curation/test_n_min_bounds.py``; a schema imports no service).
OVERLAP_DEFAULT_N_MIN = 8


class OverlapRun(BaseModel):
    """``POST /jlens/overlap`` (FR-026.17): the fitting version against 1 - 15 evaluation versions."""

    model_config = ConfigDict(extra="forbid")

    fit_version_id: NonEmpty
    eval_version_ids: list[NonEmpty] = Field(min_length=1, max_length=MAX_OVERLAP_VERSIONS)
    near_threshold: float | None = Field(default=None, gt=0, le=1)
    n: int | None = Field(default=None, ge=3, le=50)
    n_min: int | None = Field(default=None, ge=8, le=50)

    @model_validator(mode="after")
    def _n_min_within_n(self) -> OverlapRun:
        check_n_min(self.n, self.n_min, OVERLAP_DEFAULT_N_MIN)
        return self


class OverlapRunAnswer(BaseModel):
    """``POST /jlens/overlap``: each report's runner answer (``report_runs.run_report``): the
    leakage report of the fitting version, and one contamination report per evaluation version
    (keyed by its id). 202 when any of them runs as a job."""

    fit_version_id: str
    leakage: dict[str, object]
    contamination: dict[str, dict[str, object]]
    #: the overlap block as it reads now (``not_checked`` until every report has completed)
    overlap: JlensOverlapOut | None


class JlensOverlapOut(BaseModel):
    """The ``overlap`` block of a mark (``overlap.read``), as the routes answer it."""

    state: Literal["checked", "not_checked"]
    against: list[str]
    report_ids: list[str]
    counts: dict[str, int] | None
    #: 027 FR-027.14: ``{near, containment_n_min, boilerplate}``; None when the reports were
    #: computed before ENH-018 or nothing is checked
    method: dict[str, Any] | None = None


class OverlapReadAnswer(BaseModel):
    """``GET /jlens/overlap?fit_version_id=``: null ``overlap`` when no evaluation version is
    named (in the query or the declaration)."""

    fit_version_id: str
    overlap: JlensOverlapOut | None


class JlensSetSplit(BaseModel):
    """One marked split: its name and the declared mark finalize stored (the per-kind fields of
    the dataset-version contract's ``JlensMark``, before the measured parts are added)."""

    name: str
    rows: int
    mark: dict[str, object]


class JlensSetSummary(BaseModel):
    """``GET /jlens/sets`` item: a version whose splits carry a J-Lens mark."""

    version_id: str
    dataset_id: str
    number: int
    state: str
    sensitivity: str | None
    set_kind: str
    model_id: str
    splits: list[str]
    created_at: str | None


class JlensSetList(BaseModel):
    """The shelf; ``total``, ``page`` and ``limit`` only when a page was asked for
    (``OptionalPage.cut``)."""

    items: list[JlensSetSummary]
    total: int | None = may_be_absent()
    page: int | None = may_be_absent()
    limit: int | None = may_be_absent()


class JlensSetDetail(BaseModel):
    """``GET /jlens/sets/{version_id}`` (FR-026.37): the marks per split, the overlap state, the
    caveats a publish would carry now, the latest publish (when there is one) and ``next_steps``
    (the decontaminate step when the overlap check found rows)."""

    version_id: str
    dataset_id: str
    number: int
    state: str
    sensitivity: str | None
    set_kind: str
    model_id: str
    splits: list[JlensSetSplit]
    overlap: JlensOverlapOut | None
    caveats: list[dict[str, object]]
    published: JlensPublished | None
    next_steps: list[NextStep]
    #: the decontaminate@1.1.0 steps that would remove the overlap, one per evaluation version,
    #: each pinned at the version's current logical digest (empty without overlap)
    decontaminate_steps: list[dict[str, object]]


class JlensPublished(BaseModel):
    repo_id: str
    commit: str | None


class JlensSendAnswer(BaseModel):
    """``POST /jlens/sets/{version_id}/send`` (FR-026.16): what was asked of miWorkbench (the
    download body: repository, split, the publish commit) and miWorkbench's answer."""

    version_id: str
    request: dict[str, object]
    mistudio: dict[str, object]


# --- the fitting corpus's plan and build (FR-026.11; FTASKS 9.3, 9.4) ---------------------------


class FitBandEntry(BaseModel):
    """The operator's band, with the measurement it comes from (PD-026-4). Used only when
    miWorkbench does not serve a measured band; one that differs from a served band is refused
    ``jlens_band_conflict`` (PD-026-39)."""

    model_config = ConfigDict(extra="forbid")

    min_chars: NonNegativeInt
    max_chars: PositiveInt
    reason: NonEmpty = Field(max_length=500)
    reference: NonEmpty = Field(max_length=500)
    tokenizer_revision: NonEmpty | None = None


class FitCorpusPlan(BaseModel):
    """``POST /jlens/fit-corpus/plan``: the built-in recipe of ``model_id`` with these
    parameters, against these inputs. Unset parameters take the recipe's."""

    model_config = ConfigDict(extra="forbid")

    model_id: NonEmpty = Field(max_length=200)
    inputs: list[InputRef] = Field(min_length=1, max_length=16)
    n: PositiveInt | None = None
    seed: NonNegativeInt | None = None
    concept_share_cap: float | None = Field(default=None, ge=0, le=1)
    band: FitBandEntry | None = None
    overlap_with: list[NonEmpty] = Field(default_factory=list, max_length=MAX_OVERLAP_VERSIONS)


class FitCorpusBuild(FitCorpusPlan):
    """``POST /jlens/fit-corpus``: as the plan, into ``dataset_id``."""

    dataset_id: NonEmpty


class FitBandOut(BaseModel):
    min_chars: int
    max_chars: int
    band_basis: BandBasis
    #: ``served`` when miWorkbench's measurement was used; else why it was not read
    #: (``not_configured``, ``route_not_served``, ``unreachable``), or null when the recipe's
    #: own fit default needed no read
    miworkbench_read: str | None


class FitRefusal(BaseModel):
    code: str
    message: str
    details: dict[str, object]


class FitSensitivityInput(BaseModel):
    source_id: str | None = None
    version_id: str | None = None
    public: bool
    why: str


class FitSensitivity(BaseModel):
    """The sensitivity the corpus' recipe declares, read from its inputs: ``not_sensitive`` only
    when every input is a public, ungated Hub source or a not-sensitive version."""

    #: ``sensitive`` or ``not_sensitive`` (a plain string: an enum on a new def reads as breaking)
    value: str
    inputs: list[FitSensitivityInput]


class FitCorpusPlanAnswer(BaseModel):
    """The dry run: writes nothing. ``buildable`` is false when any refusal is listed."""

    model_id: str
    recipe: str
    n: int
    seed: int
    concept_share_cap: float
    band: FitBandOut
    rows_available: int
    floor: int
    sensitivity: FitSensitivity
    buildable: bool
    refusals: list[FitRefusal]


class FitCorpusBuildAnswer(BaseModel):
    """The saved recipe (the same id for the same parameters) and the build: ``started`` or
    ``running`` with its job, or ``existing`` with the version an identical request built."""

    model_id: str
    recipe_id: str
    recipe_revision_id: str
    band: FitBandOut
    sensitivity: FitSensitivity
    build: Literal["started", "running", "existing"]
    job_id: str | None
    version_id: str | None
    seed: int
    request_digest: str


# --- phase 3 and 4 (FTDD §5.1; FTASKS 12.x, 14.x, 15.x) -------------------------------------------


class TokenCheckString(BaseModel):
    string: str
    #: exactly one token of the model's vocabulary (miWorkbench's ``usable``)
    single_token: bool
    token_id: int | None
    n_tokens: int


class TokenCheckAnswer(BaseModel):
    """``POST``/``GET /jlens/sets/{version_id}/token-check`` (FR-026.23): the newest
    ``jlens_token_check`` report. ``not_measured`` names why (``not_configured``,
    ``route_not_served``, ``model_not_in_miworkbench``); a build or publish never waits on it."""

    version_id: str
    report_id: str
    measured_at: str | None
    state: Literal["measured", "not_measured"]
    reason: Literal["not_configured", "route_not_served", "model_not_in_miworkbench"] | None
    model_id: str
    strings: int
    unusable: int | None
    results: list[TokenCheckString]


class WatchlistCalibrationBuild(BaseModel):
    """``POST /jlens/watchlist-calibration-sets`` (FR-026.25): a labelled version (columns
    ``label``, ``source_kind``, ``label_origin``) split per watchlist. The watchlist is named
    (``watchlist_name`` and ``scoring_definition``) or given as its miWorkbench document."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: NonEmpty
    input_version_id: NonEmpty
    model_id: NonEmpty
    subject_model: NonEmpty | None = None
    watchlist_name: NonEmpty | None = None
    scoring_definition: NonEmpty | None = None
    watchlist: dict[str, object] | None = None
    judge_label_run_ids: list[NonEmpty] = Field(default_factory=list, max_length=8)
    held_out_fraction: float = Field(default=0.3, gt=0, lt=1)
    seed: int = Field(default=0, ge=0, lt=2_147_483_648)


class WatchlistCalibrationAnswer(BaseModel):
    model_id: str
    watchlist_name: str
    scoring_definition: str
    recipe_id: str
    recipe_revision_id: str
    build: Literal["started", "running", "existing"]
    job_id: str | None
    version_id: str | None
    #: FR-026.28: the built-in ``jlens-realism-edit-v1`` rubric (seeded on first use).
    realism_rubric_id: str


class ControlVocabularyBuild(BaseModel):
    """``POST /jlens/control-vocabularies`` (FR-026.30): exactly one of a typed list, an uploaded
    source with a ``token`` column, or a miWorkbench watchlist document (its ``concepts[].token``).
    """

    model_config = ConfigDict(extra="forbid")

    dataset_id: NonEmpty
    model_id: NonEmpty
    strings: list[str] | None = Field(default=None, max_length=100_000)
    source_id: NonEmpty | None = None
    watchlist: dict[str, object] | None = None


class ControlVocabularyAnswer(BaseModel):
    model_id: str
    source_id: str
    strings: int | None
    recipe_id: str
    recipe_revision_id: str
    build: Literal["started", "running", "existing"]
    job_id: str | None
    version_id: str | None


class AnnotationFeaturesImport(BaseModel):
    """``POST /jlens/annotation-features`` (FR-026.31): exactly one of ``rows`` (upload; works
    without miWorkbench) or ``sae_id`` (pull from miWorkbench, paged to its total)."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: NonEmpty
    rows: list[dict[str, object]] | None = Field(default=None, min_length=1, max_length=100_000)
    sae_id: NonEmpty | None = None
    model_id: NonEmpty | None = None
    subject_model: NonEmpty | None = None


class AnnotationSkipped(BaseModel):
    """Pulled rows with no J-lens, skipped rather than refused (operator 2026-12-12, option A)."""

    total: int
    #: ``no_lens`` (054 gate ``{applies: false, reason: no_lens}``: a logit-lens row or a null
    #: ``lens_ref``) and ``lens_missing`` (gate state ``lens_missing``), each always present
    by_reason: dict[str, int]


class AnnotationBuildAnswer(BaseModel):
    model_id: str
    sae_id: str
    rows: int
    source_id: str
    recipe_id: str
    recipe_revision_id: str
    build: Literal["started", "running", "existing"]
    job_id: str | None
    version_id: str | None
    #: the features set: where its rows came from (null on a labels set)
    pulled_from: Literal["upload", "miworkbench"] | None
    gate_counts: dict[str, int]
    #: the features set: rows skipped for having no J-lens (zeros on an upload; null on a labels set)
    skipped: AnnotationSkipped | None = None
    #: the features set: the built-in judge rubrics (FR-026.32), ``label_agreement`` and
    #: ``readout_class``, to start each judge label run with (null on a labels set)
    rubric_ids: dict[str, str] | None = None


class AnnotationJudging(BaseModel):
    """``POST /jlens/annotation-runs`` (FR-026.32): bind two or more judge label runs over one
    features version, from different declared families, and aggregate them."""

    model_config = ConfigDict(extra="forbid")

    features_version_id: NonEmpty
    judge_label_run_ids: Annotated[list[NonEmpty], Field(min_length=2, max_length=8)]
    families: Annotated[list[NonEmpty], Field(min_length=2, max_length=8)]


class AnnotationJudgingAnswer(BaseModel):
    features_version_id: str
    judge_label_run_ids: list[str]
    families: list[str]
    aggregate_run_id: str
    independence_warnings: list[dict[str, Any]]


class AnnotationQueues(BaseModel):
    """``POST /jlens/annotation-queues`` (FR-026.34): four review queues in one call."""

    model_config = ConfigDict(extra="forbid")

    labels_version_id: NonEmpty
    label_run_id: NonEmpty
    question: NonEmpty = "Does the existing label describe this feature?"
    label_set: Annotated[list[NonEmpty], Field(min_length=2, max_length=64)] = Field(
        default_factory=lambda: ["agrees", "disagrees"]
    )
    sample: int = Field(default=25, ge=1, le=5000)
    seed: int = Field(default=0, ge=0, lt=2_147_483_648)


class AnnotationQueue(BaseModel):
    queue_id: str | None
    rows: int


class AnnotationQueuesAnswer(BaseModel):
    labels_version_id: str
    queues: dict[str, AnnotationQueue]


class AnnotationLabelsBuild(BaseModel):
    """``POST /jlens/annotation-labels`` (FR-026.35): the labels set from a features version."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: NonEmpty
    features_version_id: NonEmpty
    judge_label_run_ids: Annotated[list[NonEmpty], Field(min_length=1, max_length=8)]
    aggregate_run_id: NonEmpty | None = None


OverlapRunAnswer.model_rebuild()
OverlapReadAnswer.model_rebuild()
JlensSetDetail.model_rebuild()
