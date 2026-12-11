"""Feature 004's request bodies (FTDD 004 §4.2, §5.1). ``extra="forbid"``: a misspelled field is a
422, never silently ignored. Responses are the stored report documents plus the evaluated
warnings; their shapes are pinned by ``test_curation_routes.py`` and ``frontend/src/types/curation.ts``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InputRef(_Body):
    version_id: str
    split: str | None = None
    role: str | None = Field(default=None, max_length=64)


class AuditRun(_Body):
    label_column: str | None = Field(default=None, min_length=1, max_length=255)
    #: Extra inputs for a cross-role audit (feature 009); the path's version is always first.
    inputs: list[InputRef] | None = Field(default=None, max_length=16)
    #: PII run G7: also score the TEXT (TF-IDF + logistic regression, length only) on the folds.
    text_baseline: bool = False
    #: 017 FR-017.45: with ``text_baseline``, also the leave-one-value-out figure over this column
    #: (``genre``: text of a genre never seen in training), beside the stratified one.
    group_folds_by: str | None = Field(default=None, min_length=1, max_length=255)
    #: 017 FR-017.45: with ``text_baseline``, score a reference version (the real concept) and this
    #: version at the same n.
    reference_version_id: str | None = Field(default=None, min_length=1, max_length=64)


class ProfileRun(_Body):
    sample_size: int | None = Field(default=None, gt=0, le=100_000)


class VersionCheckRun(_Body):
    """A check operator over every row of a version (ENH-006 D116 G8)."""

    name: str = Field(min_length=1, max_length=64)
    version: str | None = Field(default=None, min_length=1, max_length=64)
    split: str | None = Field(default=None, min_length=1, max_length=255)
    params: dict[str, Any] = Field(default_factory=dict)


class LeakageRun(_Body):
    inputs: list[InputRef] | None = Field(default=None, max_length=16)
    group_column: str | None = Field(default=None, min_length=1, max_length=255)
    threshold: float | None = Field(default=None, gt=0, le=1)
    #: FU-7a gap (n): check this version's splits against these versions' splits (each other
    #: split is the side ``<split>@<version id>``); pairs inside them are not reported.
    against_version_ids: list[str] | None = Field(default=None, min_length=1, max_length=15)


class ContaminationRun(_Body):
    benchmark_source_ids: list[str] = Field(default_factory=list, max_length=20)
    n: int | None = Field(default=None, ge=3, le=50)
    #: 026 FR-026.19: versions as benchmarks, each pinned at its logical digest when the check
    #: is asked for (a rebuild later refuses ``benchmark_digest_changed``). At least one source
    #: or version.
    benchmark_version_ids: list[str] | None = Field(default=None, min_length=1, max_length=15)
    #: 026 PD-026-25: measure a row shorter than ``n`` at its own length, down to ``n_min`` words.
    n_min: int | None = Field(default=None, ge=3, le=50)

    @model_validator(mode="after")
    def _one_benchmark(self) -> ContaminationRun:
        if not self.benchmark_source_ids and not self.benchmark_version_ids:
            raise ValueError("name at least one benchmark_source_ids or benchmark_version_ids")
        return self


class ClustersRun(_Body):
    k: int | None = Field(default=None, ge=2, le=1000)


class TrlRun(_Body):
    target_type: str = Field(min_length=1, max_length=32)


class LevelSet(_Body):
    margin_pp: float
    reason: str | None = None


class LevelClear(_Body):
    reason: str | None = None


RunOutcome = Literal["existing", "inline", "started", "running"]
