"""The J-Lens caveats of a manifest (feature 026, FR-026.20; FTID I7; FTASKS 7.3).

``jlens_caveats(session, version)`` is called at the four manifest sites (the publish, the draft,
the export, the reward bundle). A version that declares no J-Lens set gets none. A J-Lens set gets
``jlens_overlap_not_checked`` (amber) when no current report pairs it with the evaluation versions
its declaration names, or it names none; ``jlens_overlap_found`` (amber, counts per kind and the
report ids) when the check found overlap. Overlap is stated, never refused (D36). Caveats name
counts and ids, never row text. ``jlens_lens_ungated`` arrives with the annotation labels (18.2).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ...models.version import Version
from . import overlap as overlap_mod


def _declared(version: Version) -> list[dict[str, Any]]:
    return [dict(s["jlens"]) for s in version.splits or [] if s.get("jlens")]


def jlens_caveats(session: Session, version: Version) -> list[dict[str, Any]]:
    from .annotation import ungated_caveat

    # FR-026.35 (M-24): amber when a labels set's rows passed their gate by override.
    return _overlap_caveats(session, version) + ungated_caveat(version)


def _overlap_caveats(session: Session, version: Version) -> list[dict[str, Any]]:
    marks = _declared(version)
    if not marks:
        return []
    against = [str(v) for v in marks[0].get("overlap_with", [])]
    block = overlap_mod.read(session, version, against)
    if block is None or block["state"] == "not_checked":
        return [
            {
                "code": "jlens_overlap_not_checked",
                "severity": "amber",
                "message": (
                    "This J-Lens set was not checked for overlap with the evaluation sets it is "
                    "meant for"
                    + (
                        ": no current report pairs it with them."
                        if against
                        else ": its declaration names none."
                    )
                ),
                "detail": {"against": against},
            }
        ]
    counts = block["counts"] or {}
    if any(int(counts.get(k, 0)) for k in ("exact", "near", "containment")):
        return [
            {
                "code": "jlens_overlap_found",
                "severity": "amber",
                "message": (
                    f"Rows of this J-Lens set overlap the evaluation sets it is meant for "
                    f"({counts['exact']} exact, {counts['near']} near, "
                    f"{counts['containment']} contained). Run the decontaminate step to drop them."
                ),
                "detail": {
                    "against": against,
                    "counts": dict(counts),
                    "report_ids": list(block["report_ids"]),
                },
            }
        ]
    return []
