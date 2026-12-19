"""The J-Lens checks at finalize (feature 026, FR-026.12, FR-026.14; FTID I6; PD-026-21).

``check`` runs after the WSP checks and before the sensitivity floor, over the WRITTEN split files,
so nothing is renamed or committed when it refuses. It re-runs the declaration's request-time
checks (``declaration.check_request``, which refuses a sensitive fitting corpus again: a lineage
can turn sensitive between request and finalize), then the per-kind checks, and returns the
declared part of each split's mark, stored on the split entry as ``jlens`` (as 021 stores ``wsp``).
``marks.shipped_jlens`` adds the measured parts at each manifest site.

A fitting corpus (FR-026.12) is exactly what miWorkbench's sampler will read, uncut: one split
``fit``, not held out; a content column ``text``; at least ``JLENS_FIT_MIN_ROWS`` rows (checked
first, R7) and exactly the declared ``n`` (``sample`` keeps a short input whole, so a short corpus
is caught here and never shipped short); every row equal to its own ``strip()`` and inside
``[min_chars, max_chars]`` in code points (``pc.utf8_length``); concept rows at most
``concept_share_cap`` of the rows (FR-026.14). Refusals name counts and at most 20 row keys, never
row text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ...core.errors import AppError
from .declaration import check_request
from .fit_corpus import JLENS_FIT_MIN_ROWS

TEXT = "text"
MAX_KEYS = 20


def _unformable(problem: str, message: str, **details: Any) -> AppError:
    return AppError(
        message,
        code="jlens_set_unformable",
        status_code=422,
        details={"problem": problem, **details},
    )


def _keys(table: pa.Table, mask: Sequence[bool]) -> list[str]:
    keys = table.column("_dw_row_key").to_pylist() if "_dw_row_key" in table.schema.names else []
    return [str(k) for k, bad in zip(keys, mask, strict=False) if bad][:MAX_KEYS]


def _fit_corpus(
    decl: Any,
    written: Sequence[tuple[str, Path]],
    split_roles: Mapping[str, Any],
    roles: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    p = decl.params
    names = [name for name, _ in written]
    if names != ["fit"]:
        raise _unformable(
            "splits", "A fitting corpus has exactly one split, named 'fit'.", splits=names
        )
    if bool(split_roles.get("fit", {}).get("held_out", False)):
        raise _unformable("fit_held_out", "The 'fit' split of a fitting corpus is not held out.")
    path = written[0][1]
    schema = pq.read_schema(path)
    if (
        TEXT not in schema.names
        or roles.get(TEXT) != "content"
        or not (
            pa.types.is_string(schema.field(TEXT).type)
            or pa.types.is_large_string(schema.field(TEXT).type)
        )
    ):
        raise _unformable(
            "text_column",
            "A fitting corpus ships its rows in a content column named 'text' of string type.",
            columns=[c for c in schema.names if not c.startswith("_dw_")],
            role=roles.get(TEXT),
        )
    wanted = [c for c in (TEXT, "_dw_row_key", "origin") if c in schema.names]
    table = pq.read_table(path, columns=wanted)
    rows = table.num_rows
    if rows < JLENS_FIT_MIN_ROWS:
        raise AppError(
            f"A fitting corpus needs at least {JLENS_FIT_MIN_ROWS} rows; this build has {rows} "
            "after its filters.",
            code="jlens_fit_corpus_too_small",
            status_code=422,
            details={"rows": rows, "floor": JLENS_FIT_MIN_ROWS},
        )
    if rows != p.n:
        raise _unformable(
            "row_count",
            f"The fitting corpus declares {p.n} rows and the build has {rows}; it is never "
            "shipped short or long.",
            rows=rows,
            n=p.n,
        )
    text = table.column(TEXT)
    nulls = pc.is_null(text).to_pylist()
    if any(nulls):
        raise _unformable(
            "null_text",
            "Every row of a fitting corpus has text.",
            count=sum(nulls),
            row_keys=_keys(table, nulls),
        )
    values = text.to_pylist()
    unstripped = [v != v.strip() for v in values]
    if any(unstripped):
        raise _unformable(
            "not_stripped",
            "Every row of a fitting corpus equals its own strip().",
            count=sum(unstripped),
            row_keys=_keys(table, unstripped),
        )
    lengths = pc.utf8_length(text).to_pylist()
    outside = [n < p.min_chars or n > p.max_chars for n in lengths]
    if any(outside):
        raise _unformable(
            "length_out_of_band",
            f"Every row of a fitting corpus is {p.min_chars} to {p.max_chars} characters long.",
            count=sum(outside),
            min_chars=p.min_chars,
            max_chars=p.max_chars,
            row_keys=_keys(table, outside),
        )
    origins = table.column("origin").to_pylist() if "origin" in table.schema.names else []
    concept = sum(1 for o in origins if o == "concept")
    if concept > p.concept_share_cap * rows:
        raise AppError(
            f"{concept} of {rows} rows are concept rows, above the declared share "
            f"{p.concept_share_cap}.",
            code="jlens_concept_share_exceeded",
            status_code=422,
            details={"concept": concept, "rows": rows, "cap": p.concept_share_cap},
        )
    mark = {
        "set_kind": "fit_corpus",
        "model_id": decl.model_id,
        "subject_model": decl.subject_model,
        "n": p.n,
        "min_chars": p.min_chars,
        "max_chars": p.max_chars,
        "seed": p.seed,
        "unit": "characters",
        "origin_counts": {"baseline": rows - concept, "concept": concept},
        "concept_share_cap": p.concept_share_cap,
        # D32 (FR-026.14): the baseline-only corpus is the reference
        "reference": concept == 0,
        "band_basis": p.band_basis.model_dump(mode="json"),
        # read by ``marks.shipped_jlens`` for the overlap block, popped before it ships
        "overlap_with": list(decl.overlap_with),
    }
    return {"fit": mark}


PAIR_COLUMNS = ("pair_id", "pair_role", "concept", "answer")


def _minimal_pairs(decl: Any, written: Sequence[tuple[str, Path]]) -> dict[str, dict[str, Any]]:
    """FR-026.21, .22 (FTASKS 11.4): every split holds whole pairs, one row ``a`` and one ``b``
    each, with its concept and answer; no pair straddles two splits
    (``jlens_pair_split_straddles``, control M-17). The mark counts this split's pairs."""
    p = decl.params
    where: dict[str, str] = {}
    straddling: list[str] = []
    marks: dict[str, dict[str, Any]] = {}
    for name, path in written:
        schema = pq.read_schema(path)
        missing = [c for c in PAIR_COLUMNS if c not in schema.names]
        if missing:
            raise _unformable(
                "pair_columns",
                "A minimal-pairs set ships pair_id, pair_role, concept and answer on every row.",
                split=name,
                missing=missing,
            )
        table = pq.read_table(path, columns=["pair_id", "pair_role"])
        roles: dict[str, list[str]] = {}
        for pid, role in zip(
            table.column("pair_id").to_pylist(), table.column("pair_role").to_pylist(), strict=True
        ):
            roles.setdefault(str(pid), []).append(str(role))
        for pid in roles:
            if pid in where and where[pid] != name:
                straddling.append(pid)
            where.setdefault(pid, name)
        broken = [pid for pid, r in roles.items() if sorted(r) != ["a", "b"]]
        if broken:
            raise _unformable(
                "pair_incomplete",
                "Every pair of a minimal-pairs set is one row 'a' and one row 'b' in one split.",
                split=name,
                count=len(broken),
                pair_ids=broken[:MAX_KEYS],
            )
        marks[name] = {
            "set_kind": "minimal_pairs",
            "model_id": decl.model_id,
            "subject_model": decl.subject_model,
            "uses": list(p.uses),
            "latent": p.latent,
            "pairs": len(roles),
            "split_role": p.split_roles.get(name, "all"),
            "overlap_with": list(decl.overlap_with),
        }
    if straddling:
        raise AppError(
            f"{len(straddling)} pair(s) have rows in two splits; both rows of a pair belong to one "
            "split. Split on pair_id as the group column.",
            code="jlens_pair_split_straddles",
            status_code=422,
            details={"count": len(straddling), "pair_ids": sorted(set(straddling))[:MAX_KEYS]},
        )
    return marks


def _replication_eval(
    session: Session,
    decl: Any,
    written: Sequence[tuple[str, Path]],
    inputs: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """FR-026.18 (D31, D52; PD-026-6): a replication evaluation set is imported, not built; a
    declaration-only recipe marks every split it writes. The source it came from is named when the
    build read exactly one source (its repository and pinned revision), else ``None``."""
    from ...models.source import Source

    sources = [str(i["source_id"]) for i in inputs if i.get("kind") == "source"]
    source = session.get(Source, sources[0]) if len(sources) == 1 else None
    mark = {
        "set_kind": "replication_eval",
        "model_id": decl.model_id,
        "subject_model": decl.subject_model,
        "eval_set": decl.params.eval_set,
        "source_repo_id": source.repo_id if source is not None else None,
        "source_revision": (
            (source.resolved_commit or source.content_hash) if source is not None else None
        ),
        "overlap_with": list(decl.overlap_with),
    }
    return {name: dict(mark) for name, _ in written}


def check(
    session: Session,
    recipe_body: Mapping[str, Any],
    written: Sequence[tuple[str, Path]],
    split_roles: Mapping[str, Any],
    roles: Mapping[str, str],
    inputs: Sequence[Mapping[str, Any]],
    bindings: Sequence[Mapping[str, Any]] = (),
) -> dict[str, dict[str, Any]]:
    """``{split name: declared mark}``; empty when the recipe declares no J-Lens set."""
    decl = check_request(session, recipe_body, inputs, bindings, when="finalize")
    if decl is None:
        return {}
    if decl.set_kind == "fit_corpus":
        return _fit_corpus(decl, written, split_roles, roles)
    if decl.set_kind == "replication_eval":
        return _replication_eval(session, decl, written, inputs)
    if decl.set_kind == "minimal_pairs":
        return _minimal_pairs(decl, written)
    if decl.set_kind == "watchlist_calibration":
        from .calibration import finalize_marks

        return finalize_marks(session, decl, written)
    if decl.set_kind == "control_vocabulary":
        from .control_vocabulary import finalize_marks as control_marks

        return control_marks(decl, written)
    if decl.set_kind == "annotation_features":
        from .annotation import finalize_features

        return finalize_features(decl, written)
    if decl.set_kind == "annotation_labels":
        from .annotation import finalize_labels

        return finalize_labels(session, decl, written)
    return {}
