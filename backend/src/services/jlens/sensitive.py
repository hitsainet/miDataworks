"""A fitting corpus never carries sensitive data (feature 026, FR-026.13; FTID I8; PD-026-12).

A lens fitted on session data would carry that data into every readout, so the refusal is made at
five points, each before anything leaves or is written: request_build (the inputs), finalize (the
inputs again; a lineage can turn sensitive between the two), the publish checks (before any Hub
write), the export start and the send route. Each caller is pinned by an AST call count.

The refusal names version and source ids and the point it was made at; never row text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from ...core.errors import AppError

CODE = "jlens_sensitive_fit_corpus"
WHEN = ("request_build", "finalize", "publish", "export", "send")


def declared_kind(session: Session, version: Any) -> str | None:
    """The ``set_kind`` the version's recipe declared, or ``None``."""
    import json

    from ...models.recipe import RecipeBody

    digest = getattr(version, "recipe_hash", None)
    if digest is None:  # a version with no stored recipe body declares nothing
        return None
    row = session.get(RecipeBody, digest)
    if row is None:
        return None
    jlens = json.loads(row.canonical).get("jlens")
    return jlens.get("set_kind") if isinstance(jlens, dict) else None


def refuse_sensitive_fit_corpus(
    session: Session,
    when: str,
    *,
    version: Any = None,
    inputs: Sequence[Mapping[str, Any]] | None = None,
    bindings: Sequence[Mapping[str, Any]] = (),
) -> None:
    """Raise ``jlens_sensitive_fit_corpus`` (409) when a fitting corpus is or would be sensitive.

    With ``version``: a built version whose recipe declared ``fit_corpus`` and whose live
    sensitivity (``sensitivity.effective``) is ``sensitive``. With ``inputs``: a build about to be
    made from them (the caller has already established that the recipe declares ``fit_corpus``)."""
    from .. import sensitivity

    if when not in WHEN:
        raise ValueError(f"unknown refusal point {when!r}")
    flagged: list[dict[str, Any]] = []
    if version is not None:
        if declared_kind(session, version) != "fit_corpus":
            return
        value, basis = sensitivity.effective(session, version)
        if value == "sensitive":
            flagged.append(
                {
                    "kind": "version",
                    "version_id": str(version.id),
                    "raised_by": [
                        {k: v for k, v in r.items() if k in ("kind", "source_id", "via")}
                        for r in basis.get("raised_by", [])
                    ],
                }
            )
    if inputs is not None:
        for c in sensitivity.contributions(session, inputs, bindings):
            if c["sensitivity"] == "sensitive":
                flagged.append({k: v for k, v in c.items() if k != "sensitivity"})
    if flagged:
        raise AppError(
            "A J-Lens fitting corpus cannot hold sensitive data: a lens fitted on it would carry "
            "that data into every readout. Build it from data that is not sensitive.",
            code=CODE,
            status_code=409,
            details={"when": when, "sensitive": flagged},
        )
