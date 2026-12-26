"""Benchmark the paths feature 026 changed (FTASKS 20.1). No CI threshold; figures go to the review record.

1. Finalize: ``jlens.finalize.check`` on one written ``fit`` split of N rows, with a fit-corpus
   declaration and with none (the path every non-J-Lens build takes, which must add nothing).
2. Contamination: today's single-N ``overlaps`` against one benchmark, beside 026's
   ``overlaps_adaptive`` (``n_min``) against 15 evaluation versions (the overlap cap), on the same
   fitting rows. Benchmarks are built in memory exactly as ``load_benchmark_version`` builds them,
   so the database read is left out (it is one Parquet read per version).

Usage: ``cd backend && python -m scripts.bench_026_jlens [rows ...]`` (default 1000 10000 100000).
"""

from __future__ import annotations

import random
import resource
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

WORDS = [f"w{i}" for i in range(5000)]


def _text(rng: random.Random, lo: int, hi: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(lo, hi)))


def _decl_body(n: int) -> dict:
    return {
        "jlens": {
            "set_kind": "fit_corpus",
            "model_id": "meta-llama/Llama-3.1-8B",
            "params": {
                "n": n,
                "min_chars": 1,
                "max_chars": 100000,
                "seed": 3,
                "band_basis": {
                    "source": "operator_entered",
                    "reason": "benchmark",
                    "reference": "bench_026_jlens",
                    "tokenizer_revision": None,
                    "upstream_max_chars": None,
                },
            },
        }
    }


def bench_finalize(rows: int) -> dict[str, float]:
    from src.services.jlens import finalize

    rng = random.Random(7)  # noqa: S311 (benchmark data, not secrets)
    path = Path(tempfile.mkdtemp(prefix="bench-026-")) / "fit.parquet"
    texts = [_text(rng, 60, 90) for _ in range(rows)]
    pq.write_table(pa.table({"text": texts, "_dw_row_key": [f"k{i}" for i in range(rows)]}), path)
    args = ([("fit", path)], {"fit": {"held_out": False}}, {"text": "content"}, [])
    t = time.perf_counter()
    assert finalize.check(None, {}, *args) == {}  # type: ignore[arg-type]
    plain = time.perf_counter() - t
    t = time.perf_counter()
    marks = finalize.check(None, _decl_body(rows), *args)  # type: ignore[arg-type]
    declared = time.perf_counter() - t
    assert set(marks) == {"fit"}
    return {"finalize_plain_s": plain, "finalize_fit_corpus_s": declared}


def bench_contamination(rows: int, versions: int = 15, items: int = 200) -> dict[str, float]:
    from src.services.curation.contamination_service import (
        DEFAULT_N,
        Benchmark,
        overlaps,
        overlaps_adaptive,
    )

    rng = random.Random(11)  # noqa: S311 (benchmark data, not secrets)
    texts = [_text(rng, 60, 90) for _ in range(rows)]

    def bench(i: int) -> Benchmark:
        b = Benchmark(
            f"v{i}",
            f"version:v{i}",
            "d",
            [_text(rng, 8, 40) for _ in range(items)],
            np.empty(0, dtype=np.int64),
            [],
        )
        b.index, b.item_hashes = b.at(DEFAULT_N)
        return b

    one = bench(0)
    t = time.perf_counter()
    overlaps(texts, one, DEFAULT_N)
    single = time.perf_counter() - t
    many = [bench(i) for i in range(versions)]
    t = time.perf_counter()
    for b in many:
        overlaps_adaptive(texts, b, DEFAULT_N, 8)
    adaptive = time.perf_counter() - t
    return {"contamination_single_n_1_s": single, f"overlap_adaptive_{versions}_s": adaptive}


def main(argv: list[str]) -> None:
    sizes = [int(a) for a in argv] or [1000, 10000, 100000]
    for rows in sizes:
        out = {"rows": rows, **bench_finalize(rows), **bench_contamination(rows)}
        out["maxrss_mib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        print(
            " ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in out.items())
        )


if __name__ == "__main__":
    main(sys.argv[1:])
