"""Exact confirmation of MinHash candidates (027 FR-027.15; FTID 7, traps T3, T12; control M-4).

A candidate pair is reported only when the exact Jaccard similarity of its two shingle sets is at
or above the threshold (Lee et al., arXiv 2107.06499, p.4 and p.13). The MinHash estimate is kept
beside it as ``estimate``. Before 027 the estimate decided: a pair at true J 0.786 was reported a
third of the time, and one at 0.802 half the time.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from src.services.curation import leakage_service as ls
from src.services.curation import minhash as m

#: 204 words make 200 word 5-shingles; replacing the last ``k`` words gives J = (200-k)/(200+k).
L = 204


def _pair(k: int, tag: str) -> tuple[str, str]:
    a = [f"w{tag}x{i}" for i in range(L)]
    b = a[: L - k] + [f"r{tag}x{i}" for i in range(k)]
    return " ".join(a), " ".join(b)


def _sided(texts: list[str], sides: list[str]) -> pa.Table:
    n = len(texts)
    return pa.table(
        {
            "text": texts,
            "_dw_row_key": [f"k{i}" for i in range(n)],
            ls.SIDE: sides,
        }
    )


def _v2_params() -> dict[str, Any]:
    params = ls.leakage_params(None, 0.8)
    assert params["near_pairs"] == ls.NEAR_PAIRS_EXACT
    return params


# --- minhash: the one function per statistic (IC-2) ----------------------------------------------


def test_shingle_sets_are_sorted_unique_and_exact_is_the_jaccard_of_them() -> None:
    a, b = _pair(24, "s")
    sa, sb = m.shingle_sets([a, b], "word", 5)
    assert sa.dtype == np.uint64 and np.all(np.diff(sa.astype(np.int64)) > 0)
    assert m.exact(sa, sb) == pytest.approx(176 / 224)
    assert m.exact(sa, sb) == m.exact_jaccard(set(sa.tolist()), set(sb.tolist()))
    empty = np.array([], dtype=np.uint64)
    assert m.exact(empty, empty) == 1.0 and m.exact(sa, empty) == 0.0


def test_confirm_pairs_keeps_only_pairs_at_or_above_the_threshold_with_their_exact_value() -> None:
    """M-4: a confirm step that passes a candidate through without its exact value goes red."""
    near = _pair(22, "n")  # 178/222 = 0.802
    far = _pair(24, "f")  # 176/224 = 0.786
    sets = m.shingle_sets([*near, *far], "word", 5)
    confirmed = m.confirm_pairs(sets, [(0, 1), (2, 3), (0, 2)], 0.8)
    assert confirmed == {(0, 1): pytest.approx(178 / 222)}


def test_confirm_pairs_at_exactly_the_threshold_is_kept() -> None:
    sets = [np.array([1, 2, 3, 4, 5], dtype=np.uint64), np.array([1, 2, 3, 4], dtype=np.uint64)]
    assert m.confirm_pairs(sets, [(0, 1)], 0.8) == {(0, 1): 0.8}


# --- leakage under every_crossing_pair_exact/v2 --------------------------------------------------


@pytest.mark.parametrize(("k", "low", "high"), [(24, 0.0, 0.0), (22, 0.9, 1.0)])
def test_reported_share_by_true_similarity(k: int, low: float, high: float) -> None:
    """FR-027.15 AC: J 0.786 reported in 0% of seeds, J 0.802 in at least 90% (today 33.6% and
    51.4%). The NC (accept on the estimate again) reports the 0.786 pair about a third of the time.
    """
    params = _v2_params()
    seeds = range(60)
    reported = 0
    for seed in seeds:
        a, b = _pair(k, f"{k}s{seed}")
        summary, pairs = ls.check_table(_sided([a, b], ["train", "test"]), ["text"], params, seed)
        if summary["near_pairs"]:
            reported += 1
            (pair,) = pairs
            assert pair["statistic"] == pytest.approx((200 - k) / (200 + k))
            assert "estimate" in pair
    assert low <= reported / len(seeds) <= high


def test_the_pair_statistic_is_exact_and_the_estimate_is_kept() -> None:
    a, b = _pair(10, "e")  # 190/210 = 0.905
    summary, (pair,) = ls.check_table(_sided([a, b], ["train", "test"]), ["text"], _v2_params(), 7)
    sigs = m.signatures_for([a, b], kind="word", size=5, count=128, seed=7)
    assert pair["statistic"] == pytest.approx(190 / 210)
    assert pair["estimate"] == pytest.approx(m.jaccard_estimate(sigs[0], sigs[1]))
    assert summary["confirmed"] == "exact_jaccard"


def test_one_signature_for_two_different_texts_is_still_confirmed_exactly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T3: two texts that share one signature were emitted at 1.0 without a comparison. With
    exact confirmation they go through ``exact`` like every other candidate."""
    a, b = _pair(60, "t")  # 140/260 = 0.538: far below the threshold
    real = m.signatures_for

    def one_signature(texts: Any, **kw: Any) -> np.ndarray:
        sigs = real(texts, **kw)
        sigs[:] = sigs[0]  # every text gets the first text's signature
        return sigs

    monkeypatch.setattr(m, "signatures_for", one_signature)
    summary, pairs = ls.check_table(_sided([a, b], ["train", "test"]), ["text"], _v2_params(), 3)
    assert summary["near_pairs"] == {} and pairs == []
    # and a pair that IS near on one signature is reported with its exact value
    c, d = _pair(10, "u")
    summary, (pair,) = ls.check_table(_sided([c, d], ["train", "test"]), ["text"], _v2_params(), 3)
    assert pair["statistic"] == pytest.approx(190 / 210) and pair["estimate"] == 1.0


def test_v1_params_keep_the_estimate_reading() -> None:
    """A stored v1 report is re-read as it was: the estimate decides, no ``estimate`` key."""
    params = _v2_params()
    params["near_pairs"] = ls.NEAR_PAIRS
    a, b = _pair(10, "v")
    summary, (pair,) = ls.check_table(_sided([a, b], ["train", "test"]), ["text"], params, 7)
    assert "estimate" not in pair and "confirmed" not in summary
    sigs = m.signatures_for([a, b], kind="word", size=5, count=128, seed=7)
    assert pair["statistic"] == pytest.approx(m.jaccard_estimate(sigs[0], sigs[1]))


# --- leakage_check@1.1.0 (FR-027.17; T11) ---------------------------------------------------------


def test_leakage_check_1_1_0_is_registered_after_1_0_0_and_reports_stay_on_1_0_0() -> None:
    """Wiring: remove ``LeakageCheckV11`` from ``CURATION_OPERATORS`` and this goes red. The API
    report identity changes through params only (T11), so ``REPORT_OPERATORS`` is unchanged."""
    from src.operators.native.curation import CURATION_OPERATORS, REPORT_OPERATORS
    from src.operators.native.curation.leakage_check import LeakageCheck, LeakageCheckV11
    from tests.support.curation_fixtures import registry

    reg = registry()
    assert reg.current_version("leakage_check") == "1.1.0"
    assert reg.entry("leakage_check", "1.1.0").state == "allowed"
    order = [c for c in CURATION_OPERATORS if c.manifest.name == "leakage_check"]
    assert order == [LeakageCheck, LeakageCheckV11]
    assert REPORT_OPERATORS["leakage"] is LeakageCheck


def test_the_1_1_0_step_reads_as_check_table_v2(data_dir: Any) -> None:
    from tests.fixtures.humor_pool import with_system_columns
    from tests.support.curation_fixtures import run_operator

    near, far = _pair(10, "p"), _pair(24, "q")
    rows = [(near[0], "train"), (near[1], "test"), (far[0], "train"), (far[1], "test")]
    table = with_system_columns([{"text": t} for t, _ in rows])
    table = table.set_column(
        table.schema.get_field_index("_dw_split"), "_dw_split", pa.array([s for _, s in rows])
    )
    sink: list[dict[str, Any]] = []
    run_operator(
        "leakage_check", {}, table, {"text": "content"}, report_sink=sink, version="1.1.0", seed=5
    )
    expected, _ = ls.check_table(
        table.append_column(ls.SIDE, table.column("_dw_split")), ["text"], _v2_params(), 5
    )
    for key in ("near_pairs", "band_layout", "recall_at_threshold", "confirmed"):
        assert sink[0][key] == expected[key], key
    assert sink[0]["near_pairs"] == {"test|train": 1}
