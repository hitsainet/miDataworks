"""The diversity report: figures, intervals, controls and a verdict (FTDD 007 section 6.6).

FR-007.38 – FR-007.43; P-17, P-18, P-01; T-36.

```
reference  ← nearest ancestor (002 lineage) with no generated row (P-17)
column     ← request, or by target (sft/kto: completion; grpo_prompt: prompt; dpo: chosen), else
             the first content column that holds text (never a number: ``idx``)
reference  ← no text in the column (a carrier plan's empty text column) is no reference at all
comparable ← same column present, same non-held-out split names       → else DIVERSITY_INCOMPARABLE
             at the request, before any job; a job the sweep queued records "not measured"
sample     ← ≤ DIVERSITY_SAMPLE_SIZE rows per side from non-held-out splits, seeded
distinct   ← distinct-1, distinct-2 (lex-v1), bootstrap 95% intervals
spread     ← embeddings role (005 resolve) → mean cosine distance to the centroid (T-36);
             unconfigured → not_measured (P-18); the two sides' SERVED embedding models must agree
clusters   ← 004's clustering of the reference (lexical basis, recorded) + assign_to_clusters
             (cluster coverage)
largest    ← method version 3 (proposed 2026-10-19): ONE lexical k-means on the distinct texts of
             both samples, every row labelled by its text (share_labels_for); version 2 read the
             reference's clustering, where a version's NEW rows are out-of-sample
falls      ← the WHOLE version interval past the reference's (P-17)
controls   ← negative: a collapsed reference sample MUST fall; positive (method version 2,
             decision 2026-10-19): over 8 random halves, no figure's halves may differ by more
             than its own intervals allow (chi-square bound at 0.001 per report)
verdict    ← invalid (a control failed) | falls | not_measured | holds
```

Deviation from FTDD 007 section 6.6 (recorded): ``falls`` is decided BEFORE ``not_measured``. A
measured fall on distinct-n is a fall whether or not embeddings were configured; ordering it
after would hide a narrowing behind an unconfigured endpoint. A falling verdict refuses nothing
(P-01): 008 shows the caveat ``diversity_falling``.

A sweep's job has no one to read a refusal, so sides that cannot be compared on column or splits
end in a report reading "not measured" with the reason, not a failed job (dry run, 2026-11-01: every
SSN pilot version failed, leaving D-10 no reason to give). A person's request is still refused at
the route (FR-007.42), and a different embedding model still fails the job: that one is a refusal
of figures already drawn.
"""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...clients.endpoint_errors import ModelNotResident
from ...core.canonical_json import canonical_sha256
from ...core.config import get_settings
from ...core.errors import AppError, ConflictError
from ...core.ids import new_id
from ...core.storage import embeddings_cache_dir, resolve_under_data_dir, staged_path
from ...models.dataset import Dataset
from ...models.enums import ColumnRole
from ...models.generation import DiversityReport
from ...models.version import Version
from .. import identity
from ..duck import TEXT_CONTENT, connect, files_param, holds_text, quote_ident, top_level_columns
from ..endpoint_data_guard import RowData, RowsOf
from . import diversity_metrics as dm

logger = logging.getLogger(__name__)

DEFAULT_COLUMN: dict[str, str] = {
    "sft": "completion",
    "kto": "completion",
    "grpo_prompt": "prompt",
    "dpo": "chosen",
}
EMBED_BATCH = 64

#: The report method's version, recorded in every report's ``method`` (and so in its hash).
#: 1 (until 2026-10-19): the positive control asked ONE split of the reference not to "fall";
#: a v1 report carries no ``method_version`` and reads as 1 (:func:`method_version_of`).
#: 2: the positive control is ``split_half_calibration_v2`` (FR-007.41, decision 2026-10-19).
#: The figures, their intervals and the negative control are unchanged from 1.
#: 3 (proposed 2026-10-19, APPROVED by the operator 2026-10-20): the largest-cluster share reads labels from a
#: clustering refitted on both samples' distinct texts (``union_distinct_refit_v1``,
#: :func:`share_labels_for`); the other figures, every interval and both controls are unchanged.
METHOD_VERSION = 3
POSITIVE_CONTROL_METHOD = "split_half_calibration_v2"
LARGEST_SHARE_METHOD = "union_distinct_refit_v1"
#: 027 FR-027.23: how distinct-n is computed (Li et al. arXiv 1510.03055 divide by tokens).
DISTINCT_N_METHOD = (
    "distinct n-grams / all n-grams (length-neutral; not the per-token form of arXiv 1510.03055)"
)


def method_version_of(method: dict[str, Any] | None) -> int:
    """A stored report's method version: 1 for reports written before the field existed."""
    return int((method or {}).get("method_version", 1))


class Incomparable(AppError):
    status_code = 409
    code = "DIVERSITY_INCOMPARABLE"


#: ``Incomparable`` reason: the version itself lacks the column, so nothing can be sampled at all.
COLUMN_MISSING = "column_missing_in_version"


# --- lineage and sides -----------------------------------------------------------------------


def _files(version: Version, splits: Sequence[str] | None = None) -> list[Any]:
    chosen = [s for s in version.splits if splits is None or s["name"] in set(splits)]
    return [resolve_under_data_dir(str(s["path"])) for s in chosen]


def has_generated_rows(version: Version) -> bool:
    files = _files(version)
    if not files:
        return False
    con = connect()
    try:
        columns = top_level_columns(con, files)
        if "_dw_origin" not in columns:
            return False
        row = con.execute(
            "SELECT count(*) FROM read_parquet(?) WHERE _dw_origin = 'generated'",
            [files_param(files)],
        ).fetchone()
        return bool(row and row[0])
    finally:
        con.close()


def reference_for(session: Session, version: Version) -> Version | None:
    """The nearest ancestor (parent chain) whose splits hold no generated row (P-17)."""
    current = version
    seen = {version.id}
    while current.parent_version_id is not None:
        parent = session.get(Version, current.parent_version_id)
        if parent is None or parent.id in seen:
            return None
        seen.add(parent.id)
        if not has_generated_rows(parent):
            return parent
        current = parent
    return None


def non_held_out(version: Version) -> list[str]:
    return sorted(str(s["name"]) for s in version.splits if not s["held_out"])


def _columns(version: Version) -> set[str]:
    files = _files(version)
    con = connect()
    try:
        return set(top_level_columns(con, files)) if files else set()
    finally:
        con.close()


def _not_text(version: Version) -> set[str]:
    """The version's columns whose type holds no text (:func:`~..duck.holds_text`)."""
    files = _files(version)
    if not files:
        return set()
    try:
        schema = pq.read_schema(files[0])
    except OSError as exc:
        raise ConflictError(
            f"The files of version {version.id} cannot be read ({type(exc).__name__}).",
            code="VERSION_NOT_USABLE",
        ) from None
    return {field.name for field in schema if not holds_text(field.type)}


def text_content(version: Version) -> list[str]:
    """The content columns that hold text, sorted: what a report may measure or cluster."""
    numbers = _not_text(version)
    return sorted(
        c for c, r in version.column_roles.items() if r == ColumnRole.CONTENT and c not in numbers
    )


def default_column(session: Session, version: Version) -> str:
    dataset = session.get(Dataset, version.dataset_id)
    assert dataset is not None
    column = DEFAULT_COLUMN.get(dataset.target_type)
    if column is None:
        content = text_content(version)
        if not content:
            raise ConflictError("The version has no text column to measure.", code="NO_COLUMN")
        column = content[0]
    return column


def incomparable_reasons(version_meta: dict[str, Any], reference_meta: dict[str, Any]) -> list[str]:
    """Why two sides cannot be compared (FR-007.42): column, splits, embedding identity, clusters."""
    reasons = []
    for key in ("column_present", "splits", "embedding_identity", "clustering"):
        if version_meta.get(key) != reference_meta.get(key):
            reasons.append(key)
    return reasons


def _holds_no_text(reference: Version, column: str) -> bool:
    """The column exists on the reference and no row of its non-held-out splits has text in it: a
    carrier plan, whose text column the carrier run fills. Nothing to compare with, whatever its
    splits, and comparing with it would fail both controls for "too few reference rows"."""
    files = _files(reference, non_held_out(reference))
    if not files:
        return False
    con = connect()
    try:
        columns = top_level_columns(con, files)
        if column not in columns:
            return False
        col = quote_ident(column, columns)
        sql = (
            f"SELECT count(*) FROM read_parquet(?) WHERE {col} IS NOT NULL "  # noqa: S608
            f"AND length(trim(CAST({col} AS VARCHAR))) > 0"
        )
        row = con.execute(sql, [files_param(files)]).fetchone()
        return not (row and row[0])
    finally:
        con.close()


def check_comparable(
    session: Session, version: Version, column: str
) -> tuple[Version | None, list[str]]:
    """The reference and the API-side comparability check (column and splits)."""
    if column in _not_text(version):
        raise ConflictError(
            f"{column!r} holds numbers, not text, so a diversity report cannot measure it. "
            "Choose a text column.",
            code="DIVERSITY_COLUMN_NOT_TEXT",
        )
    reference = reference_for(session, version)
    if reference is None or _holds_no_text(reference, column):
        return None, non_held_out(version)
    splits = non_held_out(version)
    reasons = incomparable_reasons(
        {"column_present": column in _columns(version), "splits": splits},
        {"column_present": column in _columns(reference), "splits": non_held_out(reference)},
    )
    if column not in _columns(version):
        reasons.append(COLUMN_MISSING)
    if reasons:
        raise Incomparable(
            f"Version and reference cannot be compared on {column!r}: {', '.join(reasons)} "
            "differ. Choose a column both have, from the same non-held-out splits.",
            details={"reasons": reasons, "reference_version_id": reference.id, "column": column},
        )
    return reference, splits


def sample_texts(
    version: Version, splits: Sequence[str], column: str, content: Sequence[str], n: int, seed: int
) -> tuple[list[str], list[str]]:
    """(texts of ``column``, cluster texts over the content columns) for a seeded sample."""
    files = _files(version, splits)
    con = connect()
    try:
        columns = top_level_columns(con, files)
        col = quote_ident(column, columns)
        present = [c for c in sorted(content) if c in columns]
        extra = "".join(f", {quote_ident(c, columns)}" for c in present)
        # A blank text is never sampled: an embeddings endpoint refuses an empty input (production
        # 2026-10-17: ``400 invalid_parameter: input[0] must not be empty`` failed every report of
        # a version holding one). Blank rows are counted by :func:`blank_rows` and recorded.
        sql = (
            f"SELECT {col} AS __text{extra} FROM read_parquet(?) "  # noqa: S608
            f"WHERE {col} IS NOT NULL AND length(trim(CAST({col} AS VARCHAR))) > 0 "
            f"USING SAMPLE reservoir({int(n)} ROWS) REPEATABLE ({int(seed)})"
        )
        rows = con.execute(sql, [files_param(files)]).fetchall()
    finally:
        con.close()
    texts = [str(r[0]) for r in rows]
    cluster_texts = ["\n".join("" if v is None else str(v) for v in r[1:]) for r in rows]
    return texts, cluster_texts


def blank_rows(version: Version, splits: Sequence[str], column: str) -> int:
    """Rows whose ``column`` is empty or whitespace only: excluded from the sample, recorded."""
    files = _files(version, splits)
    con = connect()
    try:
        col = quote_ident(column, top_level_columns(con, files))
        sql = (
            f"SELECT count(*) FROM read_parquet(?) WHERE {col} IS NOT NULL "  # noqa: S608
            f"AND length(trim(CAST({col} AS VARCHAR))) = 0"
        )
        row = con.execute(sql, [files_param(files)]).fetchone()
        return int(row[0]) if row else 0
    finally:
        con.close()


# --- embeddings ------------------------------------------------------------------------------


#: 017 FTASKS 17.8 (d), ADR-012: an embeddings request is model work, so it goes out as
#: ``scoring``, which sends ``X-miLLM-Load-Policy: refuse``. It went out as ``probe`` (no policy
#: header), and on 2026-10-30 03:36 UTC miServer unloaded the pilot's generator to load the
#: embeddings model with no approval. With ``refuse``, a model that is not loaded answers 409
#: ``model_not_resident`` and the report fails naming it; nothing is loaded or swapped.
EMBED_PURPOSE: Literal["scoring"] = "scoring"


@dataclass(frozen=True)
class Embedded:
    vectors: np.ndarray
    identity: dict[str, Any]


def embed(texts: Sequence[str], session: Session, *, data: RowData) -> Embedded | None:
    """Embeddings through 005's ``embeddings`` role, cached by (identity, text); None when the
    role is unconfigured (P-18). The identity records the SERVED model (``model`` of the reply).
    ``data`` is what the texts are rows of (ENH-011 DW-2: marked rows never reach an external
    embeddings endpoint; the report fails ``SENSITIVE_DATA_EXTERNAL_ENDPOINT``)."""
    from ...clients.endpoint_caller import EndpointCaller
    from ..endpoint_resolver import RoleUnconfigured, resolve

    blank = sum(1 for t in texts if not t.strip())
    if blank:  # the sampler excludes these; never send one (the endpoint answers 400)
        raise AppError(
            f"{blank} empty text(s) reached the embeddings call; an empty input is never sent.",
            code="EMBEDDINGS_EMPTY_INPUT",
            status_code=422,
            details={"empty": blank},
        )
    try:
        resolved = resolve("embeddings", session, data=data)
    except RoleUnconfigured:
        return None
    settings = get_settings()
    configured = {
        "role_model": resolved.model_id,
        "protocol": resolved.protocol,
        "base_url": resolved.base_url,
    }
    key = canonical_sha256(configured)
    cache = _load_cache(key)
    missing = sorted({t for t in texts if t not in cache})
    if missing:
        with EndpointCaller(
            resolved.base_url,
            resolved.api_key,
            key_origin=resolved.key_origin,
            timeout_s=settings.endpoint_http_timeout_seconds,
        ) as caller:
            for start in range(0, len(missing), EMBED_BATCH):
                batch = missing[start : start + EMBED_BATCH]
                try:
                    vectors, model = _embed_batch(caller, resolved, batch)
                except ModelNotResident as exc:
                    raise AppError(
                        f"The embeddings model {resolved.model_id} is not loaded in the model "
                        f"server ({exc.resident or 'nothing'} is). The diversity report never "
                        "asks the server to load or swap a model; load it there, or point the "
                        "embeddings role at the loaded model, then run the report again.",
                        code=MODEL_NOT_LOADED,
                        status_code=409,
                        details={"requested": resolved.model_id, "resident": exc.resident},
                    ) from None
                for text, vector in zip(batch, vectors, strict=True):
                    cache[text] = (vector, model)
        _store_cache(key, cache, missing)
    served = sorted({cache[t][1] for t in texts})
    if len(served) > 1:
        raise Incomparable(
            f"The embeddings endpoint served {served} within one report; the figures would mix "
            "two embedding spaces.",
            details={"reasons": ["embedding_identity"], "served": served},
        )
    matrix = np.asarray([cache[t][0] for t in texts], dtype=np.float64)
    identity_doc = {
        "role_model": resolved.model_id,
        "protocol": resolved.protocol,
        "served_model": served[0] if served else None,
        "pooling": "endpoint",
    }
    return Embedded(matrix, identity_doc)


def _embed_batch(caller: Any, resolved: Any, batch: list[str]) -> tuple[list[list[float]], str]:
    if resolved.protocol == "tei_embeddings":
        response = caller.call(
            "POST", "/embed", body={"inputs": batch}, purpose=EMBED_PURPOSE, openai=False
        )
        body = response.body
        if not isinstance(body, list):
            raise AppError(
                "TEI /embed did not return a list.", code="EMBEDDINGS_INVALID", status_code=502
            )
        return [list(map(float, v)) for v in body], resolved.model_id
    response = caller.call(
        "POST",
        "/v1/embeddings",
        body={"model": resolved.model_id, "input": batch},
        purpose=EMBED_PURPOSE,
        openai=True,
    )
    body = response.body if isinstance(response.body, dict) else {}
    data = sorted(body.get("data") or [], key=lambda d: int(d.get("index", 0)))
    if len(data) != len(batch):
        raise AppError(
            "The embeddings reply has the wrong length.", code="EMBEDDINGS_INVALID", status_code=502
        )
    return [list(map(float, d["embedding"])) for d in data], str(
        body.get("model") or resolved.model_id
    )


def _cache_dir(key: str) -> Any:
    return embeddings_cache_dir(key)


def _load_cache(key: str) -> dict[str, tuple[list[float], str]]:
    directory = _cache_dir(key)
    cache: dict[str, tuple[list[float], str]] = {}
    if not directory.is_dir():
        return cache
    for part in sorted(directory.glob("part-*.parquet")):
        table = pq.read_table(part)
        for text, vector, model in zip(
            table.column("text").to_pylist(),
            table.column("vector").to_pylist(),
            table.column("served_model").to_pylist(),
            strict=True,
        ):
            cache[str(text)] = (vector, str(model))
    return cache


def _store_cache(key: str, cache: dict[str, tuple[list[float], str]], new: Sequence[str]) -> None:
    directory = _cache_dir(key)
    directory.mkdir(parents=True, exist_ok=True)
    part = directory / f"part-{new_id('emb')}.parquet"
    table = pa.table(
        {
            "text": pa.array(list(new), pa.string()),
            "vector": pa.array([cache[t][0] for t in new], pa.list_(pa.float64())),
            "served_model": pa.array([cache[t][1] for t in new], pa.string()),
        }
    )
    with staged_path(part) as staged:
        pq.write_table(table, staged)


# --- clusters --------------------------------------------------------------------------------


def reference_clusters(
    reference: Version, seed: int, k: int, who: str
) -> tuple[str, dict[str, Any]]:
    """004's clustering report of the reference (computed inline when none is stored)."""
    from ..curation import report_service
    from ..curation.cluster_service import compute_clusters
    from ..curation.codes import ReportInput

    _, row = report_service.find_or_run_inline(
        "clusters",
        [ReportInput(str(reference.id))],
        {"k": int(k), "content_read": TEXT_CONTENT},
        seed,
        compute_clusters,
        started_by=who,
        origin="operator",
    )
    result = dict(row.result or {})
    return str(row.id), {
        "report_id": str(row.id),
        "method": result.get("method"),
        "basis": result.get("basis"),
        "k": result.get("k"),
        "vectoriser": result.get("vectoriser"),
    }


def share_labels_for(
    v_texts: Sequence[str], r_texts: Sequence[str], k: int, seed: int
) -> tuple[list[int], list[int], dict[str, Any]]:
    """``union_distinct_refit_v1`` (method version 3, proposed 2026-10-19, APPROVED by the operator 2026-10-20): the
    largest share's labels, from ONE lexical k-means fitted on the DISTINCT texts of both samples.
    Every row, on either side, takes the label of its text; so a text repeated 100 times is one
    point of the fit and 100 rows of the share.

    Why not the reference's clustering, as cluster coverage uses: its centroids are fitted on the
    reference rows, so they are in-sample for the reference side and out-of-sample for the
    version's new rows. A new row that shares few words with every centroid goes to the centroid
    with the smallest norm, the most diffuse one, which is usually the largest cluster. So the
    version's largest share rose by construction: on ColBERT jokes it "fell" for 70% of versions
    that only added fresh jokes from the reference's own pool (422 of 600 seeds, 2026-10-19).
    Fitted on both samples, every text is in-sample, so the sides are exchangeable under no change.

    Why DISTINCT texts: fitted on every row, a repeated text pulls a centroid to itself. A family
    of five near-copies repeated 300 times took five centroids, one per variant, and its share was
    split five ways, while the reference's rows were left fewer centroids, so the REFERENCE's
    largest share rose. That variant read a fall on 0 of 300 planted concentrations (2026-10-19)."""
    from ..curation.cluster_service import fit_labels

    union = list(dict.fromkeys([*v_texts, *r_texts]))
    if not union:
        return [], [], {"method": LARGEST_SHARE_METHOD, "basis": "lexical", "k": 0, "texts": 0}
    labels, fitted_k = fit_labels(union, k, seed)
    label_of = {text: int(label) for text, label in zip(union, labels, strict=True)}
    return (
        [label_of[t] for t in v_texts],
        [label_of[t] for t in r_texts],
        {
            "method": LARGEST_SHARE_METHOD,
            "basis": "lexical",
            "k": int(fitted_k),
            "texts": len(union),
        },
    )


def assign(report_id: str, texts: Sequence[str]) -> list[int]:
    from ..curation.api import assign_to_clusters

    return [int(a["cluster"]) for a in assign_to_clusters(report_id, list(texts))]


# --- 017 FR-017.47: the breakdown by generator and by genre --------------------------------------

#: At most this many columns to break a report down by.
MAX_BREAKDOWN = 4
REFERENCE_NOT_MEASURED = "reference: not measured"


def sample_groups(
    version: Version, splits: Sequence[str], column: str, by: str, n: int, seed: int
) -> dict[str, list[str]]:
    """``{value of by: texts of column}`` for a seeded sample of the non-held-out rows; a null
    group value is its own group (``None``)."""
    files = _files(version, splits)
    con = connect()
    try:
        columns = top_level_columns(con, files)
        col, grp = quote_ident(column, columns), quote_ident(by, columns)
        sql = (
            f"SELECT {col}, CAST({grp} AS VARCHAR) FROM read_parquet(?) "  # noqa: S608
            f"WHERE {col} IS NOT NULL AND length(trim(CAST({col} AS VARCHAR))) > 0 "
            f"USING SAMPLE reservoir({int(n)} ROWS) REPEATABLE ({int(seed)})"
        )
        rows = con.execute(sql, [files_param(files)]).fetchall()
    finally:
        con.close()
    out: dict[str, list[str]] = {}
    for text, value in rows:
        out.setdefault(str(value), []).append(str(text))
    return out


def breakdown(
    groups: dict[str, list[str]], seed: int, resamples: int, k: int
) -> dict[str, dict[str, Any]]:
    """Each group against the pooled rows of every OTHER group (TD-017.28: the breakdowns compare
    generators, or genres, with each other, never with an ancestor), at one subsample size per
    pair: distinct-1, distinct-2 and lexical cluster coverage; a group whose whole interval lies
    below the others' ``falls`` on that figure. Embedding spread is not measured here. A group
    alone (no other group) is "not measured"."""
    out: dict[str, dict[str, Any]] = {}
    for value in sorted(groups):
        mine = groups[value]
        others = [t for v, texts in groups.items() if v != value for t in texts]
        if len(mine) < 2 or len(others) < 2:
            out[value] = {
                "rows": len(mine),
                "figures": {},
                "verdict": "not_measured",
                "reason": "no other group to compare with" if len(others) < 2 else "too few rows",
            }
            continue
        rng = np.random.default_rng(seed)
        size = max(2, min(len(mine), len(others)) // 2)
        figures: dict[str, Any] = {}
        for n in (1, 2):
            figures[f"distinct_{n}"] = _figure(
                dm.distinct_ci(mine, n, rng, resamples, size),
                dm.distinct_ci(others, n, rng, resamples, size),
                "higher_is_diverse",
            )
        v_labels, r_labels, clustering = share_labels_for(mine, others, k, seed)
        n_clusters = max(int(clustering.get("k") or 1), 1)
        v_cov, _ = dm.coverage_ci(v_labels, n_clusters, rng, resamples, size)
        r_cov, _ = dm.coverage_ci(r_labels, n_clusters, rng, resamples, size)
        figures["cluster_coverage"] = _figure(v_cov, r_cov, "higher_is_diverse")
        figures["embedding_spread"] = _not_measured(
            "the breakdown compares lexical figures only; spread is not measured per group"
        )
        falls = sorted(name for name, f in figures.items() if f["verdict"] == "falls")
        out[value] = {
            "rows": len(mine),
            "figures": figures,
            "verdict": "falls" if falls else "holds",
            "falling": falls,
            "reason": None,
        }
    return out


def breakdowns_for(
    version: Version,
    splits: Sequence[str],
    column: str,
    by: Sequence[str],
    n: int,
    seed: int,
    resamples: int,
    k: int,
) -> dict[str, Any]:
    return {
        name: breakdown(sample_groups(version, splits, column, name, n, seed), seed, resamples, k)
        for name in by
    }


def check_breakdown(version: Version, by: Sequence[str] | None) -> list[str]:
    """The columns to break down by, each present in the version (``DIVERSITY_INCOMPARABLE``-style
    refusal ``breakdown_column_missing`` otherwise)."""
    names = sorted(dict.fromkeys(by or []))
    if len(names) > MAX_BREAKDOWN:
        raise AppError(
            f"Break a report down by at most {MAX_BREAKDOWN} columns.",
            code="VALIDATION_ERROR",
            status_code=422,
            details={"breakdown_by": names},
        )
    missing = [c for c in names if c not in _columns(version)]
    if missing:
        raise AppError(
            f"The version has no column(s) {missing} to break the report down by.",
            code="breakdown_column_missing",
            status_code=422,
            details={
                "missing": missing,
                "next": {
                    "tool": "dataworks_get_version",
                    "args": {"version_id": str(version.id)},
                    "why": "read the version's columns",
                },
            },
        )
    return names


# --- the report ------------------------------------------------------------------------------


def _figure(
    version: dm.Interval, reference: dm.Interval, direction: dm.Direction
) -> dict[str, Any]:
    falls = dm.falls(version, reference, direction)
    return {
        "version": version.as_dict(),
        "reference": reference.as_dict(),
        "direction": direction,
        "verdict": "falls" if falls else "holds",
        "reason": None,
    }


def _not_measured(reason: str) -> dict[str, Any]:
    return {"version": None, "reference": None, "verdict": "not_measured", "reason": reason}


def figures_for(
    v_texts: Sequence[str],
    r_texts: Sequence[str],
    v_vectors: np.ndarray | None,
    r_vectors: np.ndarray | None,
    v_clusters: Sequence[int] | np.ndarray,
    r_clusters: Sequence[int] | np.ndarray,
    n_clusters: int,
    seed: int,
    resamples: int,
    v_share_labels: Sequence[int] | np.ndarray | None = None,
    r_share_labels: Sequence[int] | np.ndarray | None = None,
) -> dict[str, Any]:
    """Every figure for one (version, reference) pair of samples. Pure over its inputs.

    ``v_share_labels``/``r_share_labels``: the largest share's labels when they differ from the
    coverage labels (method version 3: :func:`share_labels_for`). Omitted, the share reads the
    coverage labels, as the controls do (their two sides are both reference rows)."""
    rng = np.random.default_rng(seed)
    # One subsample size for both sides: distinct-n and coverage depend on sample size.
    size = max(2, min(len(v_texts), len(r_texts)) // 2)
    figures: dict[str, Any] = {}
    for n in (1, 2):
        figures[f"distinct_{n}"] = _figure(
            dm.distinct_ci(v_texts, n, rng, resamples, size),
            dm.distinct_ci(r_texts, n, rng, resamples, size),
            "higher_is_diverse",
        )
    if v_vectors is None or r_vectors is None:
        figures["embedding_spread"] = _not_measured(
            "no embeddings endpoint is configured (P-18); spread is not measured"
        )
    else:
        figures["embedding_spread"] = _figure(
            dm.spread_ci(v_vectors, rng, resamples, size),
            dm.spread_ci(r_vectors, rng, resamples, size),
            "higher_is_diverse",
        )
    v_cov, v_share = dm.coverage_ci(v_clusters, n_clusters, rng, resamples, size, v_share_labels)
    r_cov, r_share = dm.coverage_ci(r_clusters, n_clusters, rng, resamples, size, r_share_labels)
    figures["cluster_coverage"] = _figure(v_cov, r_cov, "higher_is_diverse")
    figures["largest_cluster_share"] = _figure(v_share, r_share, "lower_is_diverse")
    return figures


def controls_for(
    r_texts: Sequence[str],
    r_vectors: np.ndarray | None,
    r_clusters: Sequence[int],
    n_clusters: int,
    seed: int,
    resamples: int,
) -> list[dict[str, Any]]:
    """Negative: a collapsed reference sample MUST fall on distinct-2 (and spread when measured)
    and RISE on the largest-cluster share. Positive: two halves MUST NOT fall on anything."""
    rng = np.random.default_rng(seed + 1)
    n = len(r_texts)
    checks: list[dict[str, Any]] = []
    if n < 4:
        for check_id, version in (
            ("diversity_negative_control", 1),
            ("diversity_positive_control", 2),
        ):
            checks.append(
                {
                    "check_id": check_id,
                    "version": version,
                    "result": "fail",
                    "statistic": {"rows": n},
                    "rule": "at least 4 reference rows",
                    "reason": "too few reference rows for a control",
                }
            )
        return checks
    labels = np.asarray(r_clusters, dtype=np.int64)
    collapsed = dm.collapse_sample(n, labels, rng)
    c_texts = [r_texts[int(i)] for i in collapsed]
    c_vectors = None if r_vectors is None else r_vectors[collapsed]
    c_clusters = labels[collapsed]
    negative = figures_for(
        c_texts, r_texts, c_vectors, r_vectors, c_clusters, labels, n_clusters, seed + 2, resamples
    )
    fell = {k: negative[k]["verdict"] == "falls" for k in ("distinct_2", "largest_cluster_share")}
    if r_vectors is not None:
        toward = dm.collapse_toward(r_vectors, rng)
        spread = _figure(
            dm.spread_ci(r_vectors[toward], rng, resamples),
            dm.spread_ci(r_vectors, rng, resamples),
            "higher_is_diverse",
        )
        fell["embedding_spread"] = spread["verdict"] == "falls"
    checks.append(
        {
            "check_id": "diversity_negative_control",
            "version": 1,
            "result": "pass" if all(fell.values()) else "fail",
            "statistic": fell,
            "rule": "a sample half-replaced by copies from the largest cluster (lexical figures) "
            "or from one row's nearest neighbours (spread) must fall",
            "reason": None if all(fell.values()) else "the figures did not see a collapsed sample",
        }
    )
    checks.append(positive_control(r_texts, r_vectors, labels, n_clusters, seed, resamples, rng))
    return checks


def positive_control(
    r_texts: Sequence[str],
    r_vectors: np.ndarray | None,
    labels: np.ndarray,
    n_clusters: int,
    seed: int,
    resamples: int,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """``split_half_calibration_v2`` (decision 2026-10-19): over ``POSITIVE_CONTROL_SPLITS``
    random half-splits of the reference, each figure's halves must not differ by more than its
    own intervals allow (mean squared standardised difference within the chi-square bound at
    ``POSITIVE_CONTROL_ALPHA``). Version 1 asked ONE split not to "fall"; a calibrated figure
    does that on ~0.3% of splits per figure, so 0.56% (fixture) to 0.80% (real-shaped data) of
    reports read ``invalid`` on noise alone; version 2: 0.042% and 0.05% (2026-10-19)."""
    n = len(r_texts)
    splits = dm.POSITIVE_CONTROL_SPLITS
    # each figure's resolution at the subsample size figures_for uses for two halves
    size = max(2, (n // 2) // 2)
    steps = {"cluster_coverage": 1.0 / max(1, n_clusters), "largest_cluster_share": 1.0 / size}
    differences: dict[str, list[float | None]] = {}
    falls_on_splits: dict[str, int] = {}
    first_split_falls: list[str] = []
    for r in range(splits):
        half_a, half_b = dm.split_halves(n, rng)
        figures = figures_for(
            [r_texts[int(i)] for i in half_a],
            [r_texts[int(i)] for i in half_b],
            None if r_vectors is None else r_vectors[half_a],
            None if r_vectors is None else r_vectors[half_b],
            labels[half_a],
            labels[half_b],
            n_clusters,
            seed + 3 + r,
            resamples,
        )
        for key, figure in figures.items():
            if figure["verdict"] == "not_measured":
                continue
            differences.setdefault(key, []).append(
                dm.standardised_difference(
                    dm.Interval(**figure["version"]),
                    dm.Interval(**figure["reference"]),
                    steps.get(key, 0.0),
                )
            )
            if figure["verdict"] == "falls":
                falls_on_splits[key] = falls_on_splits.get(key, 0) + 1
                if r == 0:
                    first_split_falls.append(key)
    failing, stats, bound = dm.split_half_calibration(differences, dm.POSITIVE_CONTROL_ALPHA)
    return {
        "check_id": "diversity_positive_control",
        "version": 2,
        "result": "fail" if failing else "pass",
        "statistic": {
            "exceeds": failing,
            # JSONB holds no Infinity: zero-width intervals that differ read "infinite" (and fail)
            "mean_square_z": {
                k: round(v, 6) if math.isfinite(v) else "infinite" for k, v in sorted(stats.items())
            },
            "bound": round(bound, 6),
            "splits": splits,
            "alpha": dm.POSITIVE_CONTROL_ALPHA,
            "falls_on_splits": dict(sorted(falls_on_splits.items())),
            # The first split is the one method version 1 drew (same rng position, same seed): a
            # non-empty list is what v1 would have reported as a failed control.
            "first_split_falls": sorted(first_split_falls),
        },
        "rule": f"over {splits} random halves of the reference, no figure's halves may differ by "
        "more than its own intervals allow (mean squared standardised difference within the "
        f"chi-square bound at {dm.POSITIVE_CONTROL_ALPHA} per report)",
        "reason": (
            f"noise read as a difference on {failing}: the intervals understate it"
            if failing
            else None
        ),
    }


def verdict_of(figures: dict[str, Any], checks: Sequence[dict[str, Any]]) -> str:
    if any(c["result"] == "fail" for c in checks):
        return "invalid"
    if any(f["verdict"] == "falls" for f in figures.values()):
        return "falls"
    if any(f["verdict"] == "not_measured" for f in figures.values()):
        return "not_measured"
    return "holds"


def method_for(
    column: str,
    splits: Sequence[str],
    sample: int,
    seed: int,
    resamples: int,
    k: int,
    embedding: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "method_version": METHOD_VERSION,
        "column": column,
        "splits": list(splits),
        "sample_size": sample,
        "seed": seed,
        "resamples": resamples,
        "tokeniser": dm.TOKENISER,
        "interval": "half_subsample_percentile_v1",
        "positive_control": {
            "method": POSITIVE_CONTROL_METHOD,
            "splits": dm.POSITIVE_CONTROL_SPLITS,
            "alpha": dm.POSITIVE_CONTROL_ALPHA,
        },
        "clustering": {"basis": "lexical", "k": k},
        "largest_share": {"method": LARGEST_SHARE_METHOD, "basis": "lexical", "k": k},
        "embedding": embedding,
        "spread": "mean_cosine_to_centroid_v1",
        # 027 FR-027.23: declared, not changed (no number moves, so METHOD_VERSION stays)
        "distinct_n": DISTINCT_N_METHOD,
    }


def report_seed(version_id: str) -> int:
    return identity.response_seed(0, f"diversity:{version_id}", 0)


def compute(
    session: Session,
    version_id: str,
    column: str,
    *,
    job_id: str | None,
    who: str,
    origin: str,
    breakdown_by: Sequence[str] | None = None,
) -> DiversityReport:
    """Compute and write ONE immutable report row (an existing identical one is returned).
    ``breakdown_by`` (017 FR-017.47) adds ``figures.breakdown``: per value of each column, its
    rows against the other values' (recorded in the method, so it is its own report)."""
    settings = get_settings()
    version = session.get(Version, version_id)
    assert version is not None
    seed = report_seed(version.id)
    n = settings.diversity_sample_size
    resamples = settings.diversity_bootstrap_resamples
    k = settings.diversity_cluster_k
    by = check_breakdown(version, breakdown_by)
    incomparable: Incomparable | None = None
    try:
        reference, splits = check_comparable(session, version, column)
    except Incomparable as exc:
        if COLUMN_MISSING in exc.details["reasons"]:
            raise
        reference, splits, incomparable = None, non_held_out(version), exc
    if reference is None:
        method = method_for(column, splits, n, seed, resamples, k, None)
        figures: dict[str, Any] = {}
        no_reference = (
            "no ancestor without generated rows holds text in this column (an all-carrier version, "
            "TD-017.28)"
        )
        why = (
            "No ancestor without generated rows holds text in this column: there is no reference "
            "to compare with (P-17)."
        )
        if incomparable is not None:
            method["incomparable"] = incomparable.details
            no_reference = why = incomparable.message
        if by:
            method["breakdown_by"] = by
            figures["breakdown"] = breakdowns_for(
                version, splits, column, by, n, seed, resamples, k
            )
            why = (
                f"{REFERENCE_NOT_MEASURED}: {no_reference}; the breakdown compares "
                + " and ".join(by)
                + " values with each other."
            )
        return _write(
            session,
            version,
            None,
            column,
            method,
            splits,
            n,
            seed,
            None,
            {"basis": None},
            figures,
            [],
            "not_measured",
            why,
            job_id,
            who,
            origin,
        )
    content = text_content(version)
    v_texts, v_cluster_texts = sample_texts(version, splits, column, content, n, seed)
    r_texts, r_cluster_texts = sample_texts(reference, splits, column, content, n, seed)
    blanks = {
        "version": blank_rows(version, splits, column),
        "reference": blank_rows(reference, splits, column),
    }
    # ENH-011 DW-2: both versions' rows are sent; one run reference, so an override is used once
    data = RowsOf(
        "diversity",
        (str(version.id), str(reference.id)),
        request={"version_id": str(version.id), "column": column, "breakdown_by": list(by or [])},
        run_ref=f"diversity:{job_id or uuid.uuid4().hex}",
    )
    v_emb = embed(v_texts, session, data=data) if v_texts else None
    r_emb = embed(r_texts, session, data=data) if r_texts and v_emb is not None else None
    embedding_identity = None
    if v_emb is not None and r_emb is not None:
        reasons = incomparable_reasons(
            {"embedding_identity": v_emb.identity}, {"embedding_identity": r_emb.identity}
        )
        if reasons:
            raise Incomparable(
                "Version and reference were embedded by different models; the spreads are not "
                "comparable.",
                details={
                    "reasons": reasons,
                    "version": v_emb.identity,
                    "reference": r_emb.identity,
                },
            )
        embedding_identity = v_emb.identity
    report_id, clustering = reference_clusters(reference, seed, k, who)
    n_clusters = int(clustering.get("k") or 1)
    v_clusters = assign(report_id, v_cluster_texts) if v_cluster_texts else []
    r_clusters = assign(report_id, r_cluster_texts) if r_cluster_texts else []
    v_share, r_share, share_clustering = share_labels_for(v_cluster_texts, r_cluster_texts, k, seed)
    figures = figures_for(
        v_texts,
        r_texts,
        None if v_emb is None else v_emb.vectors,
        None if r_emb is None else r_emb.vectors,
        v_clusters,
        r_clusters,
        n_clusters,
        seed,
        resamples,
        v_share,
        r_share,
    )
    checks = controls_for(
        r_texts, None if r_emb is None else r_emb.vectors, r_clusters, n_clusters, seed, resamples
    )
    verdict = verdict_of(figures, checks)
    method = method_for(column, splits, n, seed, resamples, k, embedding_identity)
    method["blank_rows_excluded"] = blanks
    numbers = sorted(
        c for c, r in version.column_roles.items() if r == ColumnRole.CONTENT and c not in content
    )
    if numbers:  # its clusters read differently from a report that read them as text: its own hash
        method["content_not_text"] = numbers
    if by:
        method["breakdown_by"] = by
        figures["breakdown"] = breakdowns_for(version, splits, column, by, n, seed, resamples, k)
    reason = None
    if verdict == "not_measured":
        reason = "Spread is not measured without an embeddings endpoint; distinct-n and lexical clusters are (P-18)."
    elif verdict == "falls":
        reason = "A figure's whole interval fell below the reference's: cap the largest cluster or generate from more seed rows."
    elif verdict == "invalid":
        reason = "A control failed, so the figures cannot be trusted on this data."
    return _write(
        session,
        version,
        reference.id,
        column,
        method,
        splits,
        max(len(v_texts), len(r_texts)),
        seed,
        embedding_identity,
        {
            **clustering,
            "basis": clustering.get("basis") or "lexical",
            "largest_share": share_clustering,
        },
        figures,
        checks,
        verdict,
        reason,
        job_id,
        who,
        origin,
    )


def _write(
    session: Session,
    version: Version,
    reference_id: str | None,
    column: str,
    method: dict[str, Any],
    splits: Sequence[str],
    sample: int,
    seed: int,
    embedding: dict[str, Any] | None,
    clustering: dict[str, Any],
    figures: dict[str, Any],
    checks: Sequence[dict[str, Any]],
    verdict: str,
    reason: str | None,
    job_id: str | None,
    who: str,
    origin: str,
) -> DiversityReport:
    digest = canonical_sha256(method)
    existing = session.execute(
        select(DiversityReport).where(
            DiversityReport.version_id == version.id,
            DiversityReport.column == column,
            DiversityReport.method_hash == digest,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = DiversityReport(
        id=new_id("dr"),
        version_id=version.id,
        reference_version_id=reference_id,
        column=column,
        method_hash=digest,
        method=method,
        splits=list(splits),
        sample_size=int(sample),
        seed=int(seed),
        embedding_identity=embedding,
        clustering=clustering,
        figures=figures,
        checks=list(checks),
        verdict=verdict,
        reason=reason,
        job_id=job_id,
        created_by=who,
        created_by_origin=origin,
    )
    session.add(row)
    session.commit()
    logger.info(
        "diversity_report.written version=%s column=%s verdict=%s", version.id, column, verdict
    )
    return row


def latest(session: Session, version_id: str, column: str | None) -> DiversityReport | None:
    query = select(DiversityReport).where(DiversityReport.version_id == version_id)
    if column is not None:
        query = query.where(DiversityReport.column == column)
    return session.execute(
        query.order_by(DiversityReport.created_at.desc(), DiversityReport.id.desc()).limit(1)
    ).scalar_one_or_none()


# --- API side and the sweep -------------------------------------------------------------------

JOB_KIND = "diversity_report"


def live_job(
    session: Session, version_id: str, column: str, breakdown_by: Sequence[str] = ()
) -> str | None:
    from ...models.job import Job

    rows = session.execute(
        select(Job.id, Job.params).where(
            Job.kind == JOB_KIND, Job.status.in_(("queued", "running", "cancelling"))
        )
    ).all()
    for job_id, params in rows:
        if (
            params.get("version_id") == version_id
            and params.get("column") == column
            and list(params.get("breakdown_by") or []) == list(breakdown_by)
        ):
            return str(job_id)
    return None


def plan_request(session: Session, version_id: str, column: str | None) -> tuple[Version, str]:
    """What ``POST /versions/{id}/diversity`` checks before a job exists."""
    from ...models.enums import VersionState

    version = session.get(Version, version_id)
    if version is None:
        raise AppError(f"No version {version_id}.", code="version_not_found", status_code=404)
    if version.state != VersionState.COMPLETED:
        raise ConflictError(f"Version {version_id} is {version.state}.", code="VERSION_NOT_USABLE")
    chosen = column or default_column(session, version)
    check_comparable(session, version, chosen)
    return version, chosen


def create_job(
    session: Session,
    version_id: str,
    column: str,
    who: str,
    origin: str,
    breakdown_by: Sequence[str] = (),
) -> str:
    from ...core.ids import new_id as _new
    from ...models.job import Job

    existing = live_job(session, version_id, column, breakdown_by)
    if existing is not None:
        return existing
    params: dict[str, Any] = {"version_id": version_id, "column": column}
    if breakdown_by:
        params["breakdown_by"] = list(breakdown_by)
    job = Job(
        id=_new("job"),
        kind=JOB_KIND,
        status="queued",
        progress=0.0,
        params=params,
        started_by=who,
        started_by_origin=origin,
    )
    session.add(job)
    session.commit()
    return job.id


#: The error code a report job records for an unexpected exception (``diversity_tasks``): the only
#: failure the sweep retries, because a refusal (``AppError``) gives the same answer every time.
TRANSIENT_FAILURE = "INTERNAL_ERROR"
#: The embeddings model was not loaded (17.8 (d)): a state that changes when the operator loads
#: it, so the sweep retries it up to the bound like a transient failure, never as a refusal.
MODEL_NOT_LOADED = "MODEL_NOT_LOADED"
RETRIED_FAILURES = frozenset({TRANSIENT_FAILURE, MODEL_NOT_LOADED})


def failed_attempts(session: Session) -> dict[tuple[str, str], tuple[int, int]]:
    """``(version_id, column) -> (refusals, transient failures)`` over failed report jobs."""
    from sqlalchemy import func

    from ...models.job import Job

    version = Job.params["version_id"].as_string()
    column = Job.params["column"].as_string()
    code = Job.result["error"]["code"].as_string()
    rows = session.execute(
        select(version, column, code, func.count())
        .where(Job.kind == JOB_KIND, Job.status == "failed")
        .group_by(version, column, code)
    ).all()
    out: dict[tuple[str, str], tuple[int, int]] = {}
    for vid, col, err, count in rows:
        refusals, transient = out.get((str(vid), str(col)), (0, 0))
        if err in RETRIED_FAILURES or err is None:
            transient += int(count)
        else:
            refusals += int(count)
        out[(str(vid), str(col))] = (refusals, transient)
    return out


def sweep_gives_up(attempts: tuple[int, int] | None) -> bool:
    """A refused report is terminal; a transient failure is retried up to the configured bound.

    Before 2026-10-17 a failed job left no report row, so the sweep queued the same report again
    every run, forever: 174,511 failed jobs over eight days in production. The operator can always
    run the report again from the version (``POST /versions/{id}/diversity``)."""
    if attempts is None:
        return False
    refusals, transient = attempts
    return refusals > 0 or transient >= int(get_settings().diversity_sweep_max_attempts)


def versions_needing_reports(session: Session, limit: int = 100) -> list[tuple[str, str]]:
    """Completed versions holding generated rows (by lineage binding) with no report for their
    default column, no live job, and no terminal failure — what the Beat sweep queues
    (idempotent, and bounded: see :func:`sweep_gives_up`)."""
    from ...models.enums import VersionState
    from .independence import bound_generation_runs

    failures = failed_attempts(session)
    out: list[tuple[str, str]] = []
    versions = session.execute(
        select(Version)
        .where(Version.state == VersionState.COMPLETED)
        .order_by(Version.created_at.desc())
        .limit(limit * 5)
    ).scalars()
    for version in versions:
        if not bound_generation_runs(session, version.id):
            continue
        try:
            column = default_column(session, version)
        except AppError:
            continue
        if latest(session, version.id, column) is not None:
            continue
        if live_job(session, version.id, column) is not None:
            continue
        if sweep_gives_up(failures.get((version.id, column))):
            continue
        out.append((version.id, column))
        if len(out) >= limit:
            break
    return out
