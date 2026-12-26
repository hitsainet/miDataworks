"""miWorkbench's ``jspace-contracts-v1.json``, vendored byte-identical (026 FR-026.25, .30; PD-026-5;
FTASKS 15.1).

miWorkbench owns ``docs/schemas/jspace-contracts-v1.json``; this repository reads its
``WatchlistDocument`` (``mistudio.jspace-watchlist/v1``) to validate a watchlist before taking its
name, scoring definition or ``concepts[].token`` (``services/jlens/watchlist.py``). With no
miWorkbench checkout this SKIPS LOUDLY; under ``MIDATAWORKS_REQUIRE_CROSS_REPO_CHECKS=1`` an absent
sibling FAILS (``tests/support/siblings.absent``).
"""

from __future__ import annotations

import json

from src.services.jlens.watchlist import VENDORED
from tests.support.siblings import absent, sibling_repo

NAME = "jspace-contracts-v1.json"


def test_the_vendored_copy_equals_miworkbenchs_file() -> None:
    theirs = sibling_repo("miWorkbench") / "docs" / "schemas" / NAME
    if not theirs.exists():
        absent(
            f"MIWORKBENCH_REPO: no miWorkbench docs/schemas/{NAME} at {theirs}; the byte-identity "
            "of the vendored J-space contracts is unchecked."
        )
    assert (
        VENDORED.read_bytes() == theirs.read_bytes()
    ), f"{VENDORED} differs from miWorkbench's {theirs}: re-vendor it with cp"


def test_the_vendored_copy_holds_the_watchlist_document() -> None:
    document = json.loads(VENDORED.read_text(encoding="utf-8"))
    watchlist = document["$defs"]["WatchlistDocument"]
    assert watchlist["properties"]["kind"]["const"] == "mistudio.jspace-watchlist/v1"
    assert {"name", "scoring_definition"} <= set(watchlist["required"])
