"""Coverage of the cases file, derived from the CONTRACT, not a list in a test (FR-018.12).

Every reason in the contract's ``reasons``, every module in ``stdlib_allowed``, every floor limit and
every hostile class number 1 – 19 must have at least one vector in the cases file. An empty contract
list is itself a finding (``missing_coverage`` returns it as uncovered, so the test fails closed).

**Escape forms (ENH-006 D48; operator CS-0.3, 2026-11-29).** The hostile ESCAPE-form vectors (a guest
reaching a socket, files, the environment, a process or the real clock and random source past the
prelude; classes 1, 2, 3, 4, 9) and the guest-source forms that replay or reorder a phase marker or
forge an extra reply line (classes 17, 18, 19) were the operator's open item until 2026-11-29. They
are in the cases file now, so :data:`PENDING_HOSTILE_CLASSES` is EMPTY and every class 1 – 19 needs a
vector. The set is kept, empty, so a class can only be deferred again by naming it here; naming a
class that has a vector is itself red (``test_runner_coverage.py``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

#: Hostile classes whose vectors are deferred (see the module docstring). Empty since CS-0.3.
PENDING_HOSTILE_CLASSES: frozenset[int] = frozenset()

#: Reasons a guest-source vector cannot produce, so they have no cases-file vector by design:
#: ``rule_worker_unavailable`` is a host/deployment fault (lane full, bundle mismatch, switch off;
#: proven by backend integration tests, S2/S3) and ``rule_not_approved`` is emitted where the
#: database is, never by the runner. Both are excluded from the cases-file reason coverage.
REASONS_WITHOUT_VECTOR: frozenset[str] = frozenset({"rule_worker_unavailable", "rule_not_approved"})


def _reasons(cases: Mapping[str, Any]) -> set[str]:
    seen: set[str] = set()
    for section in ("conformance", "hostile", "limits"):
        for case in cases.get(section, []):
            expect = case.get("expect", {})
            if "reason" in expect:
                seen.add(expect["reason"])
    return seen


def _modules(cases: Mapping[str, Any]) -> set[str]:
    return {c["module"] for c in cases.get("imports", []) if "module" in c}


def _limits(cases: Mapping[str, Any]) -> set[str]:
    return {c["limit"] for c in cases.get("limits", []) if "limit" in c}


def _hostile(cases: Mapping[str, Any]) -> set[int]:
    return {c["number"] for c in cases.get("hostile", []) if "number" in c}


def missing_coverage(contract: Mapping[str, Any], cases: Mapping[str, Any]) -> dict[str, list[Any]]:
    """What the contract requires but the cases file does not cover. Empty dict == full coverage.

    ``hostile`` lists only the classes neither present nor in ``PENDING_HOSTILE_CLASSES``; a pending
    class with a vector is fine, a non-pending class without one is a gap.
    """
    reasons: Sequence[str] = contract.get("reasons", [])
    modules: Sequence[str] = contract.get("stdlib_allowed", [])
    floor: Mapping[str, Any] = contract.get("limits_floor", {})
    hostile_numbers = [h["number"] for h in contract.get("hostile_classes", [])]

    present_reasons, present_modules = _reasons(cases), _modules(cases)
    present_limits, present_hostile = _limits(cases), _hostile(cases)
    out: dict[str, list[Any]] = {
        "reasons": sorted(
            r for r in reasons if r not in present_reasons and r not in REASONS_WITHOUT_VECTOR
        ),
        "modules": sorted(m for m in modules if m not in present_modules),
        "limits": sorted(k for k in floor if k not in present_limits),
        "hostile": sorted(
            n
            for n in hostile_numbers
            if n not in present_hostile and n not in PENDING_HOSTILE_CLASSES
        ),
    }
    # Fail closed: an empty required list means nothing was covered.
    if not reasons:
        out["reasons"] = ["<contract has no reasons>"]
    if not hostile_numbers:
        out["hostile"] = ["<contract has no hostile classes>"]
    return {key: value for key, value in out.items() if value}
