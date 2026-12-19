"""``contamination_check`` (report) and ``decontaminate`` (filter): benchmark overlap
(FR-004.17–004.19).

Both read the benchmark at its PINNED revision through ``contamination_service.load_benchmark``,
which refuses any other revision (``benchmark_revision_unavailable``). That read opens a short
read-only session for the benchmark's source row and files — the one place a 004 operator touches
the database, because a pinned benchmark is a reference the step cannot carry in its parameters
(recorded deviation from 003's "an operator never opens a session"). Each dropped row names the
benchmark, its revision, the item and the overlap statistic (``benchmark_overlap``).

``decontaminate@1.2.0`` (027 FR-027.20) also ignores boilerplate n-grams, those found in more
than ten of the input's rows.

A row shorter than n words is unmeasured (026 FR-026.1): both reports count it in
``rows_unmeasured`` and state ``short_rows``; ``decontaminate`` keeps it (it drops only on
evidence, PD-026-10) and its statistic is null, never ``0.0``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from ....core.database import sync_session_factory
from ....services.curation import contamination_service as cs
from ....services.curation.cluster_service import texts_of
from ....services.curation.errors import CurationError
from ...context import RunContext
from ...manifest import ThresholdSpec
from ...protocol import OperatorResult
from .common import manifest, param, read_all_or_empty, refuse

BENCH_PARAMS: dict[str, Any] = {
    "benchmark_source_id": {"type": "string", "minLength": 1, "title": "Benchmark source"},
    "benchmark_revision": {
        "type": "string",
        "minLength": 1,
        "title": "Pinned revision",
        "x-hint": "The benchmark is read at exactly this revision or the step fails.",
    },
    "n": {"type": "integer", "minimum": 3, "maximum": 50, "default": 13, "x-advanced": True},
}


#: 026 (FR-026.19, FTASKS 9.4): ``decontaminate@1.1.0`` may pin a VERSION as its benchmark, by
#: its logical digest (``contamination_service.version_logical_digest``), instead of a source.
VERSION_PIN_PARAMS: dict[str, Any] = {
    "benchmark_version_id": {"type": "string", "minLength": 1, "title": "Benchmark version"},
    "benchmark_logical_digest": {
        "type": "string",
        "pattern": "^[0-9a-f]{64}$",
        "title": "Pinned logical digest",
        "x-hint": "The version is read only while its files hold exactly these rows.",
    },
}


def _bench(params: Mapping[str, Any], n: int) -> cs.Benchmark:
    source = params.get("benchmark_source_id") is not None or params.get("benchmark_revision")
    version = params.get("benchmark_version_id") is not None or params.get(
        "benchmark_logical_digest"
    )
    if (
        bool(source) == bool(version)
        or (
            version
            and not (params.get("benchmark_version_id") and params.get("benchmark_logical_digest"))
        )
        or (source and not (params.get("benchmark_source_id") and params.get("benchmark_revision")))
    ):
        raise refuse(
            "benchmark_pin_invalid",
            "Pin exactly one benchmark: a source (benchmark_source_id and benchmark_revision) or "
            "a version (benchmark_version_id and benchmark_logical_digest).",
            {"given": sorted(k for k in params if k.startswith("benchmark_"))},
        )
    try:
        with sync_session_factory()() as session:
            if version:
                return cs.load_benchmark_version(
                    session,
                    str(params["benchmark_version_id"]),
                    str(params["benchmark_logical_digest"]),
                    n,
                )
            return cs.load_benchmark(
                session, str(params["benchmark_source_id"]), n, str(params["benchmark_revision"])
            )
    except CurationError as exc:
        raise refuse(exc.code, exc.message, exc.details) from None


class ContaminationCheck:
    manifest = manifest(
        "contamination_check",
        "report",
        "Measures each row's word n-gram overlap with a pinned benchmark.",
        scope="dataset",
        params=BENCH_PARAMS,
        required=("benchmark_source_id", "benchmark_revision"),
    )

    def run(self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext) -> OperatorResult:
        table = read_all_or_empty(ctx, batch)
        n = int(param(params, "n", cs.DEFAULT_N))
        bench = _bench(params, n)
        stats = cs.overlaps(texts_of(table, ctx.content_columns), bench, n)
        measured = [s for s, _ in stats if s is not None]
        hits = [s for s in measured if s > 0]
        report = {
            "benchmark": bench.name,
            "revision": bench.revision,
            "n": n,
            "short_rows": cs.SHORT_ROWS,
            "rows_overlapping": len(hits),
            "rows_unmeasured": len(stats) - len(measured),
            "items_unmeasured": cs.items_unmeasured(bench),
            "max_overlap": max(measured, default=0.0),
            "n_rows": table.num_rows,
            "sample": ctx.sample,
        }
        return OperatorResult(output=table, report=report)


class Decontaminate:
    manifest = manifest(
        "decontaminate",
        "filter",
        "Drops rows whose word n-grams overlap a pinned benchmark at or above a threshold, naming "
        "the benchmark, revision and item.",
        scope="dataset",
        params={
            **BENCH_PARAMS,
            "threshold": {
                "type": "number",
                "exclusiveMinimum": 0,
                "maximum": 1,
                "default": 0.5,
                "x-unit": "share of n-grams",
                "x-widget": "slider",
            },
        },
        required=("benchmark_source_id", "benchmark_revision"),
        thresholds=(
            ThresholdSpec(
                param="threshold",
                statistic="ngram_overlap",
                unit="share of n-grams",
                drop_when="above",
            ),
        ),
    )

    #: 027 FR-027.20: ``decontaminate@1.2.0`` ignores boilerplate n-grams; @1.0.0 and @1.1.0 keep
    #: their first reading (a pinned recipe rebuilds byte-identical).
    boilerplate = False

    def _stats(
        self, texts: list[str], bench: cs.Benchmark, n: int
    ) -> tuple[list[tuple[float | None, int | None]], int]:
        ignored = cs.boilerplate_hashes(texts, bench.index, n) if self.boilerplate else None
        return cs.overlaps(texts, bench, n, ignored), (
            int(ignored.size) if ignored is not None else 0
        )

    def compute_statistics(
        self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext
    ) -> dict[str, pa.Array]:
        table = batch if ctx.input_reader is None else read_all_or_empty(ctx, batch)
        n = int(param(params, "n", cs.DEFAULT_N))
        stats, _ = self._stats(texts_of(table, ctx.content_columns), _bench(params, n), n)
        return {"ngram_overlap": pa.array([s for s, _ in stats], pa.float64())}

    def run(self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext) -> OperatorResult:
        table = read_all_or_empty(ctx, batch)
        if table.num_rows == 0:
            return OperatorResult(output=table)
        n = int(param(params, "n", cs.DEFAULT_N))
        threshold = float(param(params, "threshold", 0.5))
        bench = _bench(params, n)
        stats, ignored = self._stats(texts_of(table, ctx.content_columns), bench, n)
        keys = table.column("_dw_row_key").to_pylist()
        occ = table.column("_dw_occurrence").to_pylist()
        keep, events = [], []
        unmeasured = 0
        for i, (share, item) in enumerate(stats):
            if share is None:  # shorter than n: no evidence, so kept and counted (PD-026-10)
                unmeasured += 1
                keep.append(i)
            elif share >= threshold:
                label = bench.label(item) if item is not None else f"{bench.name}@{bench.revision}"
                events.append(
                    ctx.drop(
                        (keys[i], occ[i]),
                        "benchmark_overlap",
                        f"{share:.0%} of its {n}-grams appear in {label}",
                        "ngram_overlap",
                        share,
                        threshold,
                        ">=",
                        text=label,
                    )
                )
            else:
                keep.append(i)
        report: dict[str, Any] = {
            "benchmark": bench.name,
            "revision": bench.revision,
            "short_rows": cs.SHORT_ROWS,
            "rows_unmeasured": unmeasured,
        }
        if self.boilerplate:
            report["boilerplate"] = cs.BOILERPLATE
            report["ignored_ngrams"] = ignored
        return OperatorResult(
            output=table.take(pa.array(keep, pa.int64())), events=events, report=report
        )


class DecontaminateV11(Decontaminate):
    """``decontaminate@1.1.0`` (026 FR-026.19): the benchmark is a pinned source (as @1.0.0) or a
    pinned version (``benchmark_version_id`` and its ``benchmark_logical_digest``); exactly one,
    checked when the step runs (``benchmark_pin_invalid``). A rebuilt version refuses
    ``benchmark_digest_changed``. @1.0.0 keeps its manifest (``expected.json`` pins its hash)."""

    manifest = manifest(
        "decontaminate",
        "filter",
        "Drops rows whose word n-grams overlap a pinned benchmark (a source at a revision, or a "
        "version at a logical digest) at or above a threshold, naming the benchmark and item.",
        scope="dataset",
        params={
            **BENCH_PARAMS,
            **VERSION_PIN_PARAMS,
            "threshold": Decontaminate.manifest.params_schema["properties"]["threshold"],
        },
        required=(),
        thresholds=Decontaminate.manifest.thresholds,
        version="1.1.0",
    )


class DecontaminateV12(DecontaminateV11):
    """``decontaminate@1.2.0`` (027 FR-027.20): as @1.1.0, but an n-gram found in more than
    ``BOILERPLATE_MIN_ROWS`` rows of the step's input is boilerplate and never a match (Brown et
    al. arXiv 2005.14165, App. C). Its report states ``boilerplate`` and ``ignored_ngrams``."""

    manifest = manifest(
        "decontaminate",
        "filter",
        "Drops rows whose word n-grams overlap a pinned benchmark (a source at a revision, or a "
        "version at a logical digest) at or above a threshold, naming the benchmark and item. An "
        "n-gram found in more than 10 of the input's rows is boilerplate and is ignored.",
        scope="dataset",
        params=DecontaminateV11.manifest.params_schema["properties"],
        required=(),
        thresholds=Decontaminate.manifest.thresholds,
        version="1.2.0",
    )
    boilerplate = True
