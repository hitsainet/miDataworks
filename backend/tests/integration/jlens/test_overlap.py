"""The fitting/evaluation overlap check (feature 026, FR-026.17, .19, .20; FTID I9, I10;
FTASKS 8.2 - 8.5). Real versions, the real report runner, the real leakage and contamination
computations.

The fixture: a fitting version whose rows are long sentences; one evaluation version whose single
prompt is ten words copied verbatim from the middle of a fitting row (contained, not an exact or
near duplicate: the fitting row is three times longer). At the default N = 13 that prompt has no
N-gram and would be unmeasured; the length-adapted pass measures it at N = 10 and catches it.
Controls: M-11 (the containment pass removed), M-12 (N fixed at 13), M-33 (the stale-digest
comparison removed), M-DIG (the benchmark digest refusal removed).

The digests are read from the files (``make_version`` stores ``"0" * 64`` for every split's
recorded digest, so a check of the stored field would agree by construction).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from src.core.database import sync_session_factory
from src.core.storage import resolve_under_data_dir
from src.models import Version
from src.services.curation import contamination_service as cs
from src.services.curation.errors import CurationError
from src.services.jlens import overlap
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version

ROLES = {"text": "content"}
WORDS = [f"w{i:02d}" for i in range(60)]
#: the evaluation prompt: ten words from the middle of the second fitting row
PROMPT = " ".join(WORDS[40:50])
FIT_ROWS = [
    " ".join(WORDS[0:30]),
    " ".join(WORDS[30:60]),
    " ".join(f"fit{i}" for i in range(30)),
]
EVAL_ROWS = [PROMPT, " ".join(f"eval{i}" for i in range(20)), "too short"]


def _version(rows: list[str]) -> str:
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns([{"text": t} for t in rows]), ROLES)
        return str(v.id)


def _run(fit: str, evals: list[str]) -> dict[str, Any]:
    with sync_session_factory()() as db:
        return overlap.run(db, fit, evals, started_by="t", origin="operator")


def _read(fit: str, against: list[str]) -> dict[str, Any] | None:
    with sync_session_factory()() as db:
        version = db.get(Version, fit)
        assert version is not None
        return overlap.read(db, version, against)


def test_the_fixture_is_contained_not_duplicated() -> None:
    """The prompt is in a fitting row, is shorter than N = 13 and longer than ``n_min``, and no
    fitting row equals it: so only containment can find it."""
    assert PROMPT in FIT_ROWS[1] and PROMPT not in FIT_ROWS
    assert overlap.N_MIN < len(PROMPT.split()) < cs.DEFAULT_N


def test_a_short_prompt_contained_in_a_fitting_row_is_reported_under_containment(
    data_dir: Path, clean_db: None
) -> None:
    """FR-026.17 (M-11, M-12): containment 1, exact 0, near 0; the short row is unmeasured; the
    containing fitting row is named."""
    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    ran = _run(fit, [ev])
    assert ran["leakage"]["outcome"] == "inline"
    assert ran["contamination"][ev]["outcome"] == "inline"
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"
    assert block["counts"] == {"exact": 0, "near": 0, "containment": 1, "rows_unmeasured": 1}
    leak_id = ran["leakage"]["report"]["id"]
    cont_id = ran["contamination"][ev]["report"]["id"]
    assert block["report_ids"] == [leak_id, cont_id] and block["against"] == [ev]
    (entry,) = ran["contamination"][ev]["report"]["result"]["benchmarks"]
    assert entry["source_id"] == fit and entry["rows_overlapping"] == 1
    (hit,) = entry["rows"]
    assert hit["overlap"] == 1.0
    fit_keys = with_system_columns([{"text": t} for t in FIT_ROWS]).column("_dw_row_key")
    assert hit["item"].endswith(":" + fit_keys.to_pylist()[1])


def test_an_exact_copy_is_reported_under_exact(data_dir: Path, clean_db: None) -> None:
    """The leakage side is counted per pair crossing the fitting and evaluation versions."""
    fit, ev = _version(FIT_ROWS), _version([FIT_ROWS[2], " ".join(f"e{i}" for i in range(20))])
    _run(fit, [ev])
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"
    assert block["counts"]["exact"] == 1 and block["counts"]["containment"] == 1


def test_no_report_reads_not_checked(data_dir: Path, clean_db: None) -> None:
    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    assert _read(fit, []) is None
    assert _read(fit, [ev]) == {
        "state": "not_checked",
        "against": [ev],
        "report_ids": [],
        "counts": None,
        "method": None,
    }


def _rebuild(version_id: str) -> None:
    """A rebuild that rewrote the version's file with other rows (the version row is immutable;
    its files are what a rebuild replaces): the logical digest of the file moves."""
    with sync_session_factory()() as db:
        v = db.get(Version, version_id)
        assert v is not None
        path = resolve_under_data_dir(v.splits[0]["path"])
    table = pq.read_table(path)
    pq.write_table(table.slice(0, table.num_rows - 1), path)


@pytest.mark.parametrize("moved", ["fit", "eval"])
def test_a_stale_digest_reads_not_checked(moved: str, data_dir: Path, clean_db: None) -> None:
    """FTASKS 8.5 (M-33): after either version's rows change, the stored counts are not served."""
    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    _run(fit, [ev])
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"
    _rebuild(fit if moved == "fit" else ev)
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "not_checked" and block["counts"] is None


def test_a_rebuilt_fit_version_refuses_the_stale_pin(data_dir: Path, clean_db: None) -> None:
    """FTASKS 8.4 (M-DIG): a benchmark version pinned at one digest and rebuilt refuses
    ``benchmark_digest_changed`` naming both digests."""
    fit = _version(FIT_ROWS)
    with sync_session_factory()() as db:
        v = db.get(Version, fit)
        pinned = cs.version_logical_digest(v)
        assert cs.load_benchmark_version(db, fit, pinned, 13).revision == pinned
    _rebuild(fit)
    with sync_session_factory()() as db:
        with pytest.raises(CurationError) as exc:
            cs.load_benchmark_version(db, fit, pinned, 13)
    assert exc.value.code == "benchmark_digest_changed"
    assert exc.value.status_code == 409
    found = exc.value.details["found"]
    assert exc.value.details == {"version_id": fit, "pinned": pinned, "found": found}
    assert found != pinned


def test_the_report_identity_keeps_the_pins(data_dir: Path, clean_db: None) -> None:
    """The contamination report's params pin both digests and ``n_min``; a source-only report's
    params gain none of these keys (stored reports keep their hash)."""
    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    params = _run(fit, [ev])["contamination"][ev]["report"]["params"]
    with sync_session_factory()() as db:
        f, e = db.get(Version, fit), db.get(Version, ev)
        assert params["benchmark_version_ids"] == [fit]
        assert params["benchmark_logical_digests"] == [cs.version_logical_digest(f)]
        assert params["version_logical_digest"] == cs.version_logical_digest(e)
    assert params["n_min"] == overlap.N_MIN and params["short_rows"] == cs.SHORT_ROWS
    assert params["boilerplate"] == cs.BOILERPLATE


def test_the_floor_is_eight_words() -> None:
    """027 FR-027.21 (Brown et al. App. C): the shortest row measured at its own length is 8 words
    (finding F11: at 5, 1.88% of unrelated 5-word prompts read as contained)."""
    assert overlap.N_MIN == 8


@pytest.mark.parametrize("length", [5, 7])
def test_a_prompt_under_eight_words_is_unmeasured_and_counted(
    length: int, data_dir: Path, clean_db: None
) -> None:
    """027 FR-027.21: a 5- (and 7-) word prompt copied verbatim from a fitting row is unmeasured,
    not contained, and is counted in ``rows_unmeasured``; an 8-word one is measured."""
    short = " ".join(WORDS[40 : 40 + length])
    eight = " ".join(WORDS[10:18])
    fit, ev = _version(FIT_ROWS), _version([short, eight])
    _run(fit, [ev])
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"
    assert block["counts"]["containment"] == 1
    assert block["counts"]["rows_unmeasured"] == 1


@pytest.mark.parametrize("fresh", ["leakage", "contamination"])
def test_one_stale_report_is_enough_to_read_not_checked(
    fresh: str, data_dir: Path, clean_db: None
) -> None:
    """M-33, M-33b: each report's pin is checked on its own. After the evaluation version's rows
    change, ONE of the two reports is run again over the new rows: the other still pins the old
    digest, so the pair reads ``not_checked``."""
    from src.services.curation import report_runs
    from src.services.curation.codes import ReportInput
    from src.services.curation.leakage_service import against_inputs, leakage_params

    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    _run(fit, [ev])
    _rebuild(ev)
    with sync_session_factory()() as db:
        f, e = db.get(Version, fit), db.get(Version, ev)
        assert f is not None and e is not None
        if fresh == "leakage":
            params = leakage_params(None, None, against_version_ids=[ev])
            params["logical_digests"] = {
                fit: cs.version_logical_digest(f),
                ev: cs.version_logical_digest(e),
            }
            inputs = against_inputs(db, fit, [ev])
            kind, on = "leakage", fit
        else:
            params = overlap.contamination_params(f, e, None, None)
            inputs, kind, on = [ReportInput(ev)], "contamination", ev
        status, _ = report_runs.run_report(
            db, kind, on, params, inputs, started_by="t", origin="operator"
        )
        assert status == 200
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "not_checked"
    # and with both run again over the new rows, the pair is checked
    _run(fit, [ev])
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"


def test_pairs_inside_the_fitting_version_are_not_overlap(data_dir: Path, clean_db: None) -> None:
    """M-CROSS: a row the fitting version holds in two of its own splits is a leakage pair, but not
    a fit/evaluation overlap: only pairs crossing into an evaluation version's split count."""
    import pyarrow as pa

    table = pa.concat_tables(
        [
            with_system_columns([{"text": t} for t in FIT_ROWS], split="train"),
            with_system_columns([{"text": FIT_ROWS[0]}], split="test"),
        ]
    )
    with sync_session_factory()() as db:
        fit = str(make_version(db, table, ROLES).id)
    ev = _version([" ".join(f"e{i}" for i in range(20))])
    ran = _run(fit, [ev])
    assert sum(ran["leakage"]["report"]["result"]["exact_pairs"].values()) == 1
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "checked"
    assert block["counts"]["exact"] == 0 and block["counts"]["near"] == 0


def test_a_contamination_report_without_the_boilerplate_mark_reads_not_checked(
    data_dir: Path, clean_db: None
) -> None:
    """027 FR-027.20 (M-12, the overlap reader): a stored contamination report computed before the
    boilerplate rule (``short_rows`` but no ``boilerplate``) is not current, so the pair reads
    ``not_checked`` even though the leakage report and every digest pin match."""
    from src.services.curation import report_runs
    from src.services.curation.codes import ReportInput
    from src.services.curation.leakage_service import against_inputs, leakage_params

    fit, ev = _version(FIT_ROWS), _version(EVAL_ROWS)
    with sync_session_factory()() as db:
        f, e = db.get(Version, fit), db.get(Version, ev)
        assert f is not None and e is not None
        params = leakage_params(None, None, against_version_ids=[ev])
        params["logical_digests"] = {
            fit: cs.version_logical_digest(f),
            ev: cs.version_logical_digest(e),
        }
        report_runs.run_report(
            db,
            "leakage",
            fit,
            params,
            against_inputs(db, fit, [ev]),
            started_by="t",
            origin="operator",
        )
        old = overlap.contamination_params(f, e, None, None)
        del old["boilerplate"]
        status, _ = report_runs.run_report(
            db, "contamination", ev, old, [ReportInput(ev)], started_by="t", origin="operator"
        )
        assert status == 200
    block = _read(fit, [ev])
    assert block is not None and block["state"] == "not_checked"


def test_the_containment_pass_ignores_boilerplate(data_dir: Path, clean_db: None) -> None:
    """027 FR-027.20 on the length-adapted pass: a 14-word footer in a fitting row and in 12
    evaluation rows is boilerplate (more than 10 of the evaluation rows hold it), so those rows do
    not read as contained; a 10-word prompt from a fitting row still does."""
    footer = " ".join(f"foot{i}" for i in range(14))
    fit_rows = [*FIT_ROWS, " ".join(f"z{i}" for i in range(10)) + " " + footer]
    eval_rows = [PROMPT] + [f"u{i}a u{i}b u{i}c u{i}d u{i}e {footer}" for i in range(12)]
    fit, ev = _version(fit_rows), _version(eval_rows)
    ran = _run(fit, [ev])
    (entry,) = ran["contamination"][ev]["report"]["result"]["benchmarks"]
    assert entry["ignored_ngrams"] > 0
    block = _read(fit, [ev])
    assert block is not None and block["counts"]["containment"] == 1
