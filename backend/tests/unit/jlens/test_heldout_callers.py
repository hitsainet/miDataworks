"""``refuse_heldout_unlabelled`` at publish and export (feature 026, FR-026.27; FTASKS 14.2).
Pinned by AST (file, enclosing function, count); the behaviour at export is
``tests/integration/jlens/test_phase4_sets.py::test_an_unlabelled_held_out_refuses_export``.
Control M-19 (the publish call removed → red here)."""

from __future__ import annotations

from tests.support.ast_calls import calls


def test_publish_and_export_each_call_it_once() -> None:
    found = calls("services.jlens.calibration.refuse_heldout_unlabelled")
    assert {k: len(v) for k, v in found.items()} == {
        ("services/publishing/publish_job.py", "run_publish"): 1,
        ("services/exports/export_service.py", "request_export"): 1,
    }
