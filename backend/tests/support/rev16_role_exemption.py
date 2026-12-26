"""The one grandfathered ROLE-SET-WIDENING: answers contract revision 16.

rev 16 introduced the role code-set marker and its first widening together under the one-sided rule
(operator decision 2026-12-13); every later revision is held to the both-sides rule.

The exemption is keyed to the (15, 16) step: it applies to a comparison only when that comparison
crosses the step from revision 15 to 16 (the predecessor walk's (15, 16) pair, or revision 2 against
16 or later, which contains it), and only to an ``enum widened`` row on the two role enums rev 16
marked. A (16, 17) pair, or any pair that does not cross 15 -> 16, gets no exemption.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

EXEMPT_STEP = (15, 16)
EXEMPT_PATHS = frozenset(
    {
        "$defs.WspMarkOut.properties.role.enum",
        "$defs.WspPartitionOut.properties.role.enum",
    }
)


def crosses_exempt_step(before_revision: int, after_revision: int) -> bool:
    return before_revision <= EXEMPT_STEP[0] and after_revision >= EXEMPT_STEP[1]


def without_rev16_exemption(
    breaking: Iterable[Any], before_revision: int, after_revision: int
) -> list[Any]:
    """``breaking`` less the rows rev 16's exemption covers for this (before, after) comparison."""
    rows = list(breaking)
    if not crosses_exempt_step(before_revision, after_revision):
        return rows
    return [c for c in rows if not (c.path in EXEMPT_PATHS and c.row == "enum widened")]
