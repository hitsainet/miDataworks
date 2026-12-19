"""Benchmark contamination: the catalogue, the overlap report, and pinned benchmark items
(FR-004.17–004.19; T-14; FTID 004 §7.8).

A benchmark is a feature 001 source at a pinned revision. It is never read at any other revision: a
source that is not ``ready`` or whose resolved commit differs from the pin refuses with
``benchmark_revision_unavailable``, naming both. Items are the source's text columns (001's
detection), one item per row.

Statistic: the share of a row's word n-grams (default n = 13) that occur in the benchmark, hashed
into a sorted ``uint64`` array and probed by binary search (``in_sorted``). For rows with any
overlap the best-matching item is recovered by a second, small lookup over the items sharing an
n-gram.

A row with fewer than n words has no n-gram, so it cannot be measured: it is counted in
``rows_unmeasured`` and never read as clean (026 FR-026.1, BR-022; before 026 it read ``0.0``, a
fail-open). A benchmark item shorter than n can never be matched; it is counted in
``items_unmeasured``. Every builder of contamination parameters adds ``short_rows: SHORT_ROWS``, so
a report computed before the fix is never taken as current (FR-026.2).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.storage import resolve_under_data_dir
from ...models.enums import ColumnRole
from ...models.source import Source, SourceFile
from ..duck import holds_text
from .audit_service import excerpt
from .codes import ReportInput, files_for, load_table, schema_names
from .errors import CurationError
from .text_stats import as_text, word_ngram_hashes, words

DEFAULT_N = 13
ROW_SAMPLE = 100
#: How a report reads a row shorter than n (FR-026.2): the parameter every builder adds, and the
#: mark a reader requires before it treats a stored report as current.
SHORT_ROWS = "unmeasured/v1"


def reads_short_rows(params: dict[str, Any] | None) -> bool:
    """Whether a stored report counted its short rows (computed with ``short_rows``), so a reader
    may serve it; a pre-026 report may have read short rows as clean (FR-026.3)."""
    return (params or {}).get("short_rows") == SHORT_ROWS


#: 027 FR-027.20 (Brown et al. arXiv 2005.14165, App. C): an n-gram found in more than
#: ``BOILERPLATE_MIN_ROWS`` rows of the checked version is boilerplate (a shared footer, a licence
#: line) and is ignored when matching. Every builder of contamination parameters adds
#: ``boilerplate: BOILERPLATE``, so a report computed before the rule is never taken as current.
BOILERPLATE = "doc_freq_gt10/v1"
BOILERPLATE_MIN_ROWS = 10


def reads_boilerplate(params: dict[str, Any] | None) -> bool:
    """Whether a stored report ignored boilerplate n-grams (computed with ``boilerplate``), so a
    reader may serve it; a pre-027 report counted a shared footer as overlap (FR-027.20)."""
    return (params or {}).get("boilerplate") == BOILERPLATE


def reads_current(params: dict[str, Any] | None) -> bool:
    """A stored contamination report a reader may serve as current: it counted its short rows
    (026) and ignored boilerplate (027)."""
    return reads_short_rows(params) and reads_boilerplate(params)


def in_sorted(values: np.ndarray, index: np.ndarray) -> np.ndarray:
    """``np.isin(values, index)`` for an ``index`` already sorted and unique (every benchmark index
    and boilerplate array is built by ``np.unique`` or ``sorted``), by binary search. ``np.isin``
    re-sorts and re-uniques the index on every call, which was most of the per-row cost of the
    overlap check (026 DEBT-026-OVL-PERF): the answer is identical."""
    if index.size == 0:
        return np.zeros(values.shape, dtype=bool)
    pos = np.searchsorted(index, values)
    pos[pos == index.size] = index.size - 1
    found: np.ndarray = index[pos] == values
    return found


def boilerplate_hashes(texts: list[str], index: np.ndarray, n: int) -> np.ndarray:
    """The benchmark n-grams (``index``) found in more than ``BOILERPLATE_MIN_ROWS`` of ``texts``
    (the checked version's rows), as a sorted array. Document frequency counts a row once."""
    counts: dict[int, int] = {}
    for text in texts:
        hashes = np.unique(np.array(word_ngram_hashes(text, n), dtype=np.int64))
        for h in hashes[in_sorted(hashes, index)].tolist():
            counts[h] = counts.get(h, 0) + 1
    return np.array(
        sorted(h for h, c in counts.items() if c > BOILERPLATE_MIN_ROWS), dtype=np.int64
    )


def catalogue(session: Session) -> list[dict[str, Any]]:
    """017 TD-017.30 (contamination as data): the benchmarks the operator named on detector sets
    (``benchmark_source_ids``), one entry per source with the sets naming it. Nothing is named in
    code: the hard-coded T-14 list (one behaviour's evaluation set) is gone, so a deployment with
    no set naming a benchmark has an empty catalogue."""
    from ...models.detector_set import DetectorSet

    named: dict[str, list[str]] = {}
    for _set_id, name, ids in session.execute(
        select(DetectorSet.id, DetectorSet.name, DetectorSet.benchmark_source_ids)
        .where(DetectorSet.archived.is_(False))
        .order_by(DetectorSet.name)
    ):
        for source_id in ids or []:
            named.setdefault(str(source_id), []).append(str(name))
    out = []
    for source_id in sorted(named):
        source = session.get(Source, source_id)
        revision = (source.resolved_commit or source.content_hash) if source else None
        out.append(
            {
                "source_id": source_id,
                "repo_id": source.repo_id if source else None,
                "config": source.config if source else None,
                "display_name": source.display_name if source else None,
                "revision": revision,
                "imported": source is not None and source.state == "ready",
                "imported_source_id": source_id if source is not None else None,
                "named_by_sets": named[source_id],
            }
        )
    return out


@dataclass
class Benchmark:
    source_id: str
    name: str
    revision: str
    items: list[str]
    #: Sorted unique n-gram hashes, and for each item its hash set.
    index: np.ndarray
    item_hashes: list[set[int]]
    #: 026 FTID I10: the index and item hash sets for other N, built lazily by :meth:`at`
    #: (``overlaps_adaptive`` measures a short row at its own length).
    indexes: dict[int, tuple[np.ndarray, list[set[int]]]] = field(default_factory=dict)
    #: 026 FR-026.17: a version used as the benchmark names its row keys, so a hit names the
    #: containing row (``None`` for a source benchmark, which names the item index).
    item_keys: list[str] | None = None

    def label(self, item: int) -> str:
        if self.item_keys is not None:
            return f"{self.name}@{self.revision}:{self.item_keys[item]}"
        return f"{self.name}@{self.revision}:{item}"

    def at(self, n: int) -> tuple[np.ndarray, list[set[int]]]:
        """The (index, item hash sets) at word N-gram length ``n``, built once per N."""
        if n not in self.indexes:
            hashes = [set(word_ngram_hashes(text, n)) for text in self.items]
            index = np.unique(np.fromiter((h for s in hashes for h in s), dtype=np.int64))
            self.indexes[n] = (index, hashes)
        return self.indexes[n]


def load_benchmark(
    session: Session, source_id: str, n: int, revision: str | None = None
) -> Benchmark:
    try:
        uuid.UUID(source_id)
    except ValueError:  # W3-c, latent: a non-UUID id failed the step with a database error
        raise CurationError("benchmark_not_found", f"No benchmark source {source_id}.") from None
    source = session.get(Source, source_id)
    if source is None:
        raise CurationError("benchmark_not_found", f"No benchmark source {source_id}.")
    pinned = source.resolved_commit or source.content_hash
    if source.state != "ready" or pinned is None or (revision is not None and pinned != revision):
        raise CurationError(
            "benchmark_revision_unavailable",
            f"Benchmark {source.display_name} is not available at "
            f"{revision or 'its pinned revision'} (state {source.state}, "
            f"revision {pinned or 'none'}). Import it at the pinned revision; contamination is "
            "never checked against another revision.",
            {"source_id": source_id, "wanted": revision, "found": pinned},
        )
    text_columns = list((source.detection or {}).get("text_columns") or ["text"])
    files = session.execute(select(SourceFile).where(SourceFile.source_id == source_id)).scalars()
    items: list[str] = []
    for f in files:
        table = pq.read_table(resolve_under_data_dir(f.path))
        columns = [table.column(c).to_pylist() for c in text_columns if c in table.schema.names]
        items.extend("\n".join(as_text(v) for v in vals) for vals in zip(*columns, strict=True))
    item_hashes = [set(word_ngram_hashes(text, n)) for text in items]
    index = np.unique(np.fromiter((h for s in item_hashes for h in s), dtype=np.int64))
    bench = Benchmark(
        source_id, source.repo_id or source.display_name, pinned, items, index, item_hashes
    )
    bench.indexes[n] = (index, item_hashes)
    return bench


def version_logical_digest(version: Any) -> str:
    """One digest for the rows a version's files hold NOW (026 FR-026.19): SHA-256 over
    ``"<split>:<logical digest of its file>"`` lines in split order. Read from the files, not the
    stored row (an immutable record of the first build): a rebuild that rewrote a split's file
    with other rows changes it."""
    from ..identity import logical_digest, split_digests_digest

    return split_digests_digest(
        [
            (str(split["name"]), logical_digest(resolve_under_data_dir(split["path"])))
            for split in version.splits or []
        ]
    )


def version_texts(session: Session, version: Any) -> tuple[list[str], list[str]]:
    """The content text of every row of a version (its text-holding content columns, joined as
    ``compute_contamination`` joins them) and the row keys, in row-key order."""
    content = sorted(c for c, r in version.column_roles.items() if r == ColumnRole.CONTENT)
    source = files_for(version, ReportInput(str(version.id)))
    names = schema_names([source])
    content = [c for c in content if c in names and holds_text(names[c])]
    table = load_table([source], ["_dw_row_key", *content])
    columns = [table.column(c).to_pylist() for c in content]
    texts = (
        ["\n".join(as_text(v) for v in vals) for vals in zip(*columns, strict=True)]
        if columns
        else []
    )
    return texts, [str(k) for k in table.column("_dw_row_key").to_pylist()]


def load_benchmark_version(
    session: Session, version_id: str, logical_digest: str, n: int
) -> Benchmark:
    """A VERSION as the benchmark (026 FR-026.19; FTID I10), pinned by its logical digest: a
    version rebuilt with other rows refuses ``benchmark_digest_changed`` naming both digests, so a
    stale pin is never read as current. Items are its rows' content text."""
    from .api import require_version

    version = require_version(session, version_id)
    found = version_logical_digest(version)
    if found != logical_digest:
        raise CurationError(
            "benchmark_digest_changed",
            f"Version {version.number} no longer has the rows it was pinned at (pinned "
            f"{logical_digest[:12]}, now {found[:12]}). Pin its current digest and run again.",
            {"version_id": str(version_id), "pinned": logical_digest, "found": found},
        )
    items, keys = version_texts(session, version)
    bench = Benchmark(
        str(version_id),
        f"version:{version_id}",
        found,
        items,
        np.empty(0, dtype=np.int64),
        [],
        item_keys=keys,
    )
    bench.index, bench.item_hashes = bench.at(n)
    return bench


def items_unmeasured(bench: Benchmark) -> int:
    """Benchmark items shorter than n: never matchable, so counted rather than hidden."""
    return sum(1 for hashes in bench.item_hashes if not hashes)


def overlaps(
    texts: list[str], bench: Benchmark, n: int, ignored: np.ndarray | None = None
) -> list[tuple[float | None, int | None]]:
    """Per row: share of its n-grams found in the benchmark, and the best item (or None). A row
    with no n-gram (fewer than n words) is unmeasured: ``(None, None)``, never ``0.0``. An n-gram
    in ``ignored`` (boilerplate, FR-027.20) is not a match; the denominator stays every n-gram."""
    out: list[tuple[float | None, int | None]] = []
    for text in texts:
        hashes = np.array(word_ngram_hashes(text, n), dtype=np.int64)
        if hashes.size == 0:
            out.append((None, None))
            continue
        out.append(_share(hashes, bench.index, bench.item_hashes, ignored))
    return out


def _share(
    hashes: np.ndarray,
    index: np.ndarray,
    item_hashes: list[set[int]],
    ignored: np.ndarray | None = None,
) -> tuple[float, int | None]:
    found = in_sorted(hashes, index)
    if ignored is not None and ignored.size:
        found &= ~in_sorted(hashes, ignored)
    share = float(found.mean())
    best = None
    if share > 0:
        mine = set(hashes[found].tolist())
        scores = [(len(mine & item), i) for i, item in enumerate(item_hashes) if mine & item]
        best = max(scores)[1] if scores else None
    return share, best


def overlaps_adaptive(
    texts: list[str],
    bench: Benchmark,
    n: int,
    n_min: int,
    ignored: dict[int, np.ndarray] | None = None,
) -> list[tuple[float | None, int | None]]:
    """026 FTID I10: like :func:`overlaps`, but a row shorter than ``n`` words is measured at its
    own length, ``N_row = max(n_min, min(n, words))`` (a 10-word prompt at N = 10), so a short
    evaluation prompt contained in a fitting row is caught. A row under ``n_min`` words is
    unmeasured: ``(None, None)``. Words are counted with the split ``word_ngram_hashes`` uses."""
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
                ignored[n_row] = boilerplate_hashes(texts, index, n_row)
            skip = ignored[n_row]
        out.append(_share(hashes, index, item_hashes, skip))
    return out


def compute_contamination(
    session: Session, inputs: list[ReportInput], params: dict[str, Any], seed: int
) -> Any:
    from .api import require_version
    from .report_service import Computed

    n = int(params.get("n") or DEFAULT_N)
    version = require_version(session, inputs[0].version_id)
    content = sorted(c for c, r in version.column_roles.items() if r == ColumnRole.CONTENT)
    source = files_for(version, inputs[0])
    names = schema_names([source])
    # A number is not text: idx read as a word would make every row look unlike every benchmark.
    content = [c for c in content if c in names and holds_text(names[c])]
    table = load_table([source], ["_dw_row_key", *content])
    columns = [table.column(c).to_pylist() for c in content]
    texts = (
        ["\n".join(as_text(v) for v in vals) for vals in zip(*columns, strict=True)]
        if columns
        else []
    )
    keys = table.column("_dw_row_key").to_pylist()
    benchmarks = []
    unmeasured = 0
    # 026 FR-026.19: a version may be the benchmark, pinned by its logical digest; ``n_min``
    # (given only by the J-Lens overlap check) measures a short row at its own length (FTID I10).
    loaded = [load_benchmark(session, sid, n) for sid in params.get("benchmark_source_ids", [])]
    loaded += [
        load_benchmark_version(session, vid, digest, n)
        for vid, digest in zip(
            params.get("benchmark_version_ids", []),
            params.get("benchmark_logical_digests", []),
            strict=True,
        )
    ]
    n_min = params.get("n_min")
    # 027 FR-027.20: the rule follows the report's params, so a report's identity says how it read
    boiler = reads_boilerplate(params)
    for bench in loaded:
        ignored_count = 0
        if n_min is not None:
            per_n: dict[int, np.ndarray] | None = {} if boiler else None
            res = overlaps_adaptive(texts, bench, n, int(n_min), per_n)
            ignored_count = sum(int(a.size) for a in (per_n or {}).values())
        else:
            ignored = boilerplate_hashes(texts, bench.index, n) if boiler else None
            res = overlaps(texts, bench, n, ignored)
            ignored_count = int(ignored.size) if ignored is not None else 0
        measured = [s for s, _ in res if s is not None]
        unmeasured = len(res) - len(measured)
        rows = []
        hit = 0
        for key, text, (share, item) in zip(keys, texts, res, strict=True):
            if share is not None and share > 0:
                hit += 1
                rows.append(
                    {
                        "row_key": key,
                        "overlap": share,
                        "item": bench.label(item) if item is not None else None,
                        "excerpt": excerpt(text),
                    }
                )
        rows.sort(key=lambda r: -r["overlap"])
        benchmarks.append(
            {
                "source_id": bench.source_id,
                "benchmark": bench.name,
                "revision": bench.revision,
                "items": len(bench.items),
                "items_unmeasured": items_unmeasured(bench),
                "rows_overlapping": hit,
                "rows_unmeasured": unmeasured,
                # 027 FR-027.20: benchmark n-grams ignored as boilerplate (0 without the rule)
                "ignored_ngrams": ignored_count,
                # over measured rows only; 0.0 when none was measured (``rows_unmeasured`` says
                # so): the answer keeps its type, revision 9 is additive (026 FTASKS 2.5)
                "max_overlap": max(measured, default=0.0),
                "rows": rows[:ROW_SAMPLE],
            }
        )
    if not benchmarks:  # the route requires one; keep the count honest without one
        unmeasured = sum(1 for t in texts if not word_ngram_hashes(t, n))
    result = {
        "n": n,
        "n_rows": table.num_rows,
        "rows_unmeasured": unmeasured,
        "benchmarks": benchmarks,
        "statistic": f"share of word {n}-grams found in the benchmark",
    }
    return Computed(result=result, artefacts=[], rows=table.num_rows)
