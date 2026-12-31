"""``n_min`` bounds on the contamination and J-Lens overlap requests (027 FR-027.19; review 027 F5
survivor M13 and F6). The floor is 8 words; ``n_min`` above the run's ``n`` (or the default 13
when ``n`` is not given) is refused, because a row would then be read at more words than ``n``."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.schemas.curation import ContaminationRun
from src.schemas.jlens import OverlapRun

BODIES = [
    pytest.param(ContaminationRun, {"benchmark_source_ids": ["s"]}, id="contamination"),
    pytest.param(OverlapRun, {"fit_version_id": "f", "eval_version_ids": ["e"]}, id="overlap"),
]


@pytest.mark.parametrize("model,extra", BODIES)
def test_n_min_floor_boundary(model, extra) -> None:
    with pytest.raises(ValidationError):
        model(**extra, n_min=7)
    assert model(**extra, n_min=8).n_min == 8


@pytest.mark.parametrize("model,extra", BODIES)
def test_n_min_above_n_is_refused(model, extra) -> None:
    with pytest.raises(ValidationError, match="n_min"):
        model(**extra, n=10, n_min=11)
    assert model(**extra, n=10, n_min=10).n_min == 10


@pytest.mark.parametrize("model,extra", BODIES)
def test_n_min_is_held_to_the_default_n_when_n_is_absent(model, extra) -> None:
    with pytest.raises(ValidationError, match="n_min"):
        model(**extra, n_min=14)
    assert model(**extra, n_min=13).n_min == 13


def test_the_default_n_is_the_services_own() -> None:
    from src.schemas import curation
    from src.services.curation.contamination_service import DEFAULT_N

    assert curation.CONTAMINATION_DEFAULT_N == DEFAULT_N


def test_overlap_n_below_the_default_n_min_is_refused() -> None:
    """Review 027 round 2 (F-C): the overlap check always reads with ``n_min`` (default 8), so an
    ``n`` under 8 with ``n_min`` absent would read rows at more words than ``n``."""
    with pytest.raises(ValidationError, match="n_min"):
        OverlapRun(fit_version_id="f", eval_version_ids=["e"], n=5)
    assert OverlapRun(fit_version_id="f", eval_version_ids=["e"], n=8).n == 8


def test_contamination_without_n_min_keeps_short_n() -> None:
    """A plain contamination check reads no ``n_min`` at all, so ``n`` 3-7 stays valid there."""
    assert ContaminationRun(benchmark_source_ids=["s"], n=5).n == 5


def test_the_overlap_default_n_min_is_the_services_own() -> None:
    from src.schemas import jlens
    from src.services.jlens.overlap import N_MIN

    assert jlens.OVERLAP_DEFAULT_N_MIN == N_MIN
