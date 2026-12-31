"""Help-page coverage for ENH-018's corrections (027 FR-027.27; FTASKS 10.1).

Each changed statistic is described on its manual page, names the fix id it predates and the way to
compute it again. The fix ids and re-run tools are read from the LIVE registry
(``services.math_fixes.FIXES``), so a page cannot drift from what ``dataworks_list_math_fix_reruns``
answers. Negative control: delete a page's section (or a fix id from it) and its case goes red.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.services import math_fixes

DOCS = Path(__file__).resolve().parents[3] / "docs"

#: page -> the registry kinds it explains, and the terms its section must use
PAGES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "calibration.md": (
        ("calibration_record",),
        (
            "ranking gate",
            "calibration gate",
            "Expected calibration error (ECE)",
            "Kept-positive precision",
            "`paired_rater`",
            "30 rows",
            "too_few_rows",
            "small_class",
            "N-failing_calibration",
            "Wilson interval",
        ),
    ),
    "labeling.md": (
        ("aggregate_label_run", "same_family_judge_run"),
        (
            "Plurality",
            "winning_share",
            "no_majority",
            "Dawid–Skene",
            "aggregation_method_refused",
            "Krippendorff's alpha",
            "Cohen's kappa",
            "family",
        ),
    ),
    "curation.md": (
        ("leakage_report", "contamination_report", "old_operator_version"),
        (
            "Exact confirmation",
            "recall_at_threshold",
            "every_crossing_pair_exact/v2",
            "dedup_minhash@1.1.0",
            "representative",
            "doc_freq_gt10/v1",
            "decontaminate@1.2.0",
        ),
    ),
    "detector-sets.md": (
        ("wording_figure", "detector_agreement_report"),
        ("dw.wording/v3", "0.95", "near duplicates not checked", "exact_row_key"),
    ),
    "jlens-sets.md": (("jlens_overlap_report",), ("never below **8**", "rows_unmeasured")),
}


def _kind(name: str) -> math_fixes.FixKind:
    return next(k for k in math_fixes.FIXES if k.kind == name)


@pytest.mark.parametrize("page", sorted(PAGES))
def test_each_page_explains_its_corrections(page: str) -> None:
    text = (DOCS / page).read_text()
    kinds, terms = PAGES[page]
    missing = [t for t in terms if t not in text]
    assert not missing, (page, missing)
    for name in kinds:
        kind = _kind(name)
        ids = [i for i in kind.fix_ids if i not in text]
        assert not ids, (page, name, ids)
        assert kind.mcp_tool in text, (page, name, kind.mcp_tool)


def test_every_registered_kind_is_on_a_page() -> None:
    covered = {k for kinds, _ in PAGES.values() for k in kinds}
    # The manifest entry and the J-Lens labels set are explained with their parent kinds
    # (calibration records, aggregate runs), whose fix ids they share.
    explained_with_parent = {"manifest_calibration_entry", "jlens_annotation_labels"}
    rest = {k.kind for k in math_fixes.FIXES} - covered - explained_with_parent
    assert not rest, sorted(rest)


def test_no_page_calls_a_ranking_verdict_calibrated() -> None:
    for page in PAGES:
        assert "Calibrated:" not in (DOCS / page).read_text(), page
