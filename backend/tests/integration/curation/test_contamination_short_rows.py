"""Phase 0 of 026: a row shorter than N words is UNMEASURED, never clean (FR-026.1 – .3; BR-022;
FTASKS 2.1 – 2.4; controls M-01, M-02).

Before 026, ``overlaps`` returned ``(0.0, None)`` for a row with no word N-gram, so a version of
ten-word rows copied verbatim from a benchmark read ``rows_overlapping: 0``: a fail-open. The
fixture here is exactly that case. Each short row must be counted in ``rows_unmeasured``, be absent
from ``rows``, and leave ``max_overlap`` alone; a benchmark item shorter than N is counted in
``items_unmeasured``; ``decontaminate`` keeps a short row (it drops only on evidence) and counts it;
its statistic is null, never ``0.0``.

The fix changes how a report reads its rows, so it changes the report's identity (memory
``report-identity-follows-how-it-reads``): every builder adds ``short_rows: "unmeasured/v1"``, a
stored pre-fix report is not returned as current, and the read route does not serve one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa

from src.core.database import sync_session_factory
from src.models import VersionReport
from src.services.curation import contamination_service as cs
from src.services.curation import report_service
from src.services.curation.codes import ReportInput
from src.services.curation.kinds import compute_for
from src.services.curation.text_stats import word_ngram_hashes
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version, run_operator
from tests.support.version_fixtures import make_source

ROLES = {"text": "content", "topic": "metadata"}
N = 13
#: thirty distinct words; every ten-word row below is a verbatim slice of it
WORDS = (
    "amber birch cobalt dune ember fjord glacier harbor iris juniper kelp lagoon meadow nectar "
    "orchid pebble quartz reef saffron tundra umber valley willow xenon yarrow zephyr alder "
    "basalt cedar delta"
).split()
BENCH_LONG = " ".join(WORDS)
#: benchmark items shorter than N words: they can never be matched, so they are counted, not hidden.
#: Two short items against one long one (026 review F-2): with one of each, a count of the long items
#: and a count of the short ones agree, so an inverted ``items_unmeasured`` read the same.
BENCH_SHORT = "short benchmark item"
BENCH_SHORT_2 = "another short item of seven words here"
#: one measured row that overlaps (a 20-word slice), and one measured row that does not
LONG_HIT = " ".join(WORDS[5:25])
LONG_MISS = " ".join(f"other{i}" for i in range(20))
PRE_FIX_PARAMS_KEYS = {"benchmark_source_ids", "n", "content_read"}


def short_rows() -> list[dict[str, Any]]:
    """Ten rows of ten words each, every one contained verbatim in the benchmark."""
    return [{"text": " ".join(WORDS[i : i + 10]), "topic": "x"} for i in range(10)]


def bench(data_dir: Path) -> str:
    return make_source(
        data_dir,
        {"test": [{"text": BENCH_LONG}, {"text": BENCH_SHORT}, {"text": BENCH_SHORT_2}]},
        repo_id="org/short-rows-bench",
        commit="c" * 40,
    )


def report(version_id: str, params: dict[str, Any]) -> VersionReport:
    _, out = report_service.find_or_run_inline(
        "contamination",
        [ReportInput(version_id)],
        params,
        7,
        compute_for("contamination"),
        started_by="t",
        origin="operator",
    )
    return out


def test_the_fixture_rows_are_shorter_than_n_and_contained_in_the_benchmark() -> None:
    """The fixture does what it says, so the tests below cannot pass by construction."""
    for row in short_rows():
        assert len(row["text"].split()) == 10 < N
        assert row["text"] in BENCH_LONG
        assert word_ngram_hashes(row["text"], N) == []
    assert len(word_ngram_hashes(LONG_HIT, N)) > 0 and LONG_HIT in BENCH_LONG
    assert len(BENCH_SHORT.split()) < N and len(BENCH_SHORT_2.split()) < N


def test_overlaps_says_unmeasured_not_zero(data_dir: Path, clean_db: None) -> None:
    """M-01: restoring ``(0.0, None)`` turns this red."""
    source = bench(data_dir)
    with sync_session_factory()() as db:
        b = cs.load_benchmark(db, source, N)
    out = cs.overlaps([r["text"] for r in short_rows()] + [LONG_HIT, LONG_MISS], b, N)
    assert out[:10] == [(None, None)] * 10
    share, item = out[10]
    assert share == 1.0 and item == 0
    assert out[11] == (0.0, None)


def test_short_rows_are_counted_unmeasured_never_clean(data_dir: Path, clean_db: None) -> None:
    """FR-026.1: ten verbatim ten-word rows read ``rows_unmeasured: 10`` (they read
    ``rows_overlapping: 0`` before the fix); no unmeasured row is in ``rows``; ``max_overlap`` is
    taken over measured rows only; the short benchmark item is counted."""
    source = bench(data_dir)
    rows = short_rows() + [{"text": LONG_HIT, "topic": "x"}, {"text": LONG_MISS, "topic": "y"}]
    table = with_system_columns(rows)
    keys = table.column("_dw_row_key").to_pylist()
    with sync_session_factory()() as db:
        v = make_version(db, table, ROLES)
    out = report(str(v.id), {"benchmark_source_ids": [source], "n": N})
    result = out.result
    assert result["rows_unmeasured"] == 10
    (entry,) = result["benchmarks"]
    assert entry["rows_unmeasured"] == 10
    assert entry["items"] == 3 and entry["items_unmeasured"] == 2
    assert entry["rows_overlapping"] == 1
    assert entry["max_overlap"] == 1.0
    assert [r["row_key"] for r in entry["rows"]] == [keys[10]]
    assert not set(keys[:10]) & {r["row_key"] for r in entry["rows"]}


def test_a_version_of_only_short_rows_says_every_row_unmeasured(
    data_dir: Path, clean_db: None
) -> None:
    """``max_overlap`` keeps its type (the answer contract's revision 9 is additive), so over no
    measured row it is ``0.0``; ``rows_unmeasured`` equal to ``n_rows`` is what says nothing was
    measured."""
    source = bench(data_dir)
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns(short_rows()), ROLES)
    result = report(str(v.id), {"benchmark_source_ids": [source], "n": N}).result
    entry = result["benchmarks"][0]
    assert entry["rows_overlapping"] == 0 and entry["rows"] == []
    assert entry["rows_unmeasured"] == result["rows_unmeasured"] == result["n_rows"] == 10
    assert entry["max_overlap"] == 0.0


def test_contamination_check_reports_unmeasured(data_dir: Path, clean_db: None) -> None:
    """The report operator counts the short rows, keeps them out of its hit figures, and states
    how it read them (its report's ``short_rows``)."""
    source = bench(data_dir)
    sink: list[dict[str, Any]] = []
    run_operator(
        "contamination_check",
        {"benchmark_source_id": source, "benchmark_revision": "c" * 40},
        with_system_columns(short_rows() + [{"text": LONG_MISS, "topic": "y"}]),
        ROLES,
        report_sink=sink,
    )
    (rep,) = sink
    assert rep["rows_unmeasured"] == 10 and rep["rows_overlapping"] == 0
    assert rep["max_overlap"] == 0.0  # one measured row, no overlap
    assert rep["items_unmeasured"] == 2
    assert rep["short_rows"] == cs.SHORT_ROWS == "unmeasured/v1"


def test_decontaminate_keeps_and_counts_unmeasured_rows(data_dir: Path, clean_db: None) -> None:
    """PD-026-10 (a): a short row is kept (it drops only on evidence) and counted; the measured
    overlapping row is dropped; the statistic of a short row is null, never ``0.0``."""
    from src.operators.native.curation.contamination import Decontaminate
    from src.operators.native.curation.contamination import cs as op_cs

    source = bench(data_dir)
    rows = short_rows() + [{"text": LONG_HIT, "topic": "x"}]
    table = with_system_columns(rows)
    params = {"benchmark_source_id": source, "benchmark_revision": "c" * 40, "threshold": 0.5}
    sink: list[dict[str, Any]] = []
    ran = run_operator("decontaminate", params, table, ROLES, report_sink=sink)
    assert ran.output.num_rows == 10
    assert len(ran.events_by_reason("benchmark_overlap")) == 1
    (rep,) = sink
    assert rep["rows_unmeasured"] == 10 and rep["short_rows"] == "unmeasured/v1"

    class Ctx:
        input_reader = None
        content_columns = ["text"]

    assert op_cs is cs
    stats = Decontaminate().compute_statistics(table, params, Ctx())["ngram_overlap"]  # type: ignore[arg-type]
    assert stats.type == pa.float64()
    assert stats.to_pylist()[:10] == [None] * 10 and stats.to_pylist()[10] == 1.0


async def test_the_route_stores_short_rows_and_skips_a_pre_fix_report(
    client: httpx.AsyncClient, data_dir: Path, operator_name: str
) -> None:
    """FR-026.2 (M-02): the route's stored params carry ``short_rows``; a stored pre-fix report for
    the same request is neither returned as current by the run route nor served by the read
    route."""
    source = bench(data_dir)
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns(short_rows()), ROLES)
    base = f"/api/v1/versions/{v.id}/contamination"
    # a report stored before 026, with the parameters the route built then
    from src.services.curation.api import TEXT_CONTENT

    old = report(
        str(v.id), {"benchmark_source_ids": [source], "n": N, "content_read": TEXT_CONTENT}
    )
    assert set(old.params) == PRE_FIX_PARAMS_KEYS
    missing = await client.get(base)
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "contamination_not_run"
    ran = await client.post(base, json={"benchmark_source_ids": [source], "n": N})
    assert ran.status_code == 200, ran.text
    assert ran.json()["outcome"] == "inline", "a pre-fix report was returned as current"
    stored_id = ran.json()["report"]["id"]
    assert stored_id != str(old.id)
    with sync_session_factory()() as db:
        stored = db.get(VersionReport, stored_id)
        assert stored is not None
        assert stored.params["short_rows"] == "unmeasured/v1"
        assert stored.params_hash != old.params_hash
    served = (await client.get(base)).json()
    assert served["id"] == stored_id
    assert served["result"]["rows_unmeasured"] == 10
    assert served["result"]["benchmarks"][0]["rows_unmeasured"] == 10
    again = await client.post(base, json={"benchmark_source_ids": [source], "n": N})
    assert again.json()["outcome"] == "existing" and again.json()["report"]["id"] == stored_id
