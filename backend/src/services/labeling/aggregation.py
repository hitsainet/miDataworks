"""One aggregation function for every path that combines judges' verdicts (027 FR-027.1 - .3;
FTID 027 sections 2 and 3).

:func:`aggregate_labels` takes the WHOLE run (every row's votes, keyed by row), because
Dawid-Skene needs every row and the ENH-007 chains assert one call per run (FTID IC-5). The label
run engine's aggregate runs and the J-Lens labels table both call it; nothing else aggregates.

``plurality`` (the default) is today's rule, named for what it is: the most-voted value wins, a tie
of the top two is ``excluded``, and the winner's share of the votes cast is stated, with the flag
``no_majority`` when that share is not above one half. ``excluded`` is a vote like any other (T5).

``dawid_skene`` fits each judge's confusion matrix by EM (Dawid and Skene 1979; the E-step as
verified in ``passonneau2014_annotation_model`` p.5) and stores each row's posterior. It is refused
(``aggregation_method_refused``) when a row has fewer than :data:`DS_MIN_LABELS` votes or the run
has fewer than :data:`DS_MIN_ROWS` rows.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from ...core.errors import UnprocessableError
from ...rules.next_step import next_for

Method = Literal["plurality", "dawid_skene"]
METHODS: tuple[str, ...] = ("plurality", "dawid_skene")
METHOD_VERSION = "dw.aggregation/v2"

#: A winner needs MORE than this share of the votes cast to be a majority (FR-027.1).
MAJORITY_ABOVE = 0.5
#: ``to_be_measured`` (experiment ``dw-ds-min-rows``, F02 scenarios on row count); provisional
#: value approved by the operator (Q-OP-21, 2026-12-16). Read through the threshold register.
DS_MIN_ROWS = 200
#: Fewest votes on a row for Dawid-Skene (FTID 027 section 3).
DS_MIN_LABELS = 4
#: Additive smoothing of the M-step and the initial posterior.
DS_EPSILON = 0.01
DS_MAX_ITERATIONS = 200
DS_TOLERANCE = 1e-9
#: The winning-share histogram's bins: (0, 0.1], (0.1, 0.2], ... (0.9, 1.0].
HISTOGRAM_BINS = 10


@dataclass(frozen=True)
class RowAggregate:
    label: str
    flag: str | None
    winning_share: float | None
    posterior: float | None


@dataclass(frozen=True)
class AggregationResult:
    method: Method
    rows: dict[str, RowAggregate]
    ds: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        """The run-level ``aggregation`` block (FTDD 027 section 2), without ``alpha``."""
        histogram = [
            {
                "lo": round(b / HISTOGRAM_BINS, 10),
                "hi": round((b + 1) / HISTOGRAM_BINS, 10),
                "rows": 0,
            }
            for b in range(HISTOGRAM_BINS)
        ]
        for row in self.rows.values():
            if row.winning_share is not None:
                b = min(
                    HISTOGRAM_BINS - 1, max(0, int(np.ceil(row.winning_share * HISTOGRAM_BINS)) - 1)
                )
                histogram[b]["rows"] += 1
        return {
            "method": self.method,
            "method_version": METHOD_VERSION,
            "rows": len(self.rows),
            "no_majority_rows": sum(1 for r in self.rows.values() if r.flag == "no_majority"),
            "ties": sum(
                1 for r in self.rows.values() if r.label == "excluded" and r.flag == "disagreement"
            ),
            "winning_share_histogram": histogram,
            "ds": self.ds,
        }


def _flag_for(share: float, voted: int, cast: int) -> str | None:
    if share == 1.0:
        return None if voted == cast else "missing_verdict"
    return "disagreement" if share > MAJORITY_ABOVE else "no_majority"


def plurality(votes: Sequence[str | None]) -> RowAggregate:
    """One row by plurality (FTID 027 section 2, the exact rule)."""
    cast = [v for v in votes if v is not None]
    if not cast:
        return RowAggregate("excluded", "no_verdicts", None, None)
    ranked = Counter(cast).most_common()
    share = ranked[0][1] / len(cast)
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return RowAggregate("excluded", "disagreement", share, None)
    return RowAggregate(ranked[0][0], _flag_for(share, len(cast), len(votes)), share, None)


# --- Dawid-Skene ----------------------------------------------------------------------------------


def ds_refusal(rows: int, min_labels_seen: int) -> dict[str, Any] | None:
    """The refusal's details when Dawid-Skene cannot be fitted, else ``None``. The one rule, called
    by the route before queueing and by :func:`aggregate_labels` itself."""
    if min_labels_seen >= DS_MIN_LABELS and rows >= DS_MIN_ROWS:
        return None
    return {
        "rows": rows,
        "min_labels_seen": min_labels_seen,
        "needs": {"min_labels_per_row": DS_MIN_LABELS, "min_rows": DS_MIN_ROWS},
    }


def refusal_error(
    details: dict[str, Any], run_ids: Sequence[str] | None = None
) -> UnprocessableError:
    args: dict[str, Any] = {"method": "plurality"}
    if run_ids is not None:
        args = {"run_ids": list(run_ids), **args}
    return UnprocessableError(
        f"Dawid-Skene needs at least {DS_MIN_LABELS} verdicts on every row and at least "
        f"{DS_MIN_ROWS} rows; this run has {details['rows']} rows and as few as "
        f"{details['min_labels_seen']} verdicts on a row. Aggregate with plurality instead.",
        code="aggregation_method_refused",
        details={
            **details,
            "next": next_for(
                "dataworks_aggregate_judges", args, "aggregate the same runs by plurality"
            ),
        },
    )


def _observations(y: Sequence[Sequence[int | None]], k: int) -> np.ndarray:
    """One-hot observations ``O[i, j, m]`` (1 when judge ``j`` gave row ``i`` category ``m``)."""
    n = len(y)
    j = max((len(r) for r in y), default=0)
    out = np.zeros((n, j, k))
    for i, row in enumerate(y):
        for jj, v in enumerate(row):
            if v is not None:
                out[i, jj, v] = 1.0
    return out


def _e_step(log_pi: np.ndarray, log_theta: np.ndarray, obs: np.ndarray) -> np.ndarray:
    # q[i,k] ∝ π_k · Π_{j observed} θ[j,k,y_ij], in logs, then normalised.
    logs = log_pi[None, :] + np.einsum("ijm,jkm->ik", obs, log_theta)
    logs -= logs.max(axis=1, keepdims=True)
    q: np.ndarray = np.exp(logs)
    out: np.ndarray = q / q.sum(axis=1, keepdims=True)
    return out


def e_step(
    pi: Sequence[float],
    theta: Sequence[Sequence[Sequence[float]]],
    y: Sequence[Sequence[int | None]],
) -> list[list[float]]:
    """One E-step: ``pi[k]``, ``theta[j][k][m]`` (judge ``j`` says ``m`` when the truth is ``k``),
    ``y[i][j]`` a category index or ``None``. Exposed for the worked example (FTID 027 section 3).
    """
    pi_a = np.asarray(pi, dtype=float)
    theta_a = np.asarray(theta, dtype=float)
    q = _e_step(np.log(pi_a), np.log(theta_a), _observations(y, len(pi_a)))
    rows: list[list[float]] = q.tolist()
    return rows


def _m_step(q: np.ndarray, obs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    totals = DS_EPSILON + q.sum(axis=0)
    pi = totals / totals.sum()
    counts = DS_EPSILON + np.einsum("ik,ijm->jkm", q, obs)
    theta = counts / counts.sum(axis=2, keepdims=True)
    return pi, theta


@dataclass
class DawidSkeneFit:
    categories: list[str]
    keys: list[str]
    q: np.ndarray
    pi: np.ndarray
    theta: np.ndarray
    iterations: int
    converged: bool
    _index: dict[str, int] = field(default_factory=dict, repr=False)

    def best(self, key: str) -> int | None:
        """The row's most probable category, ``None`` on an exact tie."""
        row = self.q[self._index[key]]
        top = int(np.argmax(row))
        if int(np.sum(row == row[top])) > 1:
            return None
        return top


def _categories(
    votes_by_row: Mapping[str, Sequence[str | None]], order: Sequence[str]
) -> list[str]:
    """The rubric's order first, EVERY entry of it (review 027 F7: a category nobody chose this
    run keeps its place, with a smoothed prior), then any other voted category, sorted."""
    seen = {v for votes in votes_by_row.values() for v in votes if v is not None}
    first = list(dict.fromkeys(order))
    return first + sorted(seen - set(first))


def fit_dawid_skene(
    votes_by_row: Mapping[str, Sequence[str | None]], *, label_order: Sequence[str] = ()
) -> DawidSkeneFit:
    """Fit by EM (no refusal: :func:`aggregate_labels` decides whether a run may be fitted)."""
    categories = _categories(votes_by_row, label_order)
    index = {c: i for i, c in enumerate(categories)}
    keys = list(votes_by_row)
    y = [[None if v is None else index[v] for v in votes_by_row[k]] for k in keys]
    obs = _observations(y, len(categories))
    counts = DS_EPSILON + obs.sum(axis=1)
    q = counts / counts.sum(axis=1, keepdims=True)
    pi, theta = _m_step(q, obs)
    converged, iterations = False, 0
    while iterations < DS_MAX_ITERATIONS:
        iterations += 1
        new_q = _e_step(np.log(pi), np.log(theta), obs)
        delta = float(np.max(np.abs(new_q - q))) if q.size else 0.0
        q = new_q
        pi, theta = _m_step(q, obs)
        if delta < DS_TOLERANCE:
            converged = True
            break
    return DawidSkeneFit(
        categories, keys, q, pi, theta, iterations, converged, {k: i for i, k in enumerate(keys)}
    )


def _dawid_skene(
    votes_by_row: Mapping[str, Sequence[str | None]], label_order: Sequence[str]
) -> AggregationResult:
    fit = fit_dawid_skene(votes_by_row, label_order=label_order)
    rows: dict[str, RowAggregate] = {}
    for key, votes in votes_by_row.items():
        cast = [v for v in votes if v is not None]
        top = fit.best(key)
        posterior = float(np.max(fit.q[fit._index[key]]))
        if top is None:
            share = Counter(cast).most_common(1)[0][1] / len(cast)
            rows[key] = RowAggregate("excluded", "disagreement", share, posterior)
            continue
        label = fit.categories[top]
        share = sum(1 for v in cast if v == label) / len(cast)
        rows[key] = RowAggregate(label, _flag_for(share, len(cast), len(votes)), share, posterior)
    ds = {
        "iterations": fit.iterations,
        "converged": fit.converged,
        "min_rows": DS_MIN_ROWS,
        "prior": {c: float(p) for c, p in zip(fit.categories, fit.pi, strict=True)},
    }
    return AggregationResult("dawid_skene", rows, ds)


def aggregate_labels(
    votes_by_row: Mapping[str, Sequence[str | None]],
    *,
    label_order: Sequence[str] = (),
    method: Method = "plurality",
) -> AggregationResult:
    """Aggregate a whole run: ``votes_by_row`` maps each row key to its judges' verdicts (``None``
    for a judge with no usable verdict on that row)."""
    if method == "plurality":
        return AggregationResult(
            "plurality", {key: plurality(votes) for key, votes in votes_by_row.items()}
        )
    if method == "dawid_skene":
        min_seen = min(
            (sum(1 for v in votes if v is not None) for votes in votes_by_row.values()), default=0
        )
        refused = ds_refusal(len(votes_by_row), min_seen)
        if refused is not None:
            raise refusal_error(refused)
        return _dawid_skene(votes_by_row, label_order)
    raise ValueError(f"method must be one of {METHODS}, not {method!r}")
