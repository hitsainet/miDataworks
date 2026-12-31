"""Stage → rename → idempotent commit of generation chunks (FTDD 007 section 4.2; ADR-004, ADR-007).

A chunk is written under ``staging/``, renamed into ``runs/<run_id>/gen/<stage>-chunk-NNNNNN.parquet``
and committed in ONE transaction whose first statement inserts the chunk marker
(``dw_generation_chunks``) with ``ON CONFLICT DO NOTHING``: no row back means the chunk was already
committed and nothing else is written. So a crash before the rename regenerates that chunk only; a
crash between rename and commit leaves a renamed file that :func:`recover_uncommitted` commits FROM
THE FILE, with no endpoint call; a commit is never applied twice.

The Parquet file holds every record field AND the text (prompt and response); the database rows hold
everything but the text (ADR-003, R-03.10). Pairs are derived from the records — a pair exists
exactly when both sides of a prompt were ``generated`` — so a recovered chunk yields the same pairs.

Chunk files live under the RUN's directory, not the job's (as 005 decided for label chunks): a run
has several jobs across resumes, and recovery must see every chunk of the run.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from ...core.clock import utc_now
from ...core.storage import data_dir, resolve_under_data_dir, run_dir, staged_path
from ...models.generation import GenerationChunk, GenerationPair, GenerationRecord
from ..identity import file_sha256

CHUNK_FILE = re.compile(r"^(expand|respond)-chunk-(\d{6})\.parquet$")
#: Gap W3-d (2026-11-26): the skip reason for a request that failed for the ENDPOINT's reason
#: (``generation_call.RUN_LEVEL_ERRORS``: unreachable, the model not resident ...), not the row's
#: (``row_error``). Such a request is sent again on resume as a NEW record that supersedes it
#: (``rules.RETRY_STRIDE``); the skipped record stays, so the request's attempts are all kept.
RUN_LEVEL_SKIP = "endpoint_unavailable"
#: A steered pair's partner voided by the other side's skip: superseded with it on a retry.
PARTNER_VOIDED = "pair_partner_discarded"
SEEDS_FILE = "seeds.parquet"

CHUNK_SCHEMA = pa.schema(
    [
        ("record_index", pa.int64()),
        ("stage", pa.string()),
        ("seed_position", pa.int32()),
        ("row_key", pa.string()),
        ("seed_row_key", pa.string()),
        ("prompt_row_key", pa.string()),
        ("response_index", pa.int32()),
        ("side", pa.string()),
        ("template_id", pa.string()),
        ("model_id", pa.string()),
        ("model_revision", pa.string()),
        ("requested_set_hash", pa.string()),
        ("reported_steering", pa.string()),
        ("steering_check", pa.string()),
        ("check_reasons", pa.list_(pa.string())),
        ("seed_sent", pa.int64()),
        ("seed_confirmed", pa.bool_()),
        ("latency_ms", pa.int64()),
        ("finish_reason", pa.string()),
        ("outcome", pa.string()),
        ("reason_code", pa.string()),
        ("prompt", pa.string()),
        ("text", pa.string()),
        # FU-7a (2026-11-27): a slot carrier's garbled copies of the token as the model wrote
        # them, when the text holds the canonical token in their place (``slot_marker``). Chunk
        # files written before it read this column as null.
        ("slot_repaired_from", pa.list_(pa.string())),
    ]
)


@dataclass(frozen=True)
class GenRecord:
    record_index: int
    stage: str
    seed_position: int
    row_key: str | None
    seed_row_key: str
    prompt_row_key: str
    response_index: int
    side: str | None
    template_id: str | None
    model_id: str | None
    model_revision: str | None
    requested_set_hash: str | None
    reported_steering: str | None
    steering_check: str
    check_reasons: tuple[str, ...]
    seed_sent: int | None
    seed_confirmed: bool | None
    latency_ms: int | None
    finish_reason: str | None
    outcome: str
    reason_code: str | None
    prompt: str | None
    text: str | None
    slot_repaired_from: tuple[str, ...] | None = None


def gen_dir(run_id: str) -> Path:
    return run_dir(run_id) / "gen"


def chunk_path(run_id: str, stage: str, chunk_index: int) -> Path:
    return gen_dir(run_id) / f"{stage}-chunk-{chunk_index:06d}.parquet"


def seeds_path(run_id: str) -> Path:
    return gen_dir(run_id) / SEEDS_FILE


def _relative(path: Path) -> str:
    return str(resolve_under_data_dir(path).relative_to(data_dir().resolve()))


def _table(records: Sequence[GenRecord]) -> pa.Table:
    columns: dict[str, list[Any]] = {name: [] for name in CHUNK_SCHEMA.names}
    for record in records:
        row = asdict(record)
        row["check_reasons"] = list(record.check_reasons)
        if record.slot_repaired_from is not None:
            row["slot_repaired_from"] = list(record.slot_repaired_from)
        for name in CHUNK_SCHEMA.names:
            columns[name].append(row[name])
    return pa.table(columns, schema=CHUNK_SCHEMA)


def read_chunk(path: Path) -> list[GenRecord]:
    rows = pq.read_table(path, schema=CHUNK_SCHEMA).to_pylist()
    out = []
    for row in rows:
        row["check_reasons"] = tuple(row["check_reasons"] or ())
        if row["slot_repaired_from"] is not None:
            row["slot_repaired_from"] = tuple(row["slot_repaired_from"])
        out.append(GenRecord(**row))
    return out


def stage_chunk(
    run_id: str,
    stage: str,
    chunk_index: int,
    records: Sequence[GenRecord],
    *,
    after_rename: Callable[[Path], None] | None = None,
) -> tuple[Path, str]:
    destination = chunk_path(run_id, stage, chunk_index)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with staged_path(destination) as staged:
        pq.write_table(_table(records), staged)
    if after_rename is not None:
        after_rename(destination)  # the crash test's pause point
    return destination, file_sha256(destination)


def derive_pairs(records: Sequence[GenRecord], chosen_side: str | None) -> list[dict[str, Any]]:
    """One pair per prompt whose side A AND side B were both ``generated`` (FR-007.19)."""
    if chosen_side is None:
        return []
    by_prompt: dict[tuple[str, int], dict[str, GenRecord]] = {}
    for record in records:
        if record.stage != "respond" or record.side not in ("a", "b"):
            continue
        by_prompt.setdefault((record.prompt_row_key, record.response_index), {})[
            record.side
        ] = record
    pairs = []
    for (prompt_key, response_index), sides in sorted(by_prompt.items()):
        a, b = sides.get("a"), sides.get("b")
        if a is None or b is None:
            continue
        if a.outcome != "generated" or b.outcome != "generated":
            continue
        if a.steering_check != "match" or b.steering_check != "match":
            continue
        pairs.append(
            {
                "prompt_row_key": prompt_key,
                "pair_index": response_index,
                "record_index_a": a.record_index,
                "record_index_b": b.record_index,
                "chosen_side": chosen_side,
                "shared_seed": int(a.seed_sent or 0),
            }
        )
    return pairs


def _record_values(run_id: str, chunk_index: int, record: GenRecord) -> dict[str, Any]:
    values = asdict(record)
    values.pop("prompt")
    values.pop("text")
    values.pop("slot_repaired_from")
    values["check_reasons"] = list(record.check_reasons)
    values["run_id"] = run_id
    values["chunk_index"] = chunk_index
    return values


def commit_chunk(
    session: Session,
    run_id: str,
    stage: str,
    chunk_index: int,
    job_id: str,
    path: Path,
    sha256: str,
    records: Sequence[GenRecord] | None,
    chosen_side: str | None,
    *,
    superseded: list[tuple[str, str | None]] | None = None,
) -> bool:
    """One transaction: the marker first (``ON CONFLICT DO NOTHING``), then records and pairs.
    Returns False when the chunk was already committed (nothing is written).

    W3-d: a record at or above ``rules.RETRY_STRIDE`` is a RETRY: a new record (records are
    append-only) superseding the attempt one stride below, which stays as it was. That attempt's
    ``(outcome, reason)`` is appended to ``superseded``; a retry of anything but an endpoint-failure
    skip refuses the commit."""
    rows = list(records) if records is not None else read_chunk(path)
    marker = session.execute(
        text(
            "INSERT INTO dw_generation_chunks "
            "(run_id, stage, chunk_index, job_id, row_count, path, file_sha256, committed_at) "
            "VALUES (:run, :stage, :idx, :job, :n, :path, :sha, :at) "
            "ON CONFLICT DO NOTHING RETURNING chunk_index"
        ),
        {
            "run": run_id,
            "stage": stage,
            "idx": chunk_index,
            "job": job_id,
            "n": len(rows),
            "path": _relative(path),
            "sha": sha256,
            "at": utc_now(),
        },
    ).scalar_one_or_none()
    if marker is None:
        session.rollback()
        return False
    previous = previous_attempts(session, run_id, stage, rows)
    if superseded is not None:
        superseded.extend(previous)
    if rows:
        session.execute(
            insert(GenerationRecord), [_record_values(run_id, chunk_index, r) for r in rows]
        )
    pairs = derive_pairs(rows, chosen_side)
    if pairs:
        session.execute(
            insert(GenerationPair),
            [{**p, "run_id": run_id, "chunk_index": chunk_index} for p in pairs],
        )
    session.commit()
    return True


def previous_attempts(
    session: Session, run_id: str, stage: str, rows: Sequence[GenRecord]
) -> list[tuple[str, str | None]]:
    """W3-d: ``(outcome, reason)`` of the attempt each retry in ``rows`` supersedes (the record one
    ``RETRY_STRIDE`` below it). Refuses a retry of anything but an endpoint-failure skip (or the
    steered partner it voided), or of a record that is not there: a fault, nothing is committed."""
    from .rules import RETRY_STRIDE

    wanted = [int(r.record_index) - RETRY_STRIDE for r in rows if r.record_index >= RETRY_STRIDE]
    if not wanted:
        return []
    found = {
        int(i): (str(o), c)
        for i, o, c in session.execute(
            select(
                GenerationRecord.record_index,
                GenerationRecord.outcome,
                GenerationRecord.reason_code,
            ).where(
                GenerationRecord.run_id == run_id,
                GenerationRecord.stage == stage,
                GenerationRecord.record_index.in_(wanted),
            )
        ).all()
    }
    out: list[tuple[str, str | None]] = []
    for index in wanted:
        previous = found.get(index)
        if previous not in (("skipped", RUN_LEVEL_SKIP), ("discarded", PARTNER_VOIDED)):
            raise RuntimeError(
                f"Generation run {run_id} {stage} record {index + RETRY_STRIDE} retries record "
                f"{index}, which is {previous or 'not committed'}; only a request skipped for the "
                "endpoint's failure is sent again. Nothing was committed."
            )
        assert previous is not None
        out.append(previous)
    return out


def not_superseded() -> Any:
    """W3-d: the SQL condition "no retry supersedes this record" (no record one stride above it),
    for every count that must read each request once."""
    from sqlalchemy import and_, exists
    from sqlalchemy.orm import aliased

    from .rules import RETRY_STRIDE

    later = aliased(GenerationRecord)
    return ~exists().where(
        and_(
            later.run_id == GenerationRecord.run_id,
            later.stage == GenerationRecord.stage,
            later.record_index == GenerationRecord.record_index + RETRY_STRIDE,
        )
    )


def retry_targets(
    session: Session, run_id: str, stage: str
) -> dict[int, dict[tuple[str | None, int], int]]:
    """W3-d: seed position -> ``{(side, response index): record index}`` of each record skipped
    for the endpoint's failure (``RUN_LEVEL_SKIP``) that no retry supersedes yet; a resume sends
    those requests again, each as the record one ``RETRY_STRIDE`` above."""
    out: dict[int, dict[tuple[str | None, int], int]] = {}
    for position, side, response_index, index in session.execute(
        select(
            GenerationRecord.seed_position,
            GenerationRecord.side,
            GenerationRecord.response_index,
            GenerationRecord.record_index,
        ).where(
            GenerationRecord.run_id == run_id,
            GenerationRecord.stage == stage,
            GenerationRecord.outcome == "skipped",
            GenerationRecord.reason_code == RUN_LEVEL_SKIP,
            not_superseded(),
        )
    ).all():
        out.setdefault(int(position), {})[(side, int(response_index))] = int(index)
    return out


def latest_attempts(
    session: Session, run_id: str, stage: str, positions: set[int]
) -> dict[int, dict[tuple[str | None, int], tuple[int, str, str | None]]]:
    """W3-d: per seed position, each request's latest record ``(index, outcome, reason)`` (the
    steered partner of a retried side is sent again with it)."""
    out: dict[int, dict[tuple[str | None, int], tuple[int, str, str | None]]] = {}
    if not positions:
        return out
    for position, side, response_index, index, outcome, reason in session.execute(
        select(
            GenerationRecord.seed_position,
            GenerationRecord.side,
            GenerationRecord.response_index,
            GenerationRecord.record_index,
            GenerationRecord.outcome,
            GenerationRecord.reason_code,
        ).where(
            GenerationRecord.run_id == run_id,
            GenerationRecord.stage == stage,
            GenerationRecord.seed_position.in_(sorted(positions)),
            not_superseded(),
        )
    ).all():
        out.setdefault(int(position), {})[(side, int(response_index))] = (
            int(index),
            str(outcome),
            reason,
        )
    return out


def committed(session: Session, run_id: str) -> set[tuple[str, int]]:
    return {
        (str(stage), int(idx))
        for stage, idx in session.execute(
            select(GenerationChunk.stage, GenerationChunk.chunk_index).where(
                GenerationChunk.run_id == run_id
            )
        ).all()
    }


def chunk_files(run_id: str) -> dict[tuple[str, int], Path]:
    directory = gen_dir(run_id)
    if not directory.is_dir():
        return {}
    found: dict[tuple[str, int], Path] = {}
    for entry in directory.iterdir():
        match = CHUNK_FILE.match(entry.name)
        if match:
            found[(match.group(1), int(match.group(2)))] = entry
    return found


def recover_uncommitted(
    session: Session, run_id: str, job_id: str, chosen_side: str | None
) -> list[tuple[str, int]]:
    """Commit every renamed chunk file that has no marker, FROM THE FILE (no regeneration)."""
    done = committed(session, run_id)
    recovered = []
    for (stage, index), path in sorted(chunk_files(run_id).items()):
        if (stage, index) in done:
            continue
        if commit_chunk(
            session, run_id, stage, index, job_id, path, file_sha256(path), None, chosen_side
        ):
            recovered.append((stage, index))
    return recovered


def next_chunk_index(session: Session, run_id: str, stage: str) -> int:
    known = {i for s, i in committed(session, run_id) if s == stage} | {
        i for (s, i) in chunk_files(run_id) if s == stage
    }
    return max(known) + 1 if known else 0


def done_positions(session: Session, run_id: str, stage: str) -> set[int]:
    """Seed positions with committed records in ``stage``: a prompt unit is atomic in a chunk."""
    return {
        int(p)
        for p in session.execute(
            select(GenerationRecord.seed_position)
            .where(GenerationRecord.run_id == run_id, GenerationRecord.stage == stage)
            .distinct()
        ).scalars()
    }


def committed_chunk_paths(session: Session, run_id: str, stage: str) -> list[Path]:
    """The COMMITTED chunk files of one stage, in chunk order (what versions may read)."""
    rows = session.execute(
        select(GenerationChunk.path)
        .where(GenerationChunk.run_id == run_id, GenerationChunk.stage == stage)
        .order_by(GenerationChunk.chunk_index)
    ).scalars()
    return [resolve_under_data_dir(str(p)) for p in rows]


def iter_committed(paths: Sequence[Path]) -> Iterator[GenRecord]:
    for path in paths:
        yield from read_chunk(path)


def texts_for(
    session: Session, run_id: str, wanted: set[tuple[str, int]]
) -> dict[tuple[str, int], tuple[str | None, str | None]]:
    """``(stage, record_index) -> (prompt, text)`` read from the committed chunk Parquet."""
    return {k: (r.prompt, r.text) for k, r in records_for(session, run_id, wanted).items()}


def records_for(
    session: Session, run_id: str, wanted: set[tuple[str, int]]
) -> dict[tuple[str, int], GenRecord]:
    """``(stage, record_index) -> record`` (with its text) read from the committed chunk Parquet."""
    out: dict[tuple[str, int], GenRecord] = {}
    for stage in {s for s, _ in wanted}:
        for record in iter_committed(committed_chunk_paths(session, run_id, stage)):
            key = (record.stage, record.record_index)
            if key in wanted:
                out[key] = record
    return out


def slot_repaired_count(session: Session, run_id: str) -> int:
    """How many committed records hold a repaired slot token (``slot_marker.REPAIRED``). Read from
    the chunk files, which hold it; a file written before the column existed holds none."""
    total = 0
    for path in committed_chunk_paths(session, run_id, "respond"):
        if "slot_repaired_from" not in pq.read_schema(path).names:
            continue
        column = pq.read_table(path, columns=["slot_repaired_from"]).column(0)
        total += len(column) - column.null_count
    return total


def write_seeds(run_id: str, table: pa.Table) -> Path:
    destination = seeds_path(run_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with staged_path(destination) as staged:
        pq.write_table(table, staged)
    return destination


def read_seeds(run_id: str) -> pa.Table | None:
    path = seeds_path(run_id)
    return pq.read_table(path) if path.is_file() else None
