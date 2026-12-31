"""The control vocabulary as data (feature 026, FR-026.30; PD-026-5; FTASKS 15.2).

A control vocabulary is the explicit set of control strings a watchlist's scoring block carries to
miServer: one string per row, column ``token``, one split ``control``, for one model. It comes from
one of three places, exactly one per request:

- ``strings``: a typed list;
- ``source_id``: an uploaded source with a ``token`` column (every split read);
- ``watchlist``: a miWorkbench watchlist document, validated against the vendored
  ``mistudio.jspace-watchlist/v1`` before ``concepts[].token`` is read (``watchlist.validate``).

The strings are checked here (none empty, none repeated: ``jlens_set_unformable``) and again at
finalize over the written split. A typed list or a watchlist becomes an upload-kind source holding
exactly those strings, identified by their content (the same strings are the same source). The
recipe is ``jlens_single_split`` of every row into ``control`` plus the ``control_vocabulary`` declaration;
it is saved idempotently by hash and its build requested with every check ``POST /versions`` makes.
The token check (FR-026.23) runs on the built version through ``POST /jlens/sets/{id}/token-check``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ...core.canonical_json import canonical_sha256
from ...core.errors import AppError
from ...core.storage import resolve_under_data_dir
from ...models.source import Source
from ...models.source_enums import LicenceOrigin, SourceKind
from ..sources import detection
from . import watchlist as watchlist_mod

COLUMN = "token"
SPLIT = "control"
MAX_KEYS = 20


def check_strings(strings: list[str]) -> list[str]:
    """Refuse an empty list, an empty string or a repeated one; answer the list unchanged."""
    if not strings:
        raise AppError(
            "A control vocabulary holds at least one string.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "control_empty"},
        )
    empty = [i for i, s in enumerate(strings) if not str(s).strip()]
    if empty:
        raise AppError(
            "Every string of a control vocabulary is non-empty.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "control_string_empty", "positions": empty[:MAX_KEYS]},
        )
    seen: set[str] = set()
    repeated: list[str] = []
    for s in strings:
        if s in seen:
            repeated.append(s)
        seen.add(s)
    if repeated:
        raise AppError(
            f"{len(repeated)} string(s) repeat; each control string appears once.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "control_repeated", "count": len(repeated)},
        )
    return strings


def strings_from(req: Any) -> list[str] | None:
    """The typed or watchlist strings (``None`` for the upload path)."""
    given = [req.strings is not None, req.source_id is not None, req.watchlist is not None]
    if sum(given) != 1:
        raise AppError(
            "Give exactly one of strings, source_id or watchlist.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "control_source", "given": sum(given)},
        )
    if req.strings is not None:
        return check_strings(list(req.strings))
    if req.watchlist is not None:
        return check_strings(watchlist_mod.tokens(watchlist_mod.validate(req.watchlist)))
    return None


def source_for(session: Session, strings: list[str], started_by: str, origin: str) -> str:
    """The upload-kind source holding exactly ``strings`` (created once per content)."""
    from ..sources import source_service
    from ..sources.source_service import create_importing

    digest = canonical_sha256(["midataworks.control-vocabulary/v1", strings])
    created = create_importing(
        session,
        fields={
            "kind": SourceKind.UPLOAD,
            "display_name": f"control vocabulary ({len(strings)} strings)",
            "content_hash": digest,
            "parse_options": None,
            "licence_raw": None,
            "licence_display": "not stated",
            "licence_origin": LicenceOrigin.NONE.value,
            "library_versions": {"pyarrow": pa.__version__},
            "created_by": started_by,
            "created_by_origin": origin,
        },
        identity={"kind": SourceKind.UPLOAD, "content_hash": digest},
    )
    source = created.source
    if created.existing:
        return str(source.id)
    relative = f"sources/{source.id}/{SPLIT}.parquet"
    path = resolve_under_data_dir(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({COLUMN: pa.array(strings, pa.string())}), path)
    raw = path.read_bytes()
    from ..identity import bytes_sha256

    sha = bytes_sha256(raw)
    source_service.commit_ready(
        session,
        session.get(Source, source.id) or source,
        [
            {
                "split": SPLIT,
                "path": relative,
                "rows": len(strings),
                "bytes": len(raw),
                "sha256": sha,
                "columns": [{"name": COLUMN, "type": "string"}],
                "original_name": None,
                "original_sha256": None,
                "original_bytes": None,
            }
        ],
        detection.declared([COLUMN], "A J-Lens control vocabulary: one string per row."),
    )
    return str(source.id)


def recipe_body(model_id: str) -> dict[str, Any]:
    return {
        "format": "dw.recipe/v1",
        "steps": [
            {"operator": "jlens_single_split", "version": "1.0.0", "params": {"split": SPLIT}}
        ],
        "jlens": {"set_kind": "control_vocabulary", "model_id": model_id, "params": {}},
    }


async def build(db: Any, req: Any, who: Any, actor: Any) -> dict[str, Any]:
    """Make the source (typed or watchlist), save the recipe and request the build."""
    from fastapi.concurrency import run_in_threadpool

    from ...core.database import sync_session_factory
    from ...schemas.versions import VersionBuildRequest
    from ..version_build_service import request_build
    from .fit_corpus import instantiate

    strings = strings_from(req)
    if strings is not None:

        def make() -> str:
            with sync_session_factory()() as session:
                return source_for(session, strings, who.who, who.origin)

        source_id = await run_in_threadpool(make)
    else:
        source_id = str(req.source_id)
    body = recipe_body(req.model_id)
    seed = SimpleNamespace(
        name=f"jlens-control-{req.model_id.replace('/', '-')}"[:80],
        description="J-Lens control vocabulary (feature 026): one split 'control', column token.",
    )
    recipe_id, revision_id = await instantiate(db, who, seed, body)
    outcome = await request_build(
        db,
        VersionBuildRequest(
            dataset_id=req.dataset_id,
            recipe_revision_id=revision_id,
            inputs=[{"kind": "source", "source_id": source_id}],
            seed=0,
        ),
        who,
        actor,
    )
    return {
        "model_id": req.model_id,
        "source_id": source_id,
        "strings": len(strings) if strings is not None else None,
        "recipe_id": recipe_id,
        "recipe_revision_id": revision_id,
        "build": outcome.kind,
        "job_id": outcome.job_id,
        "version_id": outcome.version_id,
    }


def finalize_marks(decl: Any, written: Any) -> dict[str, dict[str, Any]]:
    """Finalize (FR-026.30): one split ``control``; a string column ``token``; every value
    non-empty and unique. The mark counts the strings."""
    names = [name for name, _ in written]
    if names != [SPLIT]:
        raise AppError(
            "A control vocabulary has exactly one split, named 'control'.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "splits", "splits": names},
        )
    path = written[0][1]
    if COLUMN not in pq.read_schema(path).names:
        raise AppError(
            "A control vocabulary ships its strings in a column named 'token'.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "token_column"},
        )
    values = list(pq.read_table(path, columns=[COLUMN]).column(COLUMN).to_pylist())
    if any(v is None for v in values):
        raise AppError(
            "Every string of a control vocabulary is non-empty.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "control_string_empty"},
        )
    check_strings([str(v) for v in values])
    return {
        SPLIT: {
            "set_kind": "control_vocabulary",
            "model_id": decl.model_id,
            "subject_model": decl.subject_model,
            "strings": len(values),
            "overlap_with": list(decl.overlap_with),
        }
    }
