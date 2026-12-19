"""027 FR-027.20 (BR-404; finding F10): the contamination boilerplate rule.

Brown et al. (arXiv 2005.14165, App. C) ignore a 13-gram that occurs in more than ten documents.
Here the documents are the checked version's rows: an n-gram found in more than
``BOILERPLATE_MIN_ROWS`` (10) of them is boilerplate (a shared footer, a licence line) and is not a
match. The denominator stays every n-gram of the row.

The F10 fixture: a legal footer in 500 of 2000 rows and in 3 of 200 benchmark items. Without the
rule every footer row is flagged (500); with it at most 1 is (a 13-gram straddling one body word and
twelve footer words, which a frequency cut-off cannot remove).

The rule changes how a report reads, so it changes the report's identity: every builder adds
``boilerplate: "doc_freq_gt10/v1"`` and a stored report without it is never served as current
(control M-12, ``test_old_report_not_current``).
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from src.core.database import sync_session_factory
from src.services.curation import contamination_service as cs
from src.services.curation import report_service
from src.services.curation.codes import ReportInput
from src.services.curation.kinds import compute_for
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version, run_operator
from tests.support.version_fixtures import make_source

ROLES = {"text": "content"}
N = 13
BOILER = (
    "this content is provided for informational purposes only and does not constitute legal or "
    "medical advice of any kind"
)


def _f10() -> tuple[list[str], list[str]]:
    """The finding's fixture, seeded: (benchmark items, version rows)."""
    r = random.Random(0)
    vocab = [f"w{i}" for i in range(5000)]

    def body(k: int) -> str:
        return " ".join(r.choice(vocab) for _ in range(k))

    items = [body(60) + " " + (BOILER if i < 3 else "") for i in range(200)]
    rows = [body(80) + " " + (BOILER if i % 4 == 0 else "") for i in range(2000)]
    return items, rows


def _bench(items: list[str]) -> cs.Benchmark:
    b = cs.Benchmark("s", "bench", "rev", items, np.empty(0, dtype=np.int64), [])
    b.index, b.item_hashes = b.at(N)
    return b


def test_the_constants() -> None:
    assert cs.BOILERPLATE == "doc_freq_gt10/v1"
    assert cs.BOILERPLATE_MIN_ROWS == 10


def test_f10_flags_at_most_one_of_2000_rows() -> None:
    """FR-027.20 AC: without the rule the footer flags 500 rows; with it at most 1."""
    items, rows = _f10()
    bench = _bench(items)
    before = [s for s, _ in cs.overlaps(rows, bench, N) if s]
    assert len(before) == 500  # the fixture does what the finding says
    ignored = cs.boilerplate_hashes(rows, bench.index, N)
    assert ignored.size > 0
    after = [s for s, _ in cs.overlaps(rows, bench, N, ignored) if s]
    assert len(after) <= 1


def test_df_counts_rows_once_and_the_cut_is_strictly_more_than_ten() -> None:
    """An n-gram in exactly 10 rows is kept; in 11 it is ignored. A row repeating it counts once."""
    phrase = " ".join(f"p{i}" for i in range(N))
    bench = _bench([phrase])
    ten = [f"{phrase} {phrase} r{i}" for i in range(10)] + [f"x{i} " * 20 for i in range(5)]
    assert cs.boilerplate_hashes(ten, bench.index, N).size == 0
    eleven = ten + [f"{phrase} r10"]
    assert (
        cs.boilerplate_hashes(eleven, bench.index, N).tolist()
        == bench.index[
            np.isin(bench.index, np.array(cs.word_ngram_hashes(phrase, N), dtype=np.int64))
        ].tolist()
    )


def test_the_denominator_stays_every_ngram() -> None:
    """An ignored n-gram is not a match, but it still counts in the row's denominator."""
    phrase = " ".join(f"p{i}" for i in range(N))
    hit = " ".join(f"h{i}" for i in range(N))
    bench = _bench([phrase, hit])
    rows = [f"{phrase} {hit}"] + [f"{phrase} filler{i}" for i in range(11)]
    ignored = cs.boilerplate_hashes(rows, bench.index, N)
    share, _ = cs.overlaps(rows[:1], bench, N, ignored)[0]
    total = len(cs.word_ngram_hashes(rows[0], N))
    assert share == 1 / total


def _report(version_id: str, params: dict[str, Any]) -> Any:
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


def _footer_version(data_dir: Path) -> tuple[str, str]:
    """A benchmark holding the footer and a version where 12 of 13 rows carry it."""
    r = random.Random(1)

    def body(k: int) -> str:
        return " ".join(f"v{r.randrange(5000)}" for _ in range(k))

    source = make_source(
        data_dir,
        {"test": [{"text": body(40) + " " + BOILER}, {"text": body(40)}]},
        repo_id="org/boilerplate-bench",
        commit="b" * 40,
    )
    rows = [{"text": body(30) + " " + BOILER} for _ in range(12)] + [{"text": body(30)}]
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns(rows), ROLES)
        return source, str(v.id)


def test_the_report_ignores_boilerplate_only_with_the_mark(data_dir: Path, clean_db: None) -> None:
    """The rule follows the report's params: with the mark the footer flags nothing and
    ``ignored_ngrams`` counts it; without it (a pre-027 identity) the footer flags 12 rows."""
    source, vid = _footer_version(data_dir)
    base = {"benchmark_source_ids": [source], "n": N, "short_rows": cs.SHORT_ROWS}
    old = _report(vid, base).result["benchmarks"][0]
    assert old["rows_overlapping"] == 12 and old["ignored_ngrams"] == 0
    new = _report(vid, {**base, "boilerplate": cs.BOILERPLATE}).result["benchmarks"][0]
    assert new["rows_overlapping"] == 0
    assert new["ignored_ngrams"] == len(cs.word_ngram_hashes(BOILER, N))


async def test_old_report_not_current(
    client: httpx.AsyncClient, data_dir: Path, operator_name: str
) -> None:
    """M-12: a stored report without the boilerplate mark (but with ``short_rows``) is neither
    served by the read route, nor returned by the run route, nor read by the detector-set
    evidence; the route stores the mark."""
    from src.services.curation.api import TEXT_CONTENT
    from src.services.detector_sets.set_service import _newest_contamination

    source, vid = _footer_version(data_dir)
    old = _report(
        vid,
        {
            "benchmark_source_ids": [source],
            "n": N,
            "content_read": TEXT_CONTENT,
            "short_rows": cs.SHORT_ROWS,
        },
    )
    assert "boilerplate" not in old.params
    base = f"/api/v1/versions/{vid}/contamination"
    missing = await client.get(base)
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "contamination_not_run"
    with sync_session_factory()() as db:
        assert _newest_contamination(db, vid) is None
    ran = await client.post(base, json={"benchmark_source_ids": [source], "n": N})
    assert ran.status_code == 200, ran.text
    assert ran.json()["outcome"] == "inline", "a pre-027 report was returned as current"
    report = ran.json()["report"]
    assert report["id"] != str(old.id)
    assert report["params"]["boilerplate"] == cs.BOILERPLATE
    assert report["result"]["benchmarks"][0]["rows_overlapping"] == 0
    served = (await client.get(base)).json()
    assert served["id"] == report["id"]
    with sync_session_factory()() as db:
        assert str(_newest_contamination(db, vid).id) == report["id"]


def test_decontaminate_1_2_0_ignores_boilerplate_and_older_versions_do_not(
    data_dir: Path, clean_db: None
) -> None:
    """``decontaminate@1.2.0`` keeps the footer rows (the footer is boilerplate) and states the
    rule; @1.1.0 still drops them, as it always read."""
    r = random.Random(2)

    def body(k: int) -> str:
        return " ".join(f"d{r.randrange(5000)}" for _ in range(k))

    source = make_source(
        data_dir,
        {"test": [{"text": BOILER}]},
        repo_id="org/boilerplate-bench-2",
        commit="d" * 40,
    )
    rows = [{"text": body(3) + " " + BOILER} for _ in range(12)]
    table = with_system_columns(rows)
    params = {"benchmark_source_id": source, "benchmark_revision": "d" * 40, "threshold": 0.5}
    sink: list[dict[str, Any]] = []
    new = run_operator("decontaminate", params, table, ROLES, report_sink=sink, version="1.2.0")
    assert new.output.num_rows == 12
    (rep,) = sink
    assert rep["boilerplate"] == cs.BOILERPLATE and rep["ignored_ngrams"] > 0
    sink.clear()
    old = run_operator("decontaminate", params, table, ROLES, report_sink=sink, version="1.1.0")
    assert old.output.num_rows == 0
    assert "boilerplate" not in sink[0]


def test_decontaminate_current_version_is_1_2_0() -> None:
    """The registration, in the registry built the production way: ``decontaminate`` resolves
    to 1.2.0 (registered after 1.1.0) and its manifest says so."""
    from tests.support.curation_fixtures import registry

    reg = registry()
    assert reg.current_version("decontaminate") == "1.2.0"
    assert reg.get("decontaminate", "1.1.0") is not None
    assert reg.get("decontaminate", "1.0.0") is not None
