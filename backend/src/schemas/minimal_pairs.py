"""Minimal-pair chains (009 FR-009.60 - FR-009.64; operator decision 2026-10-07)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..models.minimal_pair_chain import CHAIN_STATES
from .answers_common import closed_enum
from .generation import NoSteering, PlanOut, SteeringSetting

_FORBID = ConfigDict(extra="forbid")

#: Concept mode's fixed verdicts (026 FR-026.21): the seed expresses concept a, its counterpart b.
CONCEPT_FLIP_FROM = "a"
CONCEPT_FLIP_TO = "b"
#: The rubric input fields concept mode maps (FTID I11): the text and the two concepts.
CONCEPT_RUBRIC_FIELDS: tuple[str, ...] = ("text", "concept_a", "concept_b")


class ConceptMode(BaseModel):
    """026 FR-026.21, .22 (FTID I11): a J-Lens concept pair set from a minimal-pair chain.

    Each seed row names its concept and answer (``concept_column``, ``answer_column``) and the
    concept and answer its counterpart must express instead (``concept_b_column``,
    ``answer_b_column``). The judge reads the text and both concepts and must say ``a`` for the
    seed and ``b`` for the counterpart. ``latent`` drops a pair whose text states its concept or
    answer outright (FR-026.22). The pairs are split ``dev``/``test`` with both rows of a pair in
    one split (``test_fraction`` of the pairs in ``test``), and the version carries a
    ``minimal_pairs`` J-Lens mark for ``model_id``.
    """

    model_config = _FORBID

    model_id: str = Field(min_length=1, max_length=200)
    concept_column: str = Field(min_length=1, max_length=200)
    answer_column: str = Field(min_length=1, max_length=200)
    concept_b_column: str = Field(min_length=1, max_length=200)
    answer_b_column: str = Field(min_length=1, max_length=200)
    uses: list[Literal["swap", "clamp"]] = Field(min_length=1, max_length=2)
    latent: bool = False
    test_fraction: float = Field(0.5, gt=0, lt=1)

    @model_validator(mode="after")
    def _distinct(self) -> ConceptMode:
        columns = [
            self.concept_column,
            self.answer_column,
            self.concept_b_column,
            self.answer_b_column,
        ]
        if len(set(columns)) != len(columns):
            raise ValueError("concept_mode names a column more than once")
        if len(set(self.uses)) != len(self.uses):
            raise ValueError("concept_mode.uses lists a use more than once")
        return self

    def copy_columns(self) -> list[str]:
        """The seed columns the scope step copies onto each counterpart (T-B9)."""
        return [
            self.concept_column,
            self.answer_column,
            self.concept_b_column,
            self.answer_b_column,
        ]


class MinimalPairChainCreate(BaseModel):
    """``POST /minimal-pair-chains`` (and ``/plan``): every stage's input, given once."""

    model_config = _FORBID

    input_version_id: str = Field(min_length=1, max_length=64)
    #: The text column each seed is edited in; the counterpart is written into it too.
    text_column: str = Field(min_length=1, max_length=200)
    seed_splits: list[str] = Field(min_length=1, max_length=32)
    sample_size: int = Field(ge=1, le=100_000)
    seed: int | None = Field(None, ge=0, lt=2_147_483_648)
    #: A ``respond`` generation template asking for the minimal flip (``minimal-pair-v1`` cloned).
    respond_template_id: str = Field(min_length=1, max_length=40)
    generator_setting: SteeringSetting = Field(default_factory=NoSteering)
    #: The judge's rubric, pinned by its ID (a rubric version never changes).
    rubric_id: str = Field(min_length=1, max_length=40)
    #: The rubric input field the text goes into; omitted when the rubric has one.
    judge_field: str | None = Field(None, min_length=1, max_length=200)
    #: The verdict the judge must give the seed, and the one it must give the counterpart.
    flip_from: str = Field(min_length=1, max_length=128)
    flip_to: str = Field(min_length=1, max_length=128)
    judge_seed: int | None = Field(None, ge=0, le=2**32 - 1)
    max_edit_chars: int | None = Field(None, ge=1, le=1_000_000)
    max_edit_words: int | None = Field(None, ge=1, le=100_000)
    #: 026 FR-026.21: build a J-Lens concept pair set (``None``: verdict mode, as before).
    concept_mode: ConceptMode | None = None

    @model_validator(mode="after")
    def _distinct(self) -> MinimalPairChainCreate:
        if self.flip_from == self.flip_to:
            raise ValueError("flip_from and flip_to must be different verdicts")
        if self.concept_mode is not None and (
            self.flip_from != CONCEPT_FLIP_FROM or self.flip_to != CONCEPT_FLIP_TO
        ):
            raise ValueError(
                f"concept mode judges each row 'a' or 'b': flip_from must be "
                f"{CONCEPT_FLIP_FROM!r} and flip_to {CONCEPT_FLIP_TO!r}"
            )
        if self.concept_mode is not None and self.text_column in self.concept_mode.copy_columns():
            raise ValueError("text_column is one of concept_mode's columns")
        if len(set(self.seed_splits)) != len(self.seed_splits):
            raise ValueError("seed_splits lists a split more than once")
        return self


class JudgePlan(BaseModel):
    role: Literal["judge"] = "judge"
    model_id: str
    identity: dict[str, str]
    rubric_id: str
    rubric_ref: str
    allowed_verdicts: list[str]
    field_map: dict[str, str]


class MinimalPairChainPlan(BaseModel):
    """What the chain will do; nothing is written (every refusal has already been checked)."""

    stages: list[str]
    generation: PlanOut
    judge: JudgePlan
    flip_from: str
    flip_to: str
    max_edit_chars: int | None
    max_edit_words: int | None
    #: At most two judged rows per seed (the seed and its counterpart).
    judge_rows_at_most: int


class ChainStage(BaseModel):
    stage: Literal["generate", "scope", "judge", "pair"]
    #: ``generation_run``, ``version_build`` or ``label_run``.
    kind: str
    run_id: str | None
    job_id: str | None
    version_id: str | None
    #: The stage's own state: ``pending`` until started, then its run's or job's state.
    state: str


class MinimalPairChainOut(BaseModel):
    id: str
    state: str = closed_enum(CHAIN_STATES)
    stage: str
    input_version_id: str
    request: dict[str, Any]
    stages: list[ChainStage]
    failed_stage: str | None
    error: dict[str, Any] | None
    counts: dict[str, Any]
    pair_version_id: str | None
    resumable: bool
    started_by: str
    started_by_origin: str
    acting_by: str
    acting_origin: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class MinimalPairChainList(BaseModel):
    items: list[MinimalPairChainOut]
    total: int
    page: int
    limit: int
