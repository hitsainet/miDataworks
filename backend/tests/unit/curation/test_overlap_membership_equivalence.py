"""DEBT-026-OVL-PERF (026 FTASKS 20.1): the overlap check's membership test moved from ``np.isin``
to a binary search over the already sorted, unique index (``in_sorted``). The answers must be
identical. The reference below is the pre-change ``_share`` and ``boilerplate_hashes``, copied
verbatim with ``np.isin``; the fixture has hits, partial hits, boilerplate, short (unmeasured)
rows, rows measured at their own length and a row matching no item."""

from __future__ import annotations

import random

import numpy as np

from src.services.curation import contamination_service as cs
from src.services.curation.text_stats import word_ngram_hashes, words

VOCAB = [f"t{i}" for i in range(400)]


def _old_share(
    hashes: np.ndarray,
    index: np.ndarray,
    item_hashes: list[set[int]],
    ignored: np.ndarray | None = None,
) -> tuple[float, int | None]:
    found = np.isin(hashes, index)
    if ignored is not None and ignored.size:
        found &= ~np.isin(hashes, ignored)
    share = float(found.mean())
    best = None
    if share > 0:
        mine = set(hashes[found].tolist())
        scores = [(len(mine & item), i) for i, item in enumerate(item_hashes) if mine & item]
        best = max(scores)[1] if scores else None
    return share, best


def _old_boilerplate(texts: list[str], index: np.ndarray, n: int) -> np.ndarray:
    counts: dict[int, int] = {}
    for text in texts:
        hashes = np.unique(np.array(word_ngram_hashes(text, n), dtype=np.int64))
        for h in hashes[np.isin(hashes, index)].tolist():
            counts[h] = counts.get(h, 0) + 1
    return np.array(
        sorted(h for h, c in counts.items() if c > cs.BOILERPLATE_MIN_ROWS), dtype=np.int64
    )


def _old_adaptive(
    texts: list[str], bench: cs.Benchmark, n: int, n_min: int, ignored: dict[int, np.ndarray] | None
) -> list[tuple[float | None, int | None]]:
    out: list[tuple[float | None, int | None]] = []
    for text in texts:
        count = len(words(text))
        if count < n_min:
            out.append((None, None))
            continue
        n_row = max(n_min, min(n, count))
        hashes = np.array(word_ngram_hashes(text, n_row), dtype=np.int64)
        if hashes.size == 0:
            out.append((None, None))
            continue
        index, item_hashes = bench.at(n_row)
        skip = None
        if ignored is not None:
            if n_row not in ignored:
                ignored[n_row] = _old_boilerplate(texts, index, n_row)
            skip = ignored[n_row]
        out.append(_old_share(hashes, index, item_hashes, skip))
    return out


def _fixture() -> tuple[list[str], cs.Benchmark]:
    rng = random.Random(5)
    items = [" ".join(rng.choice(VOCAB) for _ in range(rng.randint(6, 30))) for _ in range(40)]
    footer = "this licence line repeats in many rows of the checked version verbatim ok"
    items.append(footer)
    texts: list[str] = []
    for i in range(300):
        body = [rng.choice(VOCAB) for _ in range(rng.randint(3, 60))]
        if i % 3 == 0:  # embed part of an item: a partial or full hit
            item = items[rng.randrange(len(items) - 1)].split()
            cut = rng.randint(1, len(item))
            body[rng.randint(0, len(body)) : 0] = item[:cut]
        if i % 7 == 0:  # boilerplate: in more than BOILERPLATE_MIN_ROWS rows
            body += footer.split()
        texts.append(" ".join(body))
    bench = cs.Benchmark("v", "version:v", "d", items, np.empty(0, dtype=np.int64), [])
    bench.index, bench.item_hashes = bench.at(cs.DEFAULT_N)
    return texts, bench


def test_in_sorted_matches_isin_including_edges() -> None:
    rng = np.random.default_rng(3)
    index = np.unique(rng.integers(-(2**62), 2**62, size=500, dtype=np.int64))
    values = np.concatenate(
        [rng.choice(index, 200), rng.integers(-(2**62), 2**62, 200, dtype=np.int64)]
    )
    values = np.concatenate([values, [index[0], index[-1], index[-1] + 1, index[0] - 1]])
    assert np.array_equal(cs.in_sorted(values, index), np.isin(values, index))
    empty = np.empty(0, dtype=np.int64)
    assert np.array_equal(cs.in_sorted(values, empty), np.isin(values, empty))
    assert cs.in_sorted(empty, index).size == 0


def test_adaptive_overlap_is_identical_to_the_isin_reading() -> None:
    texts, bench = _fixture()
    for ignored_new, ignored_old in ((None, None), ({}, {})):
        new = cs.overlaps_adaptive(texts, bench, cs.DEFAULT_N, 8, ignored_new)
        old = _old_adaptive(texts, bench, cs.DEFAULT_N, 8, ignored_old)
        assert new == old
        if ignored_new is not None:
            assert ignored_old is not None
            assert ignored_new.keys() == ignored_old.keys()
            for k in ignored_new:
                assert np.array_equal(ignored_new[k], ignored_old[k])
    # the fixture is not vacuous: hits, misses, unmeasured rows and boilerplate are all present
    res = cs.overlaps_adaptive(texts, bench, cs.DEFAULT_N, 8, {})
    assert any(s is None for s, _ in res)
    assert any(s == 0.0 for s, _ in res)
    assert any(s is not None and 0 < s < 1 for s, _ in res)
    per_n: dict[int, np.ndarray] = {}
    cs.overlaps_adaptive(texts, bench, cs.DEFAULT_N, 8, per_n)
    assert sum(a.size for a in per_n.values()) > 0


def test_single_n_overlap_is_identical_to_the_isin_reading() -> None:
    texts, bench = _fixture()
    ignored = cs.boilerplate_hashes(texts, bench.index, cs.DEFAULT_N)
    assert np.array_equal(ignored, _old_boilerplate(texts, bench.index, cs.DEFAULT_N))
    new = cs.overlaps(texts, bench, cs.DEFAULT_N, ignored)
    old = []
    for text in texts:
        hashes = np.array(word_ngram_hashes(text, cs.DEFAULT_N), dtype=np.int64)
        old.append(
            (None, None)
            if hashes.size == 0
            else _old_share(hashes, bench.index, bench.item_hashes, ignored)
        )
    assert new == old
