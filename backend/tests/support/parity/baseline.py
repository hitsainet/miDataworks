"""The parity baseline: the gaps open when the guard landed (ENH-014 PW0 Q-C1 (a), Q-C2 (a)).

A row is ``(method, path, field, side, wave, source)``: a write route (or one request-body field
of a PATCH or PUT route) that lacks its ``ui`` or ``mcp`` side, the wave that closes it, and its
sweep row (``reviews/2026-11-29_ui-mcp-parity-sweep.md`` §miDataworks, cited "sweep miDataworks
<n>") or a PW0 ruling (``PW0-R<n>``). The guard (``tests/unit/test_ui_mcp_parity_guard.py``)
holds the baseline to three checks, because no one of them closes every hole:

1. **Still a gap.** A row whose side is now present fails (a contradiction): remove the row in
   the commit that closes it. A row for a route, field or side that does not exist fails (stale).
2. **Subset of the sealed origin.** The rows must be a subset of ``baseline_origin.json``, whose
   SHA-256 and row count are pinned in the guard's source (``ORIGIN_SHA256``, ``ORIGIN_ROWS``).
   Adding a row means editing the sealed file and the pinned digest, in one visible diff.
3. **No growth against the merge base** (private CI, history present): the rows must be a subset
   of this file's rows at the merge base with ``origin/main`` (``HEAD~1`` on ``main`` itself, or
   ``PARITY_BASE`` when set). The mirror is a parentless snapshot, so it skips there, loudly.

And one more: ``test_the_baseline_is_empty`` (Q-C3 (a)) was a STRICT expected failure until the
last row left. ENH-014 PW2 (2026-11-30) closed every miDataworks row, so the marker is gone and the
assertion is plain: the baseline is empty and stays so (BRD BR-3).

How to re-seal after a wave lands (the PW2 builder, after merging its UI branches and tools):

1. Regenerate the UI call index:
   ``cd frontend && npm run parity:index`` (or, from the repo root, the Node 26 container:
   ``docker run --rm -u $(id -u):$(id -g) -e HOME=/tmp -v "$PWD":/repo -w /repo/frontend node:26
   node scripts/parity/ui-call-index.mjs``).
2. With the backend test environment set (``DATABASE_URL``, ``REDIS_URL``,
   ``SETTINGS_ENCRYPTION_KEY``, ``INTERNAL_API_SECRET``; no database is opened), from ``backend/``:
   ``python scripts/parity_baseline.py`` prints what changed (rows closed, gaps not baselined);
   ``python scripts/parity_baseline.py --write`` rewrites the rows below, ``baseline_origin.json``
   and the two pinned constants in ``tests/unit/test_ui_mcp_parity_guard.py``. It REFUSES a gap
   that has no row yet: a new gap is a defect to fix (or a reconciled ruling to add by hand with
   ``--add``), never something to park here.
3. Run ``pytest tests/unit/test_ui_mcp_parity_guard.py`` and commit the index, this file, the
   origin file and the guard together.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

from tests.support.parity.records import BaselineRow

ORIGIN_FILE = Path(__file__).with_name("baseline_origin.json")

# --- BEGIN BASELINE (written by backend/scripts/parity_baseline.py; edit only with a re-seal) ---
BASELINE: tuple[tuple[str, str, str | None, str, str, str], ...] = ()
# --- END BASELINE ---


def rows() -> list[BaselineRow]:
    return [BaselineRow(*row) for row in BASELINE]


def parse_rows(source: str) -> list[tuple[str, str, str | None, str, str, str]]:
    """The ``BASELINE`` literal of a copy of this file (another commit's), read without importing
    it."""
    for node in ast.parse(source).body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == "BASELINE" and node.value is not None:
            return [tuple(r) for r in ast.literal_eval(node.value)]
    raise ValueError("no BASELINE assignment found")


def origin_bytes(rows_: list[tuple[str, str, str | None, str, str, str]]) -> bytes:
    """The sealed form: sorted rows, one JSON document, byte-stable."""
    ordered = sorted(rows_, key=lambda r: json.dumps(list(r)))
    return (json.dumps([list(r) for r in ordered], indent=1) + "\n").encode()


def origin_rows() -> list[tuple[str, str, str | None, str, str, str]]:
    return [tuple(r) for r in json.loads(ORIGIN_FILE.read_text())]


def origin_sha256() -> str:
    return hashlib.sha256(ORIGIN_FILE.read_bytes()).hexdigest()
