"""A probe's head architecture, and the filter every combined list of probes takes (ENH-019 addition,
operator request 2026-12-29: "All" by default, "Linear", "Non-linear", then each type seen).

miServer's ``GET /api/probes`` rows and miWorkbench's probe-monitor rows carry a top-level
``architecture`` (``linear``, ``mlp``, ``barrier_mlp``, later types) once their siblings serve it.
miDataworks stays standalone-first: an older sibling sends no ``architecture``, and that reads as
**unknown**, never as a guessed ``linear``. Filtering happens here, after the read, so an older sibling
that ignores an ``architecture`` query parameter still filters correctly.

Filter values: ``all`` (default), ``linear``, ``nonlinear`` (any KNOWN architecture other than
``linear``; unknown is not non-linear), ``unknown`` (no architecture stated), or one architecture name
(the known ones, plus any the list itself carries). Anything else is refused, listing the accepted
values.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from ..core.errors import UnprocessableError

LINEAR = "linear"
UNKNOWN = "unknown"
ALL = "all"
NONLINEAR = "nonlinear"
#: The architectures the suite names today (miWorkbench ``probe_architectures``: 070 added
#: ``barrier_mlp``). A type outside this list is still accepted when a row carries it.
KNOWN = ("linear", "mlp", "barrier_mlp")
GROUPS = (ALL, LINEAR, NONLINEAR, UNKNOWN)
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
FILTER_DESCRIPTION = (
    "Probe head type: all (default), linear, nonlinear (any known type but linear), unknown (the "
    "sibling did not say), or one type such as mlp or barrier_mlp."
)


def normalise(value: Any) -> str | None:
    """A stated architecture name, or None when the value states none (absent, null, not a name).
    A dict (a definition's ``architecture`` block) is read by its ``type``."""
    if isinstance(value, Mapping):
        value = value.get("type")
    if not isinstance(value, str):
        return None
    name = value.strip().lower()
    return name if _NAME.match(name) and name != UNKNOWN else None


def matches(architecture: str | None, wanted: str) -> bool:
    if wanted == ALL:
        return True
    if wanted == UNKNOWN:
        return architecture is None
    if wanted == NONLINEAR:
        return architecture is not None and architecture != LINEAR
    return architecture == wanted


def counts(architectures: Iterable[str | None]) -> dict[str, int]:
    """How many rows have each architecture (``unknown`` for none stated), over the UNFILTERED list,
    so a caller sees which filter values would return rows."""
    return dict(sorted(Counter(a or UNKNOWN for a in architectures).items()))


def accepted(seen: Iterable[str | None]) -> list[str]:
    extra = sorted({a for a in seen if a is not None} - set(KNOWN))
    return [*GROUPS, *[k for k in KNOWN if k != LINEAR], *extra]


def check(wanted: str | None, seen: Iterable[str | None]) -> str:
    """The filter value to apply (``all`` when none was given), or the refusal listing the values a
    caller may send."""
    value = (wanted or ALL).strip().lower()
    seen = list(seen)
    if value in accepted(seen):
        return value
    raise UnprocessableError(
        f"There is no probe architecture filter {wanted!r}.",
        code="unknown_architecture_filter",
        details={"unknown": wanted, "accepted": accepted(seen)},
    )
