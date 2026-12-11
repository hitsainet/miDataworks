"""``caveats.jlens_caveats`` (feature 026, FR-026.20; FTASKS 7.3): overlap is stated, never
refused. Control M-13 (the ``jlens_overlap_found`` emission removed)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.services.jlens import caveats, overlap

EVAL = "01JEVAL"


def version(*marks: dict[str, Any] | None) -> Any:
    return SimpleNamespace(splits=[{"name": f"s{i}", "jlens": m} for i, m in enumerate(marks)])


def fit(against: list[str]) -> dict[str, Any]:
    return {"set_kind": "fit_corpus", "overlap_with": against}


def test_a_version_with_no_jlens_set_has_none() -> None:
    assert caveats.jlens_caveats(None, version(None, None)) == []  # type: ignore[arg-type]


def test_a_set_that_names_no_evaluation_version_is_not_checked() -> None:
    (c,) = caveats.jlens_caveats(None, version(fit([])))  # type: ignore[arg-type]
    assert (c["code"], c["severity"], c["detail"]) == (
        "jlens_overlap_not_checked",
        "amber",
        {"against": []},
    )
    assert "names none" in c["message"]


def test_a_set_with_no_current_report_is_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """``overlap.read`` itself is exercised on real reports in
    ``tests/integration/jlens/test_overlap.py`` (FTASKS 8.5)."""
    monkeypatch.setattr(
        overlap, "read", lambda session, v, against: overlap._not_checked(list(against))
    )
    (c,) = caveats.jlens_caveats(None, version(fit([EVAL])))  # type: ignore[arg-type]
    assert c["code"] == "jlens_overlap_not_checked" and c["detail"] == {"against": [EVAL]}
    assert "no current report" in c["message"]


def _checked(monkeypatch: pytest.MonkeyPatch, **counts: int) -> None:
    block = {
        "state": "checked",
        "against": [EVAL],
        "report_ids": ["rep_leak", "rep_cont"],
        "counts": {"exact": 0, "near": 0, "containment": 0, "rows_unmeasured": 0, **counts},
    }
    monkeypatch.setattr(overlap, "read", lambda session, v, against: block)


def test_overlap_found_is_stated_with_counts_and_report_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-13."""
    _checked(monkeypatch, exact=2, containment=1)
    (c,) = caveats.jlens_caveats(None, version(fit([EVAL])))  # type: ignore[arg-type]
    assert c["code"] == "jlens_overlap_found" and c["severity"] == "amber"
    assert c["detail"] == {
        "against": [EVAL],
        "counts": {"exact": 2, "near": 0, "containment": 1, "rows_unmeasured": 0},
        "report_ids": ["rep_leak", "rep_cont"],
    }
    assert "2 exact, 0 near, 1 contained" in c["message"]


def test_a_clean_check_has_no_caveat(monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(monkeypatch, rows_unmeasured=3)
    assert caveats.jlens_caveats(None, version(fit([EVAL]))) == []  # type: ignore[arg-type]
