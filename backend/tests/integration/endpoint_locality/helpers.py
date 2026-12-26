"""Shared pieces for the ENH-011 DW-2 tests: a version with a marking (versions are immutable, so
the marking is set when it is made), a session-data source, and the error body."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from src.core.canonical_json import canonical_json
from src.core.database import sync_session_factory
from tests.support import db_factories
from tests.support.labeling_fixtures import row_key


def session_source() -> str:
    """A source flagged as session data (021 P42: everything reaching it is sensitive)."""
    with sync_session_factory()() as db:
        src = db_factories.source(db, repo_id=f"org/session-{db_factories.uid()[:8]}")
        src.session_data = True
        src.session_data_basis = "operator"
        db.commit()
        return str(src.id)


def make_version(
    data_dir: Path,
    texts: Sequence[str],
    *,
    floor: str | None = None,
    sensitivity: str | None = None,
    sources: Sequence[str] = (),
    column: str = "text",
) -> str:
    """``labeling_fixtures.make_version`` with a marking: ``floor`` is ``visibility_floor``,
    ``sensitivity`` the 021 stored floor, ``sources`` the manifest's sources (a session-data one
    raises the effective value with nothing stored)."""
    version_id = db_factories.uid()
    relative = f"versions/{version_id}/train.parquet"
    path = data_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.table(
            {
                "_dw_row_key": [row_key(t) for t in texts],
                "_dw_occurrence": [0] * len(texts),
                "_dw_origin": ["source"] * len(texts),
                "_dw_split": ["train"] * len(texts),
                column: list(texts),
            }
        ),
        path,
    )
    manifest = canonical_json(
        {"format": "test", "n": version_id, "sources": [{"source_id": s} for s in sources]}
    )
    with sync_session_factory()() as db:
        db_factories.version(
            db,
            id=version_id,
            splits=[
                {
                    "name": "train",
                    "path": relative,
                    "rows": len(texts),
                    "held_out": False,
                    "bytes": path.stat().st_size,
                    "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "logical_digest": hashlib.sha256(b"locality-fixture").hexdigest(),
                }
            ],
            total_rows=len(texts),
            column_roles={column: "content"},
            visibility_floor=floor,
            sensitivity=sensitivity,
            sensitivity_basis=(
                {"floor": sensitivity, "declared": sensitivity, "raised_by": []}
                if sensitivity
                else None
            ),
            manifest=manifest,
            manifest_sha256=hashlib.sha256(manifest).hexdigest(),
        )
        db.commit()
    return version_id


def error_of(response: Any) -> dict[str, Any]:
    body = response.json()
    assert "error" in body, body
    return dict(body["error"])
