"""MinHash with locality-sensitive hashing (FR-004.13, 004.20; FTID 004 §7.5; P-18 lexical basis).

Pure. Shingles (word or character n-grams) are hashed with ``blake2b`` and reduced to 32 bits;
permutation ``i`` is ``((a_i * h + b_i) mod p) mod 2^32`` with the Mersenne prime ``p = 2^61 - 1`` and
``a_i, b_i`` drawn from the step seed. Keeping ``h, a, b < 2^32`` makes ``a*h + b < 2^64``, so the
product never overflows numpy's uint64 (FTID §7.5 named 64-bit shingle hashes; 32 bits is the
overflow-free form, recorded). Bands: ``b`` bands of ``r`` rows with ``b * r = permutations``, chosen
so the S-curve midpoint ``(1/b)^(1/r)`` is nearest the threshold, and recorded with every result.
"""

from __future__ import annotations

import hashlib
import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

MERSENNE = (1 << 61) - 1
MASK32 = 0xFFFFFFFF
_WORD = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class BandLayout:
    bands: int
    rows: int

    @property
    def midpoint(self) -> float:
        return float((1.0 / self.bands) ** (1.0 / self.rows))


def shingles(text: str, kind: str = "word", size: int = 5) -> np.ndarray:
    """32-bit hashes of the text's shingles; a text shorter than one shingle is one shingle."""
    if kind == "char":
        source = " ".join(text.lower().split())
        grams = [source[i : i + size] for i in range(max(1, len(source) - size + 1))]
    else:
        tokens = _WORD.findall(text.lower())
        grams = [" ".join(tokens[i : i + size]) for i in range(max(1, len(tokens) - size + 1))]
    unique = sorted(set(grams))
    return np.fromiter(
        (
            int.from_bytes(hashlib.blake2b(g.encode("utf-8"), digest_size=4).digest(), "big")
            for g in unique
        ),
        dtype=np.uint64,
        count=len(unique),
    )


def permutations(count: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    a = rng.integers(1, MASK32, size=count, dtype=np.uint64)
    b = rng.integers(0, MASK32, size=count, dtype=np.uint64)
    return a, b


def signature(hashes: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The MinHash signature (one uint32 per permutation) of one row's shingle hashes."""
    if hashes.size == 0:
        return np.full(a.shape[0], MASK32, dtype=np.uint32)
    values = (np.outer(hashes, a) + b) % np.uint64(MERSENNE) & np.uint64(MASK32)
    result: np.ndarray = values.min(axis=0).astype(np.uint32)
    return result


def band_layout(permutation_count: int, threshold: float) -> BandLayout:
    """The (bands, rows) split whose S-curve midpoint is nearest ``threshold``."""
    options = [
        BandLayout(permutation_count // r, r)
        for r in range(1, permutation_count + 1)
        if permutation_count % r == 0
    ]
    return min(options, key=lambda o: (abs(o.midpoint - threshold), o.rows))


def candidate_chance(layout: BandLayout, similarity: float) -> float:
    """The chance that two rows of this ``similarity`` share at least one band (the S-curve)."""
    return float(1.0 - (1.0 - similarity**layout.rows) ** layout.bands)


def recall_layout(permutation_count: int, threshold: float, recall: float) -> BandLayout:
    """The layout with the most rows per band (the fewest false candidates) that still makes a
    pair AT ``threshold`` a candidate with chance ``recall`` or more.

    :func:`band_layout` puts the S-curve's midpoint near the threshold, so a pair at the threshold
    is a candidate about half the time or less (128 permutations at 0.8: 8 bands of 16 rows, a
    midpoint of 0.878 and a chance of 0.20 at 0.8). Deduplication can afford that; a leakage check
    that says "no pair at or above the threshold" cannot (FU-7a gap (p), 2026-11-27)."""
    options = sorted(
        (
            BandLayout(permutation_count // r, r)
            for r in range(1, permutation_count + 1)
            if permutation_count % r == 0
        ),
        key=lambda o: -o.rows,
    )
    for option in options:
        if candidate_chance(option, threshold) >= recall:
            return option
    return options[-1]


def band_keys(signatures: np.ndarray, layout: BandLayout) -> np.ndarray:
    """``(n, bands)`` keys: a polynomial hash (mod 2^64) of each band's ``rows`` values.

    A key collision only adds a candidate, and every candidate is verified against the full
    signatures, so the hash needs to be fast, not cryptographic.
    """
    n = signatures.shape[0]
    out = np.empty((n, layout.bands), dtype=np.uint64)
    base = np.uint64(0x100000001B3)
    with np.errstate(over="ignore"):
        for band in range(layout.bands):
            key = np.full(n, np.uint64(0xCBF29CE484222325), dtype=np.uint64)
            for j in range(layout.rows):
                column = signatures[:, band * layout.rows + j].astype(np.uint64)
                key = (key ^ column) * base
            out[:, band] = key
    return out


def jaccard_estimate(a: np.ndarray, b: np.ndarray) -> float:
    """Share of equal signature positions: the MinHash estimate of Jaccard similarity."""
    return float(np.mean(a == b))


def exact_jaccard(x: set[int], y: set[int]) -> float:
    return len(x & y) / len(x | y) if x or y else 1.0


def shingle_sets(texts: Sequence[str], kind: str, size: int) -> list[np.ndarray]:
    """Each text's shingle hashes, sorted and unique (``uint64``): the sets exact Jaccard is taken
    over (027 FR-027.15; Lee et al., arXiv 2107.06499, p.4; Broder's resemblance)."""
    return [np.unique(shingles(t, kind, size)) for t in texts]


def exact(a: np.ndarray, b: np.ndarray) -> float:
    """``|a & b| / |a | b|`` of two sorted unique shingle arrays; 1.0 when both are empty."""
    if a.size == 0 and b.size == 0:
        return 1.0
    shared = int(np.intersect1d(a, b, assume_unique=True).size)
    return shared / (a.size + b.size - shared)


def confirm_pairs(
    sets: Sequence[np.ndarray], candidates: Iterable[tuple[int, int]], threshold: float
) -> dict[tuple[int, int], float]:
    """The candidates whose EXACT Jaccard is at or above ``threshold``, with that value. A MinHash
    estimate only proposes a pair; this decides it (027 FR-027.15)."""
    out: dict[tuple[int, int], float] = {}
    for i, j in candidates:
        value = exact(sets[i], sets[j])
        if value >= threshold:
            out[(i, j)] = value
    return out


def recall_at_threshold(layout: BandLayout, threshold: float) -> float:
    """The chance that a pair exactly AT ``threshold`` becomes a candidate under ``layout``; with
    exact confirmation, also the chance it is reported (027 FR-027.16)."""
    return candidate_chance(layout, threshold)


def recall_note(recall: float, threshold: float) -> str:
    """The sentence every leakage and dedup 1.1.0 result carries beside ``recall_at_threshold``."""
    return (
        f"Pairs at exactly {threshold:.2f} are found with chance {recall:.2f}; no pair below "
        f"{threshold:.2f} is counted (each candidate is confirmed by its exact Jaccard)."
    )


def _buckets(keys: np.ndarray) -> Iterable[np.ndarray]:
    """Every band bucket of two or more rows, as the sorted row indices of its WHOLE membership."""
    for band in range(keys.shape[1]):
        column = keys[:, band]
        order = np.argsort(column, kind="stable")
        sorted_keys = column[order]
        starts = np.flatnonzero(np.r_[True, sorted_keys[1:] != sorted_keys[:-1]])
        ends = np.r_[starts[1:], len(order)]
        for s, e in zip(starts, ends, strict=True):
            if e - s >= 2:
                yield np.sort(order[s:e])


def best_exact(
    sigs: np.ndarray, sets: Sequence[np.ndarray], layout: BandLayout, *, max_comparisons: int
) -> np.ndarray:
    """Each row's highest exact Jaccard with any row it shares a band with under ``layout`` (0.0
    when none): dedup 1.1.0's preview statistic, on the run's own layout (027 N03)."""
    best = np.zeros(sigs.shape[0])
    seen: set[tuple[int, int]] = set()
    compared = 0
    for members in _buckets(band_keys(sigs, layout)):
        rows = members.tolist()
        for x in range(len(rows)):
            for y in range(x + 1, len(rows)):
                pair = (rows[x], rows[y])
                if pair in seen:
                    continue
                seen.add(pair)
                compared += 1
                _check_cap(compared, max_comparisons, len(rows))
                value = exact(sets[pair[0]], sets[pair[1]])
                best[pair[0]] = max(best[pair[0]], value)
                best[pair[1]] = max(best[pair[1]], value)
    return best


class TooManyComparisons(ValueError):
    """More exact comparisons than the caller allows; the caller refuses with its own code
    (``leakage_too_many_candidates``). Raised here, not as a refusal: this module does no I/O and
    imports no service."""

    def __init__(self, bucket: int, limit: int) -> None:
        super().__init__(f"more than {limit} comparisons (a bucket of {bucket})")
        self.bucket = bucket
        self.limit = limit


def _check_cap(compared: int, limit: int, bucket: int) -> None:
    if compared > limit:
        raise TooManyComparisons(bucket, limit)


#: Dedup 1.1.0 compares a row with at most this many representatives per band bucket, the most
#: recently kept ones (review 027 F3). A templated corpus puts every row in one bucket of every
#: band; unbounded, each row was compared with every earlier representative (quadratic: 20,000
#: such rows took minutes). The recall cost: a near duplicate whose only matching representative
#: is more than this many representatives back in EVERY band bucket they share is kept.
REPRESENTATIVES_PER_BUCKET = 32
#: Dedup 1.1.0's ``recall_note`` ends with this (round 2, F-B): ``recall_at_threshold`` is the banding
#: figure; the bound above lowers it on dense templated data (measured ~86% against ~98% on 3,000
#: rows of a two-slot template).
BOUND_RECALL_NOTE = (
    f"Each row is compared with at most {REPRESENTATIVES_PER_BUCKET} earlier kept rows per band "
    "bucket, so on dense templated data (many rows sharing most of their text) fewer near "
    "duplicates are found than this figure says."
)


def representative_groups(
    sigs: np.ndarray,
    sets: Sequence[np.ndarray],
    layout: BandLayout,
    threshold: float,
    *,
    max_comparisons: int,
    splits: Sequence[object] | None = None,
    per_bucket: int = REPRESENTATIVES_PER_BUCKET,
) -> tuple[dict[int, int], dict[tuple[int, int], float]]:
    """Dedup 1.1.0's grouping (027 FR-027.18; FTID 7). Rows are taken in index (key) order; row
    ``i``'s candidates are the EARLIER representatives sharing any band with it (whole buckets, never
    :func:`candidate_pairs`' star, T4), at most ``per_bucket`` of the most recent per bucket
    (:data:`REPRESENTATIVES_PER_BUCKET`, F3), in index order. The first whose exact Jaccard with
    ``i`` is at or above ``threshold`` is ``i``'s representative; with none, ``i`` is a
    representative.

    With ``splits``, candidates of ``i``'s own split are tried first (review 027 F4): a match there
    is ``i``'s representative and ``i`` is dropped. Only with none is the first match in another
    split returned (to be reported, never dropped), and ``i`` then also becomes a representative
    of its own split. Returns ``(i -> representative, (representative, i) -> exact)``: no recorded
    value is below the threshold (N04), because no row is ever linked through a third."""
    n = sigs.shape[0]
    keys = band_keys(sigs, layout)
    buckets: list[dict[int, deque[int]]] = [{} for _ in range(layout.bands)]
    rep_of: dict[int, int] = {}
    values: dict[tuple[int, int], float] = {}
    compared = 0
    for i in range(n):
        row_keys = [int(k) for k in keys[i]]
        candidates: set[int] = set()
        for band, key in enumerate(row_keys):
            candidates.update(buckets[band].get(key, ()))
        ordered = sorted(candidates)
        if splits is not None:
            ordered.sort(key=lambda r: splits[r] != splits[i])  # stable: own split first
        is_rep = True
        for r in ordered:
            compared += 1
            _check_cap(compared, max_comparisons, len(candidates))
            value = exact(sets[r], sets[i])
            if value >= threshold:
                rep_of[i] = r
                values[(r, i)] = value
                is_rep = splits is not None and splits[r] != splits[i]
                break
        if is_rep:
            for band, key in enumerate(row_keys):
                bucket = buckets[band].get(key)
                if bucket is None:
                    bucket = buckets[band][key] = deque(maxlen=per_bucket)
                bucket.append(i)
    return rep_of, values


def candidate_pairs(keys: np.ndarray) -> set[tuple[int, int]]:
    """Pairs sharing at least one band. Each bucket links its members to its first member (a star),
    so a large bucket costs ``len(bucket)`` comparisons, never its square."""
    pairs: set[tuple[int, int]] = set()
    for band in range(keys.shape[1]):
        column = keys[:, band]
        order = np.argsort(column, kind="stable")
        sorted_keys = column[order]
        starts = np.flatnonzero(np.r_[True, sorted_keys[1:] != sorted_keys[:-1]])
        ends = np.r_[starts[1:], len(order)]
        for s, e in zip(starts, ends, strict=True):
            if e - s < 2:
                continue
            members = np.sort(order[s:e])
            first = int(members[0])
            for other in members[1:]:
                pairs.add((first, int(other)))
    return pairs


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, x: int, y: int) -> None:
        rx, ry = self.find(x), self.find(y)
        if rx != ry:
            self.parent[max(rx, ry)] = min(rx, ry)


def near_duplicate_groups(
    signatures: np.ndarray, layout: BandLayout, threshold: float
) -> tuple[dict[int, list[int]], dict[tuple[int, int], float]]:
    """Groups (root -> members, ascending) of rows whose verified estimate is >= threshold."""
    verified: dict[tuple[int, int], float] = {}
    uf = UnionFind(signatures.shape[0])
    for i, j in sorted(candidate_pairs(band_keys(signatures, layout))):
        estimate = jaccard_estimate(signatures[i], signatures[j])
        if estimate >= threshold:
            verified[(i, j)] = estimate
            uf.union(i, j)
    groups: dict[int, list[int]] = {}
    for i in sorted({x for pair in verified for x in pair}):
        groups.setdefault(uf.find(i), []).append(i)
    return groups, verified


def signatures_for(
    texts: Sequence[str], *, kind: str, size: int, count: int, seed: int
) -> np.ndarray:
    a, b = permutations(count, seed)
    out = np.empty((len(texts), count), dtype=np.uint32)
    for i, text in enumerate(texts):
        out[i] = signature(shingles(text, kind, size), a, b)
    return out
