"""The J-Lens set splits (feature 026, FR-026.25, .26, .30; FTASKS 14.1, 15.2).

Two ``selector`` operators with the ``assign_split`` effect, as ``split`` is (they write
``_dw_split``, emit ``split_assigned`` per changed row and declare ``split_roles`` for finalize):

``jlens_single_split@1``
    every row into one named split, not held out (a control vocabulary's ``control``).
    ``split@1`` needs at least two split names, so it cannot say this.

``jlens_calibration_split@1``
    a watchlist calibration set (FR-026.25): rows whose ``source_kind`` is ``real_usage_session``
    go to ``real_usage_session``, ``real_usage_synthetic`` to ``real_usage_synthetic`` (each its own
    split, so a session row never mixes with synthetic ones, D39), and every other row is drawn,
    stratified on the label and seeded by the step, into ``threshold_fit`` and ``held_out`` (held
    out, ``held_out_fraction`` of them). A ``source_kind`` outside the five named values is refused
    ``source_kind_unknown``; finalize proves the separation again over the written files
    (``services/jlens/calibration.check_separation``, control M-18).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from ....services.curation.split_plan import SplitRefusal, SplitSpec, plan_split
from ...context import RunContext
from ...protocol import OperatorResult
from .common import key_order, manifest, read_all_or_empty, refuse, text_column

SPLIT = "_dw_split"
ORIGIN = "_dw_origin"
#: FR-026.25: the values of a calibration set's ``source_kind`` column
SOURCE_KINDS: tuple[str, ...] = (
    "evaluation_suite",
    "real_usage_session",
    "real_usage_synthetic",
    "realism_edit",
    "other",
)
REAL_USAGE: tuple[str, ...] = ("real_usage_session", "real_usage_synthetic")
CALIBRATION_SPLITS: tuple[str, ...] = ("threshold_fit", "held_out", *REAL_USAGE)
SPLIT_NAME = {"type": "string", "minLength": 1, "pattern": "^[A-Za-z0-9_.-]{1,64}$"}


def _assign(
    table: pa.Table, names: list[str], ctx: RunContext, why: list[str]
) -> tuple[pa.Table, list[Any]]:
    current = (
        [None if v is None else str(v) for v in table.column(SPLIT).to_pylist()]
        if SPLIT in table.schema.names
        else [None] * table.num_rows
    )
    keys = table.column("_dw_row_key").to_pylist()
    occ = table.column("_dw_occurrence").to_pylist()
    events = [
        ctx.assign_split((keys[i], occ[i]), names[i], "split_assigned", why[i])
        for i in range(table.num_rows)
        if current[i] != names[i]
    ]
    column = pa.array(names, pa.string())
    if SPLIT in table.schema.names:
        out = table.set_column(table.schema.get_field_index(SPLIT), SPLIT, column)
    else:
        out = table.append_column(SPLIT, column)
    return out, events


def _role(held_out: bool) -> dict[str, Any]:
    return {"held_out": held_out, "fraction": None, "stratify_by": [], "group_column": None}


class JlensSingleSplit:
    manifest = manifest(
        "jlens_single_split",
        "selector",
        "Puts every row into one named split, not held out (a J-Lens control vocabulary).",
        scope="dataset",
        params={"split": {**SPLIT_NAME, "title": "Split"}},
        required=("split",),
    )

    def run(self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext) -> OperatorResult:
        name = str(params["split"])
        table = read_all_or_empty(ctx, batch)
        if table.num_rows:
            table = key_order(table)
        out, events = _assign(
            table, [name] * table.num_rows, ctx, [f"every row to {name}"] * table.num_rows
        )
        return OperatorResult(
            output=out,
            events=events,
            report={"split_roles": {name: _role(False)}, "counts_by_split": {name: out.num_rows}},
        )


class JlensCalibrationSplit:
    manifest = manifest(
        "jlens_calibration_split",
        "selector",
        "Splits a watchlist calibration set: real-usage session and synthetic rows each to their "
        "own split, the rest stratified on the label into threshold_fit and held_out (held out).",
        scope="dataset",
        params={
            "source_kind_column": {
                "type": "string",
                "minLength": 1,
                "default": "source_kind",
                "title": "Source kind column",
            },
            "label_column": {"type": "string", "minLength": 1, "title": "Label column"},
            "held_out_fraction": {
                "type": "number",
                "exclusiveMinimum": 0,
                "exclusiveMaximum": 1,
                "default": 0.3,
                "title": "Held-out share of the other rows",
            },
        },
        required=("label_column",),
    )

    def run(self, batch: pa.Table, params: Mapping[str, Any], ctx: RunContext) -> OperatorResult:
        kind_column = str(params.get("source_kind_column") or "source_kind")
        label_column = str(params["label_column"])
        fraction = float(params.get("held_out_fraction", 0.3))
        table = read_all_or_empty(ctx, batch)
        if table.num_rows:
            table = key_order(table)
        for column in (kind_column, label_column):
            if column not in table.schema.names:
                raise refuse(
                    "target_columns_missing",
                    f"The input has no column {column!r}.",
                    {"column": column},
                )
        kinds = [None if v is None else str(v) for v in text_column(table, kind_column)]
        unknown = sorted({str(k) for k in kinds if k not in SOURCE_KINDS})
        if unknown:
            raise refuse(
                "source_kind_unknown",
                f"source_kind {unknown[0]!r} is not one of {list(SOURCE_KINDS)}.",
                {"values": unknown[:20], "allowed": list(SOURCE_KINDS)},
            )
        rest = [i for i, k in enumerate(kinds) if k not in REAL_USAGE]
        labels = text_column(table, label_column)
        origins = (
            [None if v is None else str(v) for v in table.column(ORIGIN).to_pylist()]
            if ORIGIN in table.schema.names
            else [None] * table.num_rows
        )
        names: list[str] = [str(k) if k in REAL_USAGE else "" for k in kinds]
        if rest:
            specs = [
                SplitSpec("threshold_fit", 1.0 - fraction, False),
                SplitSpec("held_out", fraction, True),
            ]
            try:
                plan = plan_split(
                    ["" if labels[i] is None else str(labels[i]) for i in rest],
                    None,
                    [origins[i] for i in rest],
                    specs,
                    ctx.step_seed,
                )
            except SplitRefusal as exc:
                raise refuse(exc.code, exc.message, exc.details) from None
            for i, name in zip(rest, plan.names(), strict=True):
                names[i] = name
        why = [f"source_kind {kinds[i]} to {names[i]}" for i in range(table.num_rows)]
        out, events = _assign(table, names, ctx, why)
        counts: dict[str, int] = {}
        for name in names:
            counts[name] = counts.get(name, 0) + 1
        roles = {
            "threshold_fit": _role(False),
            "held_out": _role(True),
            "real_usage_session": _role(False),
            "real_usage_synthetic": _role(False),
        }
        return OperatorResult(
            output=out,
            events=events,
            report={"split_roles": roles, "counts_by_split": counts, "held_out_fraction": fraction},
        )
