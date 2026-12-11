"""Recompute the UI/MCP parity baseline and re-seal it (ENH-014 PW0 Q-C1 (a), FR-16).

    python scripts/parity_baseline.py            # report: rows closed, gaps with no row
    python scripts/parity_baseline.py --write    # rewrite the rows, the sealed origin, the pins
    python scripts/parity_baseline.py --write --add 'POST /api/v1/x - ui PW2 PW0-R7'

Run from ``backend/`` with the backend test environment set (no database is opened). The rows
written are exactly the open gaps that no exemption covers. A row whose gap closed is dropped. A gap
with no row is REFUSED unless ``--add`` names it with its wave and a reconciled source
(``sweep miDataworks <n>`` or ``PW0-R<n>``): the baseline holds only what was open and reconciled,
never a new route parked to pass. The steps are in ``tests/support/parity/baseline.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("ENVIRONMENT", "test")

BASELINE_PY = BACKEND / "tests" / "support" / "parity" / "baseline.py"
GUARD_PY = BACKEND / "tests" / "unit" / "test_ui_mcp_parity_guard.py"
BEGIN = "# --- BEGIN BASELINE"
END = "# --- END BASELINE ---"


def _parse_add(text: str) -> tuple[str, str, str | None, str, str, str]:
    parts = text.split(" ", 5)
    if len(parts) != 6:
        raise SystemExit(f"--add needs 'METHOD PATH FIELD|- SIDE WAVE SOURCE', got {text!r}")
    method, path, field, side, wave, source = parts
    return (method, path, None if field == "-" else field, side, wave, source)


def render(rows: list[tuple[str, str, str | None, str, str, str]]) -> str:
    lines = ["BASELINE: tuple[tuple[str, str, str | None, str, str, str], ...] = ("]
    for r in rows:
        lines.append(f"    {r!r},")
    lines.append(")")
    return (
        "\n".join(lines)
        if rows
        else ("BASELINE: tuple[tuple[str, str, str | None, str, str, str], ...] = ()")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true", help="rewrite the baseline and its seal")
    parser.add_argument("--add", action="append", default=[], help="a reconciled new row")
    args = parser.parse_args(argv)

    from tests.support.parity import baseline as bl
    from tests.support.parity import compute
    from tests.support.parity.exemptions import EXEMPTIONS
    from tests.support.parity.records import BaselineRow, baseline_problems

    parity = compute.compute(list(EXEMPTIONS), [])
    blocking = [f for f in parity.findings if f.kind != "gap"]
    if blocking:
        print("The guard has findings a baseline cannot hold; fix them first:")
        for f in blocking:
            print("  " + f.line())
        return 2
    gaps = compute.open_gaps(parity, list(EXEMPTIONS))
    current = {tuple(r[:4]): tuple(r) for r in bl.BASELINE}
    added = {tuple(r[:4]): r for r in map(_parse_add, args.add)}
    for r in added.values():
        problems = baseline_problems(BaselineRow(*r))
        if problems:
            raise SystemExit("; ".join(problems))
    kept, new = [], []
    for key in gaps:
        if key in current:
            kept.append(current[key])
        elif key in added:
            kept.append(added[key])
        else:
            new.append(key)
    closed = sorted(set(current) - set(gaps), key=str)
    rows = sorted(kept, key=lambda r: (r[1], r[0], r[2] or "", r[3]))

    print(f"open gaps: {len(gaps)}; baseline rows now: {len(current)}; after: {len(rows)}")
    for key in closed:
        print(f"  closed (row dropped): {key}")
    for key in new:
        print(f"  NEW GAP with no row: {key}")
    if new:
        print(
            "Refusing: a new gap is a defect to fix, or a reconciled ruling to add with --add "
            "'METHOD PATH FIELD|- SIDE WAVE SOURCE'."
        )
        return 1
    if not args.write:
        return 0 if not closed and len(rows) == len(current) else 1

    text = BASELINE_PY.read_text()
    start = text.index(BEGIN)
    start = text.index("\n", start) + 1
    stop = text.index(END)
    BASELINE_PY.write_text(text[:start] + render(rows) + "\n" + text[stop:])
    # The repository's own formatter (test_code_quality runs it), so a re-seal is never unformatted.
    formatted = subprocess.run(  # noqa: S603
        ["ruff", "format", str(BASELINE_PY)],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if formatted.returncode != 0:
        print(f"warning: ruff format failed on {BASELINE_PY}: {formatted.stderr.strip()}")
    data = bl.origin_bytes(rows)
    bl.ORIGIN_FILE.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    guard = GUARD_PY.read_text()
    guard, n1 = re.subn(
        r'^ORIGIN_SHA256 = "[0-9a-f]*"$', f'ORIGIN_SHA256 = "{digest}"', guard, flags=re.M
    )
    guard, n2 = re.subn(r"^ORIGIN_ROWS = \d+$", f"ORIGIN_ROWS = {len(rows)}", guard, flags=re.M)
    if (n1, n2) != (1, 1):
        raise SystemExit(f"{GUARD_PY} has no single ORIGIN_SHA256/ORIGIN_ROWS line to re-seal")
    GUARD_PY.write_text(guard)
    print(f"sealed {len(rows)} rows, sha256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
