"""``truncate_chars@1``: cut a text column to a character budget, as the J-Lens fitter reads it
(feature 026, FR-026.10; FTID I4; FTDD §6.2).

miWorkbench's fitting sampler strips each row with Python's ``str.strip`` before it measures it, so
this operator strips with Python too (never Arrow's ``utf8_trim_whitespace``, whose whitespace set
is not proven equal to Python's): strip, cut at ``max_chars`` code points, then strip the cut end
again so no row ends in the whitespace the cut exposed. The length before any of that is written
to ``length_column`` (``original_chars``) so the shipped set says how much each row lost.

A null cell stays null and its length stays null. A row whose text changes gets one ``changed``
event (its row key moves with its content).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from ....models.enums import ColumnRole
from ...context import RunContext
from ...protocol import OperatorResult
from .common import manifest, param, refuse


def truncate_text(value: str, max_chars: int, strip: bool) -> str:
    """One cell: strip, cut, strip the cut end (the order the consumer reads it in)."""
    out = value.strip() if strip else value
    out = out[:max_chars]
    return out.rstrip() if strip else out


class TruncateChars:
    manifest = manifest(
        "truncate_chars",
        "mapper",
        "Cuts a text column to a number of characters (code points), stripping whitespace at both "
        "ends and at the cut, and records each row's length before the cut.",
        params={
            "column": {"type": "string", "minLength": 1, "title": "Column"},
            "max_chars": {"type": "integer", "minimum": 1, "title": "Maximum characters"},
            "strip": {"type": "boolean", "default": True, "title": "Strip whitespace"},
            "length_column": {
                "type": "string",
                "minLength": 1,
                "default": "original_chars",
                "title": "Column for the length before the cut",
            },
        },
        required=("column", "max_chars"),
    )

    def run(self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext) -> OperatorResult:
        column = str(params["column"])
        max_chars = int(params["max_chars"])
        strip = bool(param(params, "strip", True))
        length_column = str(param(params, "length_column", "original_chars"))
        if column not in batch.schema.names:
            raise refuse(
                "params_invalid", f"The input has no column {column!r}.", {"column": column}
            )
        if length_column in batch.schema.names:
            raise refuse(
                "params_invalid",
                f"The input already has a column {length_column!r}; name another length column.",
                {"length_column": length_column},
            )
        rows = batch.to_pylist()
        events: list[Any] = []
        lengths: list[int | None] = []
        cut = 0
        longest: int | None = None
        for row in rows:
            value = row[column]
            if value is None:
                lengths.append(None)
                continue
            text = str(value)
            lengths.append(len(text))
            longest = len(text) if longest is None else max(longest, len(text))
            new = truncate_text(text, max_chars, strip)
            if new != text:
                cut += 1
                pair = (row["_dw_row_key"], row["_dw_occurrence"])
                row[column] = new
                if ctx.column_roles.get(column) == ColumnRole.CONTENT:
                    event = ctx.change(
                        pair,
                        ctx.row_key(row),
                        "truncated",
                        f"{column} cut from {len(text)} to {len(new)} characters",
                        "original_chars",
                        float(len(text)),
                    )
                    row["_dw_row_key"] = event.new_row_key
                    row["_dw_occurrence"] = event.new_occurrence
                    events.append(event)
        output = pa.Table.from_pylist(rows, schema=batch.schema).append_column(
            length_column, pa.array(lengths, pa.int64())
        )
        return OperatorResult(
            output=output,
            events=events,
            report={"rows": len(rows), "rows_cut": cut, "max_original_chars": longest},
            output_roles={length_column: ColumnRole.METADATA},
        )
