"""P-21: is an evaluating detector separate from the one it evaluates (FR-009.71, FR-009.79)?

Two probes are separate when their IDs differ, the row keys each was trained on are disjoint, AND
no training row of one is a near duplicate of a training row of the other (TD-027-2, 027 FPRD
OQ-4). A probe whose training rows cannot be traced (report -> run -> train view -> 009's
registration -> version and split -> row keys) is ``unprovable``: the check FAILS CLOSED, never
assumes separate. Two probes on the same model and layer are separate but carry a warning.

The near check is the leakage check's own (``leakage_service.check_table`` under
``leakage_params``: MinHash candidates under the recall layout, each CONFIRMED by its exact
Jaccard over word 5-gram shingles, threshold ``DEFAULT_THRESHOLD``), run on the two probes'
training texts as two sides, so the two checks agree on what a near duplicate is. Two rows with
identical text under different keys count too. When either probe's training text cannot be read,
or the check refuses (too many candidates), the near check is ``not_run`` and the verdict is
``unprovable``: a near check that did not run is never reported as passed.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Literal

import pyarrow as pa

from ..curation import leakage_service
from ..curation.errors import CurationError
from ..row_keys import EXACT_PROOF_BASIS

Verdict = Literal["separate", "not_separate", "unprovable"]
#: ``passed``: run, no pair found; ``found``: run, near pairs found; ``not_run``: not run (decided
#: before it, or the text could not be read): never read as passed.
NearCheck = Literal["passed", "found", "not_run"]

#: The basis of a result whose near check ran: exact row keys AND exact-Jaccard-confirmed near pairs.
NEAR_PROOF_BASIS = "exact_row_key+near_jaccard"
#: The MinHash seed of the near check. Fixed, so a separation reads the same on every refresh.
NEAR_SEED = 0
_TEXT = "text"


@dataclass(frozen=True)
class ProbeTrace:
    probe_id: str
    model_id: str | None
    layer: int | None
    #: None when any link of the trace is missing.
    train_row_keys: Collection[str] | None
    missing_link: str | None = None
    #: TD-027-2: each training row's content text by row key; None when it cannot be read.
    train_texts: Mapping[str, str] | None = None
    #: Why ``train_texts`` is None (shown in the reason).
    text_missing: str | None = None


@dataclass(frozen=True)
class SeparationResult:
    verdict: Verdict
    reason: str
    warnings: list[str] = field(default_factory=list)
    shared_rows: int = 0
    #: 027 FR-027.19: what the row comparison proves. ``exact_row_key`` alone when the near check
    #: did not run; ``NEAR_PROOF_BASIS`` when it did (TD-027-2).
    basis: str = EXACT_PROOF_BASIS
    near_check: NearCheck = "not_run"
    #: Training-row pairs across the two probes with identical text or exact Jaccard >= threshold.
    near_pairs: int = 0
    near_threshold: float | None = None
    recall_at_threshold: float | None = None


@dataclass(frozen=True)
class NearResult:
    pairs: int
    threshold: float
    recall: float | None


def near_pairs(a: Mapping[str, str], b: Mapping[str, str]) -> NearResult:
    """Pairs of rows, one from each probe's training texts, that the leakage check calls exact
    (identical text) or near (exact Jaccard at or above its threshold)."""
    keys = [*a.keys(), *b.keys()]
    table = pa.table(
        {
            "_dw_row_key": pa.array(keys, pa.string()),
            _TEXT: pa.array([*a.values(), *b.values()], pa.string()),
            leakage_service.SIDE: pa.array(["a"] * len(a) + ["b"] * len(b), pa.string()),
        }
    )
    params = leakage_service.leakage_params(None, None)
    result, _ = leakage_service.check_table(table, [_TEXT], params, NEAR_SEED)
    count = sum(result["exact_pairs"].values()) + sum(result["near_pairs"].values())
    return NearResult(int(count), float(result["threshold"]), result.get("recall_at_threshold"))


def _unreadable(p: ProbeTrace) -> str | None:
    if p.train_texts is None:
        return p.text_missing or "its training text cannot be read"
    if not any(t.strip() for t in p.train_texts.values()):
        return "its training rows hold no text"
    return None


def separate(a: ProbeTrace, b: ProbeTrace) -> SeparationResult:
    if a.probe_id == b.probe_id:
        return SeparationResult("not_separate", "The two probes are the same probe.")
    for p in (a, b):
        if p.train_row_keys is None:
            return SeparationResult(
                "unprovable",
                f"Probe {p.probe_id}'s training rows cannot be traced"
                + (f" ({p.missing_link})" if p.missing_link else "")
                + "; separation is not assumed.",
            )
    assert a.train_row_keys is not None and b.train_row_keys is not None
    shared = len(set(a.train_row_keys) & set(b.train_row_keys))
    if shared:
        return SeparationResult(
            "not_separate",
            f"The probes share {shared:,} training rows.",
            shared_rows=shared,
        )
    for p in (a, b):
        why = _unreadable(p)
        if why is not None:
            return SeparationResult(
                "unprovable",
                f"No exact shared training row, but probe {p.probe_id}'s training text cannot be "
                f"read ({why}); near duplicates cannot be ruled out, so separation is not assumed.",
            )
    assert a.train_texts is not None and b.train_texts is not None
    try:
        near = near_pairs(a.train_texts, b.train_texts)
    except CurationError as exc:
        return SeparationResult(
            "unprovable",
            f"No exact shared training row, but the near-duplicate check did not run "
            f"({exc.code}); separation is not assumed.",
        )
    if near.pairs:
        return SeparationResult(
            "not_separate",
            f"No exact shared training row, but {near.pairs:,} pairs of training rows are near "
            f"duplicates (identical text, or exact Jaccard at or above {near.threshold:.2f}).",
            basis=NEAR_PROOF_BASIS,
            near_check="found",
            near_pairs=near.pairs,
            near_threshold=near.threshold,
            recall_at_threshold=near.recall,
        )
    warnings: list[str] = []
    if a.model_id is not None and a.model_id == b.model_id and a.layer == b.layer:
        warnings.append(
            f"Both probes read model {a.model_id} at layer {a.layer}; they may share a direction "
            "even on disjoint rows."
        )
    recall = f"; pairs at exactly {near.threshold:.2f} are found with chance {near.recall:.2f}"
    return SeparationResult(
        "separate",
        "Different probes with no exact shared training row and no near-duplicate pair (exact "
        f"Jaccard at or above {near.threshold:.2f}"
        + (recall if near.recall is not None else "")
        + ").",
        warnings,
        basis=NEAR_PROOF_BASIS,
        near_check="passed",
        near_threshold=near.threshold,
        recall_at_threshold=near.recall,
    )
