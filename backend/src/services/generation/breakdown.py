"""A generation run's records counted by outcome per template and per input value (MCP gap W3-a).

FU-7a's check "every genre kept at least 60%" needed eight pages of ``dataworks_get_generation_records``
(about 240 KB of full text each) joined by hand on ``template_id`` against the input version's
genre cross-tab. This answers it in one compact read with no row text:

- ``by_template``: the records grouped by stage and template, counted by outcome and reason;
- ``by_value``: the same counts per value of one input column. A record's value is its SEED row's
  value: read from the run's own seeds file (``seeds.parquet``: the values the run sent, so a carrier
  run's ``genre`` is exactly the one its template was chosen by), else from the input version's row
  with the seed's row key, the copy with the lowest ``_dw_occurrence`` (the run's own seeding rule,
  ``seed_selection.seed_candidates``).

Counted from ``dw_generation_records``, so the totals agree with the run's ``counts``.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.errors import UnprocessableError
from ...models.generation import GenerationRecord, GenerationRun, GenerationTemplate
from ...models.version import Version
from ...schemas.generation import (
    GenerationBreakdownOut,
    TemplateBreakdown,
    ValueBreakdown,
)
from .. import label_inputs
from ..duck import arrow_table, connect, files_param, quote_ident, top_level_columns
from . import record_store

OUTCOMES = ("generated", "discarded", "skipped")
ROW_KEY = "_dw_row_key"
OCCURRENCE = "_dw_occurrence"


def _counts(groups: Iterable[tuple[str, str | None, int]]) -> dict[str, Any]:
    """``(outcome, reason_code, n)`` triples -> the fields of :class:`OutcomeCounts`."""
    by_outcome = dict.fromkeys(OUTCOMES, 0)
    reasons: dict[str, int] = defaultdict(int)
    for outcome, reason, n in groups:
        by_outcome[outcome] = by_outcome.get(outcome, 0) + n
        if reason:
            reasons[reason] += n
    records = sum(by_outcome.values())
    return {
        "records": records,
        "generated": by_outcome["generated"],
        "discarded": by_outcome["discarded"],
        "skipped": by_outcome["skipped"],
        "kept_share": round(by_outcome["generated"] / records, 4) if records else None,
        "reasons": dict(sorted(reasons.items())),
    }


def _seed_values(run_id: str, column: str) -> dict[int, Any] | None:
    """Seed position -> its value of ``column`` from the run's seeds file; None when the file is
    missing or its rows do not carry the column (the run never read it)."""
    table = record_store.read_seeds(run_id)
    if table is None:
        return None
    out: dict[int, Any] = {}
    for position, values in zip(
        table.column("position").to_pylist(), table.column("values").to_pylist(), strict=True
    ):
        decoded = json.loads(values or "{}")
        if column not in decoded:
            return None
        out[int(position)] = decoded[column]
    return out


def _version_values(splits: list[Mapping[str, Any]], column: str) -> dict[str, Any] | None:
    """Row key -> its value of ``column`` in the input version (the lowest-occurrence copy, as
    seeding chose it); None when the version has no such column."""
    files = label_inputs.version_files(splits)
    if not files:
        return None
    con = connect()
    try:
        columns = top_level_columns(con, files)
        if column not in columns:
            return None
        key = quote_ident(ROW_KEY, columns)
        order = f" ORDER BY {quote_ident(OCCURRENCE, columns)}" if OCCURRENCE in columns else ""
        sql = (
            f"SELECT {key} AS k, {quote_ident(column, columns)} AS v FROM read_parquet(?) "  # noqa: S608 - quoted
            f"QUALIFY row_number() OVER (PARTITION BY {key}{order}) = 1"
        )
        rows = arrow_table(con, sql, [files_param(files)]).to_pylist()
        return {str(r["k"]): r["v"] for r in rows}
    finally:
        con.close()


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


async def breakdown(
    db: AsyncSession, run: GenerationRun, column: str | None = None
) -> GenerationBreakdownOut:
    """The run's records by outcome per template and per value of ``column`` (default: the run's
    ``template_map.column``). An unknown ``column`` is refused, naming the ones that can be read."""
    rows = (
        await db.execute(
            select(
                GenerationRecord.stage,
                GenerationRecord.template_id,
                GenerationRecord.seed_position,
                GenerationRecord.seed_row_key,
                GenerationRecord.outcome,
                GenerationRecord.reason_code,
                func.count(),
            )
            # W3-d: each request once, by its latest attempt (a superseded skip is not counted).
            .where(GenerationRecord.run_id == run.id, record_store.not_superseded()).group_by(
                GenerationRecord.stage,
                GenerationRecord.template_id,
                GenerationRecord.seed_position,
                GenerationRecord.seed_row_key,
                GenerationRecord.outcome,
                GenerationRecord.reason_code,
            )
        )
    ).all()
    by_template: dict[tuple[str, str | None], list[tuple[str, str | None, int]]] = defaultdict(list)
    for stage, template_id, _pos, _key, outcome, reason, n in rows:
        by_template[(str(stage), template_id)].append((str(outcome), reason, int(n)))
    ids = sorted({t for _, t in by_template if t is not None})
    templates = {
        t.id: t
        for t in (
            await db.execute(select(GenerationTemplate).where(GenerationTemplate.id.in_(ids)))
        ).scalars()
    }
    template_rows = [
        TemplateBreakdown(
            stage=stage,
            template_id=template_id,
            template_name=templates[template_id].name if template_id in templates else None,
            template_version=templates[template_id].version if template_id in templates else None,
            **_counts(groups),
        )
        for (stage, template_id), groups in sorted(
            by_template.items(), key=lambda item: (item[0][0], item[0][1] or "")
        )
    ]
    out = GenerationBreakdownOut(
        run_id=run.id, mode=run.mode, state=run.state, by_template=template_rows
    )
    wanted = column or (run.template_map or {}).get("column")
    if not wanted:
        out.by_value_note = (
            "No column was named and the run has no template map: name an input column to count "
            "the records by its values."
        )
        return out
    wanted = str(wanted)
    out.column = wanted
    seeds = await run_in_threadpool(_seed_values, run.id, wanted)
    if seeds is not None:
        out.column_read_from = "seeds"

        def value_of(position: int, key: str) -> Any:
            return seeds.get(position)

    else:
        version = await db.get(Version, run.input_version_id)
        values = (
            await run_in_threadpool(_version_values, list(version.splits), wanted)
            if version is not None
            else None
        )
        if values is None:
            raise UnprocessableError(
                f"Neither the run's seeds nor its input version have a column {wanted!r}.",
                code="column_unknown",
                details={"column": wanted, "input_version_id": run.input_version_id},
            )
        out.column_read_from = "input_version"

        def value_of(position: int, key: str) -> Any:
            return values.get(key)

    by_value: dict[tuple[str, str | None], list[tuple[str, str | None, int]]] = defaultdict(list)
    for stage, _template, position, key, outcome, reason, n in rows:
        value = _text(value_of(int(position), str(key)))
        by_value[(str(stage), value)].append((str(outcome), reason, int(n)))
    out.by_value = [
        ValueBreakdown(stage=stage, value=value, **_counts(groups))
        for (stage, value), groups in sorted(
            by_value.items(), key=lambda item: (item[0][0], item[0][1] or "")
        )
    ]
    return out
