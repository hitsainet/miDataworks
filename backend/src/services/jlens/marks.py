"""A manifest split's ``jlens`` mark (feature 026, FR-026.4, FR-026.14; FTID I7; FTASKS 7.2).

``shipped_jlens`` is the only producer of a manifest's ``jlens``: the publish build
(``publishing/build_service.run_build``) and the export (``exports/export_service._run``) call it
once per split, beside ``wsp_partitions.shipped_wsp``; ``manifest_builder.rows_content`` copies it.
It returns the full mark: the declared part finalize stored on the split entry, plus the measured
parts (the overlap block, ``overlap.read``; the token check, phase 3; the independence warnings,
phase 5), validated with the contract model before it is returned. ``None`` for a split that is not
a J-Lens set.

The shipped file is counted: a fitting corpus whose shipped file does not hold exactly its declared
``n`` rows (a label projection that omitted rows) is refused ``jlens_set_unformable`` (409), never
shipped short (FR-026.12).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from ...core.errors import AppError
from ...models.version import Version
from ...schemas.dataset_version import JlensMark
from ..publishing import manifest_builder
from . import overlap as overlap_mod
from . import token_check as token_check_mod

_MARK = TypeAdapter(JlensMark)


def shipped_rows(path: Path) -> int:
    """Rows in a shipped split file: Parquet metadata, or one JSON object per line."""
    if path.suffix == ".parquet":
        return int(pq.ParquetFile(path).metadata.num_rows)
    with path.open("rb") as fh:
        return sum(1 for line in fh if line.strip())


def shipped_jlens(
    session: Session, version: Version, split_entry: Mapping[str, Any], path: Path
) -> dict[str, Any] | None:
    stored = split_entry.get("jlens")
    if not stored:
        return None
    mark: dict[str, Any] = dict(stored)
    # stored for this producer only, never shipped: the versions the declaration named
    against = [str(v) for v in mark.pop("overlap_with", [])]
    if mark["set_kind"] == "fit_corpus":
        rows = shipped_rows(path)
        if rows != int(mark["n"]):
            raise AppError(
                f"The fitting corpus declares {mark['n']} rows and its shipped file holds {rows}; "
                "it is never shipped short. Ship it without a label projection that omits rows.",
                code="jlens_set_unformable",
                status_code=409,
                details={
                    "problem": "shipped_row_count",
                    "split": str(split_entry["name"]),
                    "rows": rows,
                    "n": int(mark["n"]),
                },
            )
    mark["overlap"] = overlap_mod.read(session, version, against)
    if isinstance(mark["overlap"], dict):
        # 027 FR-027.14: ``method`` is added within v1 (``overlap.read`` states it from 027-P2;
        # a mark from before has none)
        mark["overlap"].setdefault("method", None)
    # the token check (12.3): the newest jlens_token_check report of this version
    mark["token_check"] = token_check_mod.block(session, version, str(mark["set_kind"]))
    # measured in a later phase: the independence warnings (17.x)
    mark.setdefault("independence_warnings", [])
    out: dict[str, Any] = _MARK.dump_python(_MARK.validate_python(mark), mode="json")
    if not manifest_builder.EMIT_CALIBRATION_V2 and isinstance(out.get("overlap"), dict):
        # 027 push 1: the key the model validated is not written (the build file stays as before)
        if out["overlap"].get("method") is not None:
            raise manifest_builder.PrematureCalibrationKeys(
                "an overlap method reached a mark while emission is off"
            )
        out["overlap"].pop("method", None)
    return out
