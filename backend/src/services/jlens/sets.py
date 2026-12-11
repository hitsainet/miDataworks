"""J-Lens sets on the shelf, and the optional send to miWorkbench (feature 026, FR-026.16,
FR-026.37; FTDD §5.1; FTASKS 9.4).

A J-Lens set is a version whose split entries carry the declared mark finalize stored
(``finalize.check``). ``list_sets`` finds them with one JSONB containment query, filtered by model
and kind; ``get_set`` answers one set's marks, its overlap state (``overlap.read``, never refusing),
the caveats a publish would carry now (``caveats.jlens_caveats``) and ``next_steps``.

``send`` asks miWorkbench to download a PUBLISHED, non-sensitive fitting corpus at its publish
commit. Its order is fixed: miWorkbench configured (``mistudio_not_configured``), then the
sensitive refusal (``when="send"``, FTID I8, control M-31), then a published fitting corpus; only
then one call to miWorkbench.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from ...core.errors import AppError
from ...models.version import Version
from .. import sensitivity
from ..curation.api import require_version
from . import caveats as caveats_mod
from . import overlap as overlap_mod
from .sensitive import refuse_sensitive_fit_corpus

#: the stored-only key of a split's mark (popped before a mark ships)
_STORED_ONLY = ("overlap_with",)


def _marks(version: Version) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(s, dict(s["jlens"])) for s in version.splits or [] if s.get("jlens")]


def _not_a_set(version_id: str) -> AppError:
    return AppError(
        f"Version {version_id} is not a J-Lens set: none of its splits carries a J-Lens mark. "
        "Build one from a recipe that declares `jlens`.",
        code="jlens_set_not_found",
        status_code=404,
        details={"version_id": version_id},
    )


def _against(version: Version) -> list[str]:
    seen: dict[str, None] = {}
    for _, mark in _marks(version):
        for v in mark.get("overlap_with") or []:
            seen[str(v)] = None
    return list(seen)


def _summary(session: Session, version: Version) -> dict[str, Any]:
    marks = _marks(version)
    first = marks[0][1]
    return {
        "version_id": str(version.id),
        "dataset_id": str(version.dataset_id),
        "number": int(version.number),
        "state": str(version.state),
        "sensitivity": sensitivity.effective(session, version)[0],
        "set_kind": str(first["set_kind"]),
        "model_id": str(first["model_id"]),
        "splits": [str(s["name"]) for s, _ in marks],
        "created_at": version.created_at.isoformat() if version.created_at else None,
    }


def list_sets(
    session: Session, *, model_id: str | None = None, set_kind: str | None = None
) -> list[dict[str, Any]]:
    """Every version with a marked split, newest first; filtered on the mark's model and kind."""
    wanted: dict[str, Any] = {}
    if model_id is not None:
        wanted["model_id"] = model_id
    if set_kind is not None:
        wanted["set_kind"] = set_kind
    probe = [{"jlens": wanted}]
    rows = (
        session.execute(
            select(Version)
            .where(Version.splits.cast(JSONB).contains(probe))
            .order_by(Version.created_at.desc(), Version.id.desc())
        )
        .scalars()
        .all()
    )
    return [_summary(session, v) for v in rows]


def overlap_state(
    session: Session, version: Version, against: list[str] | None = None
) -> dict[str, Any] | None:
    """The overlap block for ``against`` (or the versions the declaration named)."""
    return overlap_mod.read(session, version, against if against else _against(version))


def _next_steps(
    session: Session, version: Version, block: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(next_steps, decontaminate_steps)``."""
    from ...models.recipe import RecipeRevision
    from ..curation.contamination_service import version_logical_digest

    if block is None:
        return [], []
    if block["state"] == "not_checked":
        return [
            {
                "tool": "dataworks_run_jlens_overlap",
                "args": {"fit_version_id": str(version.id), "eval_version_ids": block["against"]},
                "why": "The overlap check has no current report for every named evaluation "
                "version: run it.",
            }
        ], []
    counts = block["counts"] or {}
    if not any(int(counts.get(k, 0)) for k in ("exact", "near", "containment")):
        return [], []
    revision = session.get(RecipeRevision, version.recipe_revision_id)
    steps = [
        {
            "operator": "decontaminate",
            "version": "1.1.0",
            "params": {
                "benchmark_version_id": e,
                "benchmark_logical_digest": version_logical_digest(require_version(session, e)),
            },
        }
        for e in block["against"]
    ]
    return [
        {
            "tool": "dataworks_revise_recipe",
            "args": {"recipe_id": str(revision.recipe_id) if revision is not None else None},
            "why": "The fitting corpus overlaps its evaluation versions. Add the answer's "
            "decontaminate_steps (one per evaluation version, each pinned at the version's "
            "logical digest) to the recipe and build again. Overlap never refuses a publish; it "
            "is carried as the caveat jlens_overlap_found.",
        }
    ], steps


def get_set(session: Session, version_id: str) -> dict[str, Any]:
    from ..publishing import publish_service

    version = require_version(session, version_id)
    marks = _marks(version)
    if not marks:
        raise _not_a_set(version_id)
    block = overlap_state(session, version)
    pub = publish_service.latest_published(session, str(version.id))
    out = _summary(session, version)
    out.pop("created_at")
    out["splits"] = [
        {
            "name": str(s["name"]),
            "rows": int(s.get("rows", 0)),
            "mark": {k: v for k, v in m.items() if k not in _STORED_ONLY},
        }
        for s, m in marks
    ]
    out["overlap"] = block
    out["caveats"] = caveats_mod.jlens_caveats(session, version)
    out["published"] = (
        {"repo_id": str(pub.repo_id), "commit": pub.commit} if pub is not None else None
    )
    out["next_steps"], out["decontaminate_steps"] = _next_steps(session, version, block)
    return out


def send(
    session: Session,
    version_id: str,
    require_mistudio: Callable[[str], str],
    download: Callable[[str, str, str, str], tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    """FR-026.16: ask miWorkbench to download a published, non-sensitive fitting corpus at its
    publish commit. ``require_mistudio`` answers the base URL or refuses; ``download`` makes the
    one call, ``(base_url, repo_id, split, commit) -> (body sent, miWorkbench's answer)`` (the
    revision is in the body only when miWorkbench serves it)."""
    from ..publishing import publish_service

    base_url = require_mistudio("Sending a J-Lens fitting corpus")
    version = require_version(session, version_id)
    refuse_sensitive_fit_corpus(session, "send", version=version)
    fits = [s for s, m in _marks(version) if m.get("set_kind") == "fit_corpus"]
    if not fits:
        raise AppError(
            f"Version {version.number} is not a J-Lens fitting corpus; only a fitting corpus is "
            "sent to miWorkbench (it fits the lens). Other sets are read from the Hub.",
            code="jlens_set_not_sendable",
            status_code=409,
            details={"version_id": str(version.id)},
        )
    pub = publish_service.latest_published(session, str(version.id))
    if pub is None or pub.commit is None:
        raise AppError(
            f"Version {version.number} is not published: miWorkbench downloads a fitting corpus "
            "from the Hugging Face Hub at its publish commit. Publish it first.",
            code="jlens_set_not_published",
            status_code=409,
            details={"version_id": str(version.id), "next": ["dataworks_publish_version"]},
        )
    body, answer = download(base_url, str(pub.repo_id), str(fits[0]["name"]), str(pub.commit))
    return {"version_id": str(version.id), "request": body, "mistudio": answer}
