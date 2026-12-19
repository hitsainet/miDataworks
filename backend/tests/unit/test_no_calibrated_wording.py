"""027 FR-027.8: a ranking verdict (AUROC) is never called "calibrated". Scans the frontend source,
the docs and the MCP tool descriptions for the old status-line words."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOTS = (REPO / "frontend" / "src", REPO / "docs", REPO / "backend" / "src" / "mcp_server")
SUFFIXES = {".ts", ".tsx", ".md", ".py"}
#: "Calibrated:" and "Not calibrated" were the Label step's words for a gate-2 (ranking) verdict
OLD = re.compile(r"\bCalibrated:|\bNot calibrated\b")


def test_the_roots_exist_and_hold_files() -> None:
    for root in ROOTS:
        assert root.is_dir(), root
    assert (REPO / "frontend" / "src" / "components" / "calibration" / "format.ts").is_file()


def test_no_calibrated_wording() -> None:
    hits = [
        f"{path.relative_to(REPO)}:{n}"
        for root in ROOTS
        for path in root.rglob("*")
        if path.suffix in SUFFIXES and path.is_file() and "node_modules" not in path.parts
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
        if OLD.search(line)
    ]
    assert not hits, hits
