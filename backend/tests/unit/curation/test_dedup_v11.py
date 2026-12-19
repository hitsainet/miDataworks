"""``dedup_minhash@1.1.0``: recall layout, exact confirmation, representative groups (027 FR-027.18;
findings F06, N03, N04; FTID 7, trap T4; control M-8).

A row is dropped only when its EXACT Jaccard similarity with the kept row it names is at or above the
threshold, so no chain of near pairs drops a row below it, and every drop event records that value.
``@1.0.0`` is unchanged: it stays the rebuild path of pinned recipes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from src.operators.native.curation import CURATION_OPERATORS
from src.operators.native.curation.dedup_minhash import DedupMinhash, DedupMinhashV11
from src.services.curation import minhash as m
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import registry, run_operator

TEXT = {"text": "content"}
L = 204  # 200 word 5-shingles per text


def _words(tag: str, n: int = L) -> list[str]:
    return [f"{tag}x{i}" for i in range(n)]


def _table(texts: list[str], splits: list[str] | None = None) -> pa.Table:
    t = with_system_columns([{"text": x} for x in texts])
    if splits:
        t = t.set_column(t.schema.get_field_index("_dw_split"), "_dw_split", pa.array(splits))
    return t


def _run(texts: list[str], seed: int = 1, version: str = "1.1.0", **params: Any) -> Any:
    sink: list[dict[str, Any]] = []
    ran = run_operator(
        "dedup_minhash",
        {"threshold": 0.8, **params},
        _table(texts),
        TEXT,
        seed=seed,
        report_sink=sink,
        version=version,
    )
    return ran, sink[0]


def test_1_1_0_is_the_current_version_and_registered_after_1_0_0() -> None:
    """Wiring: remove ``DedupMinhashV11`` from ``CURATION_OPERATORS`` and this goes red."""
    reg = registry()
    assert reg.current_version("dedup_minhash") == "1.1.0"
    assert reg.entry("dedup_minhash", "1.1.0").state == "allowed"
    order = [c for c in CURATION_OPERATORS if c.manifest.name == "dedup_minhash"]
    assert order == [DedupMinhash, DedupMinhashV11]


def test_a_chain_never_drops_a_row_below_the_threshold(data_dir: Path) -> None:
    """F06/N04 chain fixture: a~b at 0.887, b~c at 0.887, a~c at 0.786. Union-find (1.0.0) dropped
    c against a with a value below 0.8 in 82 of 300 seeds. NC: union-find again goes red."""
    low = 0
    for seed in range(40):
        a = _words(f"c{seed}")
        b = a[: L - 12] + _words(f"d{seed}", 12)
        c = _words(f"f{seed}", 12) + b[12:]
        ran, report = _run([" ".join(a), " ".join(b), " ".join(c)], seed=seed)
        for e in ran.events.to_pylist():
            assert e["statistic_name"] == "jaccard_exact"
            assert '">="' in e["threshold"] or ">=" in e["threshold"]
            low += e["statistic_value"] < 0.8
    assert low == 0


def test_the_recorded_value_is_the_exact_jaccard_with_the_named_kept_row(data_dir: Path) -> None:
    a = _words("k")
    b = a[: L - 10] + _words("j", 10)  # 190/210
    table = _table([" ".join(a), " ".join(b)])
    keys = table.column("_dw_row_key").to_pylist()
    ran, report = _run([" ".join(a), " ".join(b)])
    (e,) = ran.events.to_pylist()
    texts = {keys[0]: " ".join(a), keys[1]: " ".join(b)}
    sets = m.shingle_sets([texts[e["row_key"]], texts[e["related_row_key"]]], "word", 5)
    assert e["statistic_value"] == pytest.approx(m.exact(*sets)) == pytest.approx(190 / 210)
    assert report["confirmed"] == "exact_jaccard"
    assert report["rows_dropped"] == 1


def test_pairs_at_0_802_are_grouped_in_at_least_90_percent_of_seeds(data_dir: Path) -> None:
    """FR-027.18 AC (today 14.5% under 8 x 16)."""
    grouped = 0
    seeds = range(60)
    for seed in seeds:
        a = _words(f"g{seed}")
        b = a[: L - 22] + _words(f"h{seed}", 22)  # 178/222 = 0.802
        ran, _ = _run([" ".join(a), " ".join(b)], seed=seed)
        grouped += ran.events.num_rows == 1
    assert grouped / len(seeds) >= 0.9


def test_preview_and_run_agree(data_dir: Path) -> None:
    """N03: the preview uses the run's layout and exact values. Every dropped row's preview value
    is at or above the value its drop records (which is at or above the threshold); every row whose
    preview is below the threshold is kept."""
    texts = []
    for t in range(6):
        a = _words(f"p{t}")
        texts += [" ".join(a), " ".join(a[: L - 16] + _words(f"q{t}", 16))]  # 0.852
    texts.append("an unrelated short line")
    table = _table(texts)

    class Ctx:
        input_reader = None
        content_columns = ["text"]
        step_seed = 4

    stats = DedupMinhashV11().compute_statistics(table, {"threshold": 0.8}, Ctx())  # type: ignore[arg-type]
    preview = dict(
        zip(
            table.column("_dw_row_key").to_pylist(), stats["jaccard_exact"].to_pylist(), strict=True
        )
    )
    ran, _ = _run(texts, seed=4)
    dropped = {e["row_key"]: e["statistic_value"] for e in ran.events.to_pylist()}
    for key, value in dropped.items():
        assert preview[key] >= value >= 0.8
    for key, value in preview.items():
        if value < 0.8:
            assert key not in dropped
    assert all(v == pytest.approx(184 / 216) or v == 0.0 for v in preview.values())


def test_cross_split_matches_are_reported_not_dropped(data_dir: Path) -> None:
    a = _words("x")
    sink: list[dict[str, Any]] = []
    ran = run_operator(
        "dedup_minhash",
        {"threshold": 0.8},
        _table([" ".join(a), " ".join(a[:-4] + _words("y", 4))], ["train", "test"]),
        TEXT,
        report_sink=sink,
        version="1.1.0",
    )
    assert ran.events.num_rows == 0 and ran.output.num_rows == 2
    assert sink[0]["cross_split_group_count"] == 1


def test_every_member_of_a_bucket_is_compared_not_only_the_first(data_dir: Path) -> None:
    """T4: ``candidate_pairs`` links each bucket to its first member only. Row c is near b alone
    (not a); 1.0.0's star never compares b with c when a heads the bucket."""
    sigs = m.signatures_for(["one", "two", "three"], kind="word", size=5, count=128, seed=1)
    sigs[:] = sigs[0]  # one bucket for all three

    sets = [
        np.arange(0, 100, dtype=np.uint64),
        np.arange(1000, 1100, dtype=np.uint64),
        np.arange(1001, 1100, dtype=np.uint64),
    ]
    layout = m.recall_layout(128, 0.8, 0.9)
    rep_of, values = m.representative_groups(sigs, sets, layout, 0.8, max_comparisons=100)
    assert rep_of == {2: 1}
    assert values == {(1, 2): pytest.approx(99 / 100)}


def test_too_many_comparisons_refuse(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The leakage cap (``MAX_NEAR_COMPARISONS``) applies to dedup 1.1.0, with the leakage code."""
    sigs = m.signatures_for(["a"] * 5, kind="word", size=5, count=128, seed=1)
    sets = [np.array([i], dtype=np.uint64) for i in range(5)]  # all different: all representatives
    with pytest.raises(m.TooManyComparisons):
        m.representative_groups(sigs, sets, m.recall_layout(128, 0.8, 0.9), 0.8, max_comparisons=3)
    from src.services.curation import leakage_service

    monkeypatch.setattr(leakage_service, "MAX_NEAR_COMPARISONS", 3)
    a = _words("z")
    texts = [" ".join(a[:-k] + _words(f"v{k}", k)) for k in (1, 2, 3, 4, 5)]
    with pytest.raises(Exception) as raised:
        _run(texts)
    assert "leakage_too_many_candidates" in str(raised.value) or (
        getattr(raised.value, "code", None) == "leakage_too_many_candidates"
    )


def test_v10_rebuilds_identically(data_dir: Path) -> None:
    """M-8: ``dedup_minhash@1.0.0`` keeps its reading (8 x 16, estimates, union-find). Point the
    1.0.0 entry at the 1.1.0 class and this goes red."""
    a = _words("r")
    b = a[: L - 12] + _words("s", 12)
    c = _words("t", 12) + b[12:]
    texts = [" ".join(a), " ".join(b), " ".join(c)]
    ran, report = _run(texts, seed=9, version="1.0.0")
    layout = m.band_layout(128, 0.8)
    assert report["band_layout"] == {"bands": layout.bands, "rows": layout.rows}
    assert "recall_at_threshold" not in report and "confirmed" not in report
    assert {e["statistic_name"] for e in ran.events.to_pylist()} <= {"jaccard_estimate"}
    entry = registry().entry("dedup_minhash", "1.0.0")
    assert entry.manifest is not None
    assert entry.manifest.version == "1.0.0"
    assert entry.manifest.thresholds[0].statistic == "jaccard_estimate"


# --- review 027 F4: within-split dedup when an earlier match is in another split --------------


def test_a_same_split_duplicate_is_dropped_when_the_first_match_is_cross_split() -> None:
    a = (
        "the quick brown fox jumps over the lazy dog and runs far away into the deep dark wood "
        "today"
    )
    b = (
        "a completely different sentence about cooking pasta with garlic olive oil and fresh "
        "basil leaves tonight"
    )
    texts = [a, b, a.replace("today", "now"), a.replace("today", "now")]
    splits = ["test", "train", "train", "train"]
    sigs = m.signatures_for(texts, kind="word", size=5, count=128, seed=1)
    sets = m.shingle_sets(texts, "word", 5)
    rep, _ = m.representative_groups(
        sigs, sets, m.recall_layout(128, 0.8, 0.9), 0.8, max_comparisons=10**6, splits=splits
    )
    # row 2 matches row 0 across splits (reported, kept); row 3 is row 2's same-split duplicate
    assert rep == {2: 0, 3: 2}, rep


_W = [f"w{i}" for i in range(60)]
_CHAIN = [
    " ".join(_W),
    " ".join(_W[:56] + ["x1", "x2", "x3", "x4"]),
    " ".join(["y1", "y2", "y3", "y4"] + _W[4:56] + ["x1", "x2", "x3", "x4"]),
]


def test_a_cross_split_match_is_still_a_representative_of_its_own_split() -> None:
    """J(0,1) = J(1,2) = 0.867, J(0,2) = 0.75; row 0 in test, rows 1-2 in train (review M11)."""
    sigs = m.signatures_for(_CHAIN, kind="word", size=5, count=128, seed=1)
    sets = m.shingle_sets(_CHAIN, "word", 5)
    rep, _ = m.representative_groups(
        sigs,
        sets,
        m.recall_layout(128, 0.8, 0.9),
        0.8,
        max_comparisons=10**6,
        splits=["test", "train", "train"],
    )
    assert rep == {1: 0, 2: 1}, rep


# --- review 027 F3: a templated corpus costs comparisons linear in its rows -------------------


def _templated(n: int, seed: int = 0) -> list[str]:
    """One 60-word body with 3 slot words changed per row: every row shares the bands and no
    pair reaches 0.8, so every row is a representative (the quadratic case before F3)."""
    import random

    rng = random.Random(seed)
    vocab = [f"w{i}" for i in range(20000)]
    base = rng.choices(vocab, k=60)
    texts = []
    for _ in range(n):
        row = list(base)
        for p in rng.sample(range(60), 3):
            row[p] = rng.choice(vocab)
        texts.append(" ".join(row))
    return texts


def test_templated_corpus_comparisons_grow_linearly() -> None:
    """20,000 templated rows: 930k exact comparisons bounded (46 a row), 5.27M unbounded (and
    growing with n). The cap of 64 a row refuses the unbounded grouping."""
    n = 20000
    texts = _templated(n)
    sigs = m.signatures_for(texts, kind="word", size=5, count=128, seed=1)
    sets = m.shingle_sets(texts, "word", 5)
    m.representative_groups(
        sigs, sets, m.recall_layout(128, 0.8, 0.9), 0.8, max_comparisons=64 * n
    )  # never raises TooManyComparisons


def test_one_shared_bucket_costs_at_most_the_bound_per_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every row in one bucket of every band and no pair a match: row ``i`` is compared with
    exactly ``min(i, REPRESENTATIVES_PER_BUCKET)`` representatives (``n * (n - 1) / 2`` before F3).
    """
    n = 300
    sigs = m.signatures_for(["one"] * n, kind="word", size=5, count=128, seed=1)
    sets = [np.array([i], dtype=np.uint64) for i in range(n)]
    calls = 0
    real = m.exact

    def counting(a: np.ndarray, b: np.ndarray) -> float:
        nonlocal calls
        calls += 1
        return real(a, b)

    monkeypatch.setattr(m, "exact", counting)
    rep_of, _ = m.representative_groups(
        sigs, sets, m.recall_layout(128, 0.8, 0.9), 0.8, max_comparisons=10**9
    )
    assert rep_of == {}
    assert calls == sum(min(i, m.REPRESENTATIVES_PER_BUCKET) for i in range(n))


def test_the_report_states_the_representative_bound(data_dir: Path) -> None:
    sink: list[dict[str, Any]] = []
    a = _words("x")
    run_operator(
        "dedup_minhash",
        {"threshold": 0.8},
        _table([" ".join(a), " ".join(a[:-4] + _words("y", 4))], ["train", "train"]),
        TEXT,
        report_sink=sink,
        version="1.1.0",
    )
    assert sink[0]["representatives_per_bucket"] == m.REPRESENTATIVES_PER_BUCKET == 32


def test_the_recall_note_states_the_bound_can_cost_recall(data_dir: Path) -> None:
    """Review 027 round 2 (F-B): ``recall_at_threshold`` is the banding figure; the note says the
    representative bound can lower it on dense templated data (measured ~86% against ~98%)."""
    sink: list[dict[str, Any]] = []
    a = _words("x")
    run_operator(
        "dedup_minhash",
        {"threshold": 0.8},
        _table([" ".join(a), " ".join(a[:-4] + _words("y", 4))], ["train", "train"]),
        TEXT,
        report_sink=sink,
        version="1.1.0",
    )
    assert sink[0]["recall_note"].endswith(m.BOUND_RECALL_NOTE)
    assert m.BOUND_RECALL_NOTE == (
        "Each row is compared with at most 32 earlier kept rows per band bucket, so on dense "
        "templated data (many rows sharing most of their text) fewer near duplicates are found "
        "than this figure says."
    )
