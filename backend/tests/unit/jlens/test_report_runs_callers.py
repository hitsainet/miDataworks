"""One report runner (feature 026, FTID I9; FTASKS 8.1, 8.2): the curation routes and the J-Lens
overlap check call the same ``report_runs.run_report``, pinned by AST (file, enclosing function,
call count and the kind each call names); the leakage cap is 15 evaluation versions.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.schemas.curation import LeakageRun
from tests.support.ast_calls import calls


def test_run_report_is_called_by_the_route_runner_and_the_overlap_check() -> None:
    found = calls("services.curation.report_runs.run_report")
    got = {key: [a.get(1) for a in args] for key, args in found.items()}
    assert got == {
        # every curation run route goes through ``_run`` (its kind is a variable there)
        ("api/v1/endpoints/curation.py", "_run.decide"): [None],
        # FR-026.17: one leakage report, then one contamination report per evaluation version
        ("services/jlens/overlap.py", "run"): ["leakage", "contamination"],
    }


def test_latest_is_the_read_routes_reader() -> None:
    found = calls("services.curation.report_runs.latest")
    assert {k: len(v) for k, v in found.items()} == {
        ("api/v1/endpoints/curation.py", "_latest.read"): 1
    }


def test_the_leakage_cap_is_fifteen_versions() -> None:
    """FTASKS 8.2 (T-B4): fifteen against-versions are accepted, a sixteenth refused."""
    ids = [f"v{i}" for i in range(16)]
    assert LeakageRun(against_version_ids=ids[:15]).against_version_ids == ids[:15]
    with pytest.raises(ValidationError) as exc:
        LeakageRun(against_version_ids=ids)
    assert exc.value.errors()[0]["type"] == "too_long"
