"""Category ``curation``: profile, shortcut audit, leakage, contamination, TRL validation and the
warning levels (feature 004, FR-004.45; 010 FTID section 3.7).

Every read and run route has one tool. The three level WRITES are requests: each waits for the
operator's approval (``warning_level_write``; P-09 as amended 2026-11-07, ENH-006 G30) and needs a
reason. Run tools answer the stored report, an inline result, or a job ID to follow with
``dataworks_job_status``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..client import DataworksClient
from ..context import FILES, ID_PATTERN, JOB_FILES, READ, Limit, Page, ToolContext
from ..health_gate import gated_call

VersionId = Annotated[str, Field(description="Version ID.", pattern=ID_PATTERN)]
DatasetId = Annotated[str, Field(description="Dataset ID.", pattern=ID_PATTERN)]
Column = Annotated[str, Field(description="A column name.", min_length=1, max_length=255)]
OptionalColumn = Annotated[
    str | None, Field(description="A column name, or omit.", min_length=1, max_length=255)
]
Page0 = Annotated[int, Field(ge=0, le=1_000_000, description="Page number, from 0.")]
Limit100 = Annotated[int, Field(ge=1, le=100, description="Rows per page, at most 100.")]


def compact(body: dict[str, Any]) -> dict[str, Any]:
    """The body without unset fields, so the backend's own defaults apply."""
    return {k: v for k, v in body.items() if v is not None}


LevelMargin = Annotated[
    float,
    Field(
        description="The margin in percentage points: how far above the label-only baseline a "
        "column may score before the audit warns.",
        ge=0,
        lt=100,
    ),
]
FamilyKey = Annotated[
    str,
    Field(
        description="A model-family key as the preview shows it (lower case, digits, '.', '-', "
        "'_'), e.g. llama-3.1.",
        pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$",
    ),
]
PreviewModel = Annotated[
    str | None,
    Field(description="A model id to preview, or omit.", min_length=1, max_length=512),
]
AliasReason = Annotated[
    str,
    Field(
        description="Why: the operator reads it before approving and the alias history keeps it.",
        min_length=1,
        max_length=2000,
    ),
]
LevelReason = Annotated[
    str,
    Field(
        description="Why: the operator reads it before approving and the level's history keeps "
        "it (a column that tracks the concept, with its figures).",
        min_length=1,
        max_length=2000,
    ),
]


def register(mcp: MCPServer, client: DataworksClient, ctx: ToolContext) -> None:
    gate = ctx.gate

    @mcp.tool()
    async def dataworks_run_profile(
        version_id: VersionId,
        sample_size: Annotated[
            int | None, Field(gt=0, le=100_000, description="Profile a seeded sample of this size.")
        ] = None,
    ) -> Any:
        """Profile a version: counts, nulls, lengths, duplicates, clusters; figures that cannot be
        computed say why. Returns the stored or inline report, or a job ID."""
        return await gated_call(
            gate,
            JOB_FILES,
            lambda: client.post(
                f"/versions/{version_id}/profile", json_body={"sample_size": sample_size}
            ),
        )

    @mcp.tool()
    async def dataworks_run_version_check(
        version_id: VersionId,
        name: Annotated[
            str,
            Field(
                description="A check operator: dataworks_list_operators shows check: true.",
                pattern=ID_PATTERN,
            ),
        ],
        version: Annotated[
            str | None,
            Field(description="Its version; omit for the current one.", pattern=ID_PATTERN),
        ] = None,
        split: Annotated[
            str | None,
            Field(
                description="One split; omit for every split, read as one input.",
                min_length=1,
                max_length=255,
            ),
        ] = None,
        params: Annotated[dict[str, Any] | None, Field(description="Its parameters.")] = None,
    ) -> Any:
        """Run a check operator over EVERY row of a version, with no sample cap, and write nothing.
        Answers a job ID; dataworks_job_status's result carries verdict pass with rows_checked, or
        verdict refused with the refusal's code, message and details. A preview only reads a
        sample, so its pass proves nothing about the rest."""
        body = compact({"name": name, "version": version, "split": split, "params": params})
        return await gated_call(
            gate, JOB_FILES, lambda: client.post(f"/versions/{version_id}/checks", json_body=body)
        )

    @mcp.tool()
    async def dataworks_get_profile(version_id: VersionId) -> Any:
        """The newest stored profile of a version (404 profile_not_run when none)."""
        return await gated_call(gate, READ, lambda: client.get(f"/versions/{version_id}/profile"))

    @mcp.tool()
    async def dataworks_run_shortcut_audit(
        version_id: VersionId,
        label_column: OptionalColumn = None,
        text_baseline: Annotated[
            bool,
            Field(
                description="Also score the TEXT: TF-IDF + logistic regression and length-only "
                "AUROC on held-out folds, with a permuted-label control."
            ),
        ] = False,
        detail: Annotated[
            Literal["summary", "full"],
            Field(
                description="summary (default): every column's figure, control and verdict, "
                "without per-value tables and bins; full: everything."
            ),
        ] = "summary",
        group_folds_by: Annotated[
            str | None,
            Field(
                description="017, with text_baseline: also hold out each value of this column "
                "(genre) once and report that figure beside the stratified one.",
                max_length=255,
            ),
        ] = None,
        reference_version_id: Annotated[
            str | None,
            Field(
                description="017, with text_baseline: a version of the real concept, scored "
                "with this one at the same n.",
                pattern=ID_PATTERN,
            ),
        ] = None,
    ) -> Any:
        """Run the shortcut audit: does any metadata column predict the label on held-out folds,
        above chance and a permuted-label control? Omit label_column to use the labeler's. With
        text_baseline, also how well the wording alone and the length alone predict the label
        (result.text_baseline; AUROC 0.95 or more means a detector may learn wording, not the
        concept)."""
        body: dict[str, Any] = {"label_column": label_column}
        if text_baseline:
            body["text_baseline"] = True
        if group_folds_by is not None:
            body["group_folds_by"] = group_folds_by
        if reference_version_id is not None:
            body["reference_version_id"] = reference_version_id
        return await gated_call(
            gate,
            JOB_FILES,
            lambda: client.post(
                f"/versions/{version_id}/shortcut-audit", json_body=body, detail=detail
            ),
        )

    @mcp.tool()
    async def dataworks_get_shortcut_audit(
        version_id: VersionId,
        label_column: OptionalColumn = None,
        detail: Annotated[
            Literal["summary", "full"],
            Field(description="summary (default) leaves out per-value tables and bins."),
        ] = "summary",
    ) -> Any:
        """The stored audit with its warnings evaluated against the level in force now."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                f"/versions/{version_id}/shortcut-audit", label_column=label_column, detail=detail
            ),
        )

    @mcp.tool()
    async def dataworks_get_shortcut_cells(
        version_id: VersionId,
        column: Column,
        value: Annotated[str, Field(description="The value, as the audit names it.")],
        label: Column,
        page: Page0 = 0,
        limit: Limit100 = 30,
    ) -> Any:
        """Seeded sample rows of one (value x label) cell of the audit."""
        return await gated_call(
            gate,
            FILES,
            lambda: client.get(
                f"/versions/{version_id}/shortcut-audit/cells",
                column=column,
                value=value,
                label=label,
                page=page,
                limit=limit,
            ),
        )

    @mcp.tool()
    async def dataworks_run_leakage_check(
        version_id: VersionId,
        group_column: OptionalColumn = None,
        threshold: Annotated[
            float | None, Field(gt=0, le=1, description="Near-duplicate Jaccard threshold.")
        ] = None,
        against_version_ids: Annotated[
            list[Annotated[str, Field(pattern=ID_PATTERN)]] | None,
            Field(
                min_length=1,
                max_length=15,
                description="Also check this version's splits against these versions' splits, "
                "without building a concatenation. Their splits are the sides "
                "'<split>@<version id>'; pairs inside them are not reported.",
            ),
        ] = None,
    ) -> Any:
        """Find exact, near (MinHash) and group leakage across the version's splits, and with
        against_version_ids against other versions' splits. Each MinHash candidate is confirmed
        by its exact Jaccard (exact confirmation), and every near pair at or above the threshold
        is reported, so a repair from one report leaves nothing for a re-check. The result states
        recall_at_threshold: the chance a pair exactly at the threshold is found."""
        body: dict[str, Any] = {"group_column": group_column, "threshold": threshold}
        if against_version_ids:
            body["against_version_ids"] = against_version_ids
        return await gated_call(
            gate, JOB_FILES, lambda: client.post(f"/versions/{version_id}/leakage", json_body=body)
        )

    @mcp.tool()
    async def dataworks_get_leakage_report(version_id: VersionId) -> Any:
        """The newest stored leakage report: crossing pairs counted per split pair. Under
        near_pairs every_crossing_pair_exact/v2 each near pair's statistic is its exact Jaccard
        (the MinHash estimate is kept as estimate) and recall_at_threshold is stated; an older
        report is listed by dataworks_list_math_fix_reruns."""
        return await gated_call(gate, READ, lambda: client.get(f"/versions/{version_id}/leakage"))

    @mcp.tool()
    async def dataworks_get_leakage_pairs(
        version_id: VersionId, page: Page0 = 0, limit: Limit100 = 50
    ) -> Any:
        """One page of the leakage report's crossing pairs, with excerpts."""
        return await gated_call(
            gate,
            FILES,
            lambda: client.get(f"/versions/{version_id}/leakage/pairs", page=page, limit=limit),
        )

    @mcp.tool()
    async def dataworks_run_contamination_check(
        version_id: VersionId,
        benchmark_source_ids: Annotated[
            list[str] | None,
            Field(max_length=20, description="Benchmark source IDs (feature 001)."),
        ] = None,
        n: Annotated[int | None, Field(ge=3, le=50, description="Word n-gram size.")] = None,
        benchmark_version_ids: Annotated[
            list[str] | None,
            Field(
                min_length=1,
                max_length=15,
                description="Versions as benchmarks, each pinned at the rows its files hold now "
                "(feature 026).",
            ),
        ] = None,
        n_min: Annotated[
            int | None,
            Field(ge=8, le=50, description="Measure a row shorter than n at its own length."),
        ] = None,
    ) -> Any:
        """Measure word n-gram overlap with benchmarks: sources imported at pinned revisions,
        and/or versions pinned at their logical digest (at least one benchmark)."""
        body: dict[str, Any] = {"benchmark_source_ids": benchmark_source_ids or [], "n": n}
        if benchmark_version_ids is not None:
            body["benchmark_version_ids"] = benchmark_version_ids
        if n_min is not None:
            body["n_min"] = n_min
        return await gated_call(
            gate,
            JOB_FILES,
            lambda: client.post(f"/versions/{version_id}/contamination", json_body=body),
        )

    @mcp.tool()
    async def dataworks_get_contamination(version_id: VersionId) -> Any:
        """The newest stored contamination report."""
        return await gated_call(
            gate, READ, lambda: client.get(f"/versions/{version_id}/contamination")
        )

    @mcp.tool()
    async def dataworks_validate_trl(
        version_id: VersionId,
        target_type: Annotated[str, Field(description="sft, dpo, kto, grpo_prompt or prm.")],
    ) -> Any:
        """Check a version against the TRL trainer's column contract; rules that could not be
        evaluated are listed as not checked, never as passed."""
        return await gated_call(
            gate,
            FILES,
            lambda: client.post(
                f"/versions/{version_id}/trl-validation", json_body={"target_type": target_type}
            ),
        )

    @mcp.tool()
    async def dataworks_get_warning_levels() -> Any:
        """The global shortcut warning level and its history. An agent changes a level only by
        asking: dataworks_request_global_warning_level and dataworks_request_warning_level wait
        for the operator."""
        return await gated_call(gate, READ, lambda: client.get("/settings/shortcut-level"))

    @mcp.tool()
    async def dataworks_request_warning_level(
        dataset_id: DatasetId, margin_pp: LevelMargin, reason: LevelReason
    ) -> Any:
        """Ask the operator to set a dataset's shortcut-audit warning level (P-09 as amended
        2026-11-07). ALWAYS returns a pending approval (warning_level_write): poll
        dataworks_get_approval_status. Approved, the change is recorded as the operator's, with
        your reason and the approval named. A level changes every check on the dataset; to
        settle one set's column, declaring it a label source is narrower when the label truly
        comes from it."""
        body = {"margin_pp": margin_pp, "reason": reason}
        return await gated_call(
            gate, READ, lambda: client.put(f"/datasets/{dataset_id}/shortcut-level", body)
        )

    @mcp.tool()
    async def dataworks_request_warning_level_clear(
        dataset_id: DatasetId, reason: LevelReason
    ) -> Any:
        """Ask the operator to clear a dataset's warning level, so it takes the global default
        again. ALWAYS returns a pending approval (warning_level_write)."""
        return await gated_call(
            gate,
            READ,
            lambda: client.delete(
                f"/datasets/{dataset_id}/shortcut-level", json_body={"reason": reason}
            ),
        )

    @mcp.tool()
    async def dataworks_request_global_warning_level(
        margin_pp: LevelMargin, reason: LevelReason
    ) -> Any:
        """Ask the operator to set the global shortcut-audit warning level, which every dataset
        without its own takes. ALWAYS returns a pending approval (warning_level_write)."""
        body = {"margin_pp": margin_pp, "reason": reason}
        return await gated_call(gate, READ, lambda: client.put("/settings/shortcut-level", body))

    @mcp.tool()
    async def dataworks_get_dataset_warning_level(dataset_id: DatasetId) -> Any:
        """A dataset's effective warning level, its source and its override history."""
        return await gated_call(
            gate, READ, lambda: client.get(f"/datasets/{dataset_id}/shortcut-level")
        )

    @mcp.tool()
    async def dataworks_get_model_families(model_id: PreviewModel = None) -> Any:
        """The operator's model-family alias table (TD-027-1): the aliases in force, their history
        and, given model_id, a preview of the family key that id gives with and without them.
        Judge independence refuses a judge of a generator's family AFTER these aliases. An agent
        changes the table only by asking: dataworks_request_model_family_alias and
        dataworks_request_model_family_alias_clear wait for the operator."""
        return await gated_call(
            gate, READ, lambda: client.get("/settings/model-families", model_id=model_id)
        )

    @mcp.tool()
    async def dataworks_request_model_family_alias(
        key: FamilyKey, family: FamilyKey, reason: AliasReason
    ) -> Any:
        """Ask the operator to treat the family key `key` as the family `family` in every
        judge-independence decision (read a model's key with dataworks_get_model_families'
        model_id preview). ALWAYS returns a pending approval (family_alias_write): poll
        dataworks_get_approval_status. Approved, the alias is recorded as the operator's, with your
        reason and the approval named."""
        body = {"family": family, "reason": reason}
        return await gated_call(
            gate, READ, lambda: client.put(f"/settings/model-families/{key}", body)
        )

    @mcp.tool()
    async def dataworks_request_model_family_alias_clear(
        key: FamilyKey, reason: AliasReason
    ) -> Any:
        """Ask the operator to clear the alias of the family key `key`, so it is its own family
        again; the history keeps the clear. ALWAYS returns a pending approval
        (family_alias_write)."""
        return await gated_call(
            gate,
            READ,
            lambda: client.delete(f"/settings/model-families/{key}", json_body={"reason": reason}),
        )

    @mcp.tool()
    async def dataworks_list_benchmarks(page: Page = 1, limit: Limit = 50) -> Any:
        """The benchmark catalogue (T-14): pinned revisions and whether each is imported."""
        return await gated_call(
            gate, READ, lambda: client.get("/curation/benchmarks", page=page, limit=limit)
        )
