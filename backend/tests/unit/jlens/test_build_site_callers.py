"""The J-Lens mark and caveat producers at their callers, by AST (feature 026, FTID I7, I-Q3;
FTASKS 7.2, 7.3): file, enclosing function and call count. The behaviour is pinned by
``tests/integration/jlens/test_shipped_marks.py``; these pins catch a caller that is removed or
doubled. Controls: M-32 (the export call removed), M-13 (the caveat emission removed)."""

from __future__ import annotations

from tests.support.ast_calls import calls


def _counts(target: str) -> dict[tuple[str, str], int]:
    return {key: len(found) for key, found in calls(target).items()}


def test_shipped_jlens_is_called_once_at_each_build_site() -> None:
    assert _counts("services.jlens.marks.shipped_jlens") == {
        ("services/publishing/build_service.py", "run_build"): 1,
        ("services/exports/export_service.py", "_run"): 1,
    }


def test_jlens_caveats_is_called_once_at_each_manifest_site() -> None:
    assert _counts("services.jlens.caveats.jlens_caveats") == {
        ("services/publishing/publish_job.py", "run_publish"): 1,
        ("services/publishing/drafts.py", "built_document"): 1,
        ("services/exports/export_service.py", "export_manifest"): 1,
        ("services/exports/reward_bundle.py", "_manifest"): 1,
        # not a manifest site: the shelf's detail answers the caveats a publish would carry now
        # (FR-026.37; FTASKS 9.4)
        ("services/jlens/sets.py", "get_set"): 1,
    }
