"""Category ``jlens``: J-Lens sets (feature 026; FTDD §5.3; FR-026.16, .17, .37, .39).

Each tool is ONE ``DataworksClient`` call to a ``/api/v1/jlens`` route (``EXPECTED_CALLS``). The
overlap check never refuses a publish: it states what it found, and a set's detail names the
decontaminate steps that would remove it. The send is the one integration tool here: with no
miWorkbench configured it answers ``mistudio_not_configured`` and everything else still works
(publish to the Hub; miWorkbench imports from there). No tool adds an approval action (FR-026.41).

The fitting corpus is planned and built from a built-in recipe per model (FR-026.11): the plan is a
dry run (the band and its basis, the rows inside it against the 100-row floor, every refusal); the
build saves the recipe (the same id for the same parameters) and starts the build.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..client import DataworksClient
from ..context import (
    FILES,
    ID_PATTERN,
    JOB_FILES,
    MODEL_ID_PATTERN,
    READ,
    Limit,
    Page,
    ToolContext,
)
from ..health_gate import gated_call

VersionId = Annotated[str, Field(description="A version id.", pattern=ID_PATTERN)]
EvalIds = Annotated[
    list[str],
    Field(
        min_length=1,
        max_length=15,
        description="The evaluation versions to check the fitting version against (1 - 15).",
    ),
]
InputRefs = Annotated[
    list[dict[str, str]],
    Field(
        min_length=1,
        max_length=16,
        description='The inputs: {"kind": "source", "source_id": ...} or {"kind": "version", '
        '"version_id": ...} (1 - 16).',
    ),
]
FitModel = Annotated[
    str,
    Field(
        pattern=MODEL_ID_PATTERN,
        description="The model the corpus fits (a repository id with a built-in recipe).",
    ),
]
FitN = Annotated[
    int | None, Field(ge=1, description="Rows in the corpus (at least 100; default the recipe's).")
]
FitSeed = Annotated[
    int | None, Field(ge=0, description="The sample's seed (default the recipe's).")
]
FitCap = Annotated[
    float | None, Field(ge=0, le=1, description="The cap on concept rows, 0 - 1 (default 0.10).")
]
FitBand = Annotated[
    dict[str, Any] | None,
    Field(
        description="The operator's band, used only when miWorkbench serves none: {min_chars, "
        "max_chars, reason, reference, tokenizer_revision?}. One that differs from miWorkbench's "
        "measured band is refused jlens_band_conflict."
    ),
]
OverlapWith = Annotated[
    list[str] | None,
    Field(max_length=15, description="Evaluation versions the overlap check will name (0 - 15)."),
]
SET_KINDS = (
    "fit_corpus, minimal_pairs, watchlist_calibration, control_vocabulary, annotation_features, "
    "annotation_labels or replication_eval"
)


def register(mcp: MCPServer, client: DataworksClient, ctx: ToolContext) -> None:
    gate = ctx.gate

    @mcp.tool()
    async def dataworks_run_jlens_overlap(
        fit_version_id: VersionId,
        eval_version_ids: EvalIds,
        near_threshold: Annotated[
            float | None, Field(gt=0, le=1, description="Near-duplicate similarity, 0 - 1.")
        ] = None,
        n: Annotated[int | None, Field(ge=3, le=50, description="Word n-gram size.")] = None,
        n_min: Annotated[
            int | None,
            Field(ge=3, le=50, description="Shortest evaluation row measured at its own length."),
        ] = None,
    ) -> Any:
        """Run the fitting/evaluation overlap check: exact and near duplicates (a leakage check of
        the fitting version against the evaluation versions) and containment (each evaluation
        version's contamination against the fitting version, N adapted to each row's length).
        Answers each report and the overlap block as it reads now; 202 while a job runs."""
        body = {
            "fit_version_id": fit_version_id,
            "eval_version_ids": eval_version_ids,
            "near_threshold": near_threshold,
            "n": n,
            "n_min": n_min,
        }
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/jlens/overlap", json_body=body)
        )

    @mcp.tool()
    async def dataworks_get_jlens_overlap(
        fit_version_id: VersionId,
        eval_version_ids: Annotated[
            list[str] | None,
            Field(
                max_length=15,
                description="Evaluation versions (default: those the fitting recipe declared).",
            ),
        ] = None,
    ) -> Any:
        """The overlap block of a fitting version: ``checked`` with exact, near, containment and
        unmeasured counts, or ``not_checked`` when a report is missing or its pinned rows moved."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/jlens/overlap", fit_version_id=fit_version_id, eval_version_ids=eval_version_ids
            ),
        )

    @mcp.tool()
    async def dataworks_list_jlens_sets(
        model_id: Annotated[
            str | None, Field(min_length=1, description="Only sets for this model.")
        ] = None,
        set_kind: Annotated[
            str | None, Field(min_length=1, description=f"Only this kind: {SET_KINDS}.")
        ] = None,
        page: Page = 1,
        limit: Limit = 50,
    ) -> Any:
        """The J-Lens sets on the shelf (versions whose splits carry a J-Lens mark), newest
        first, one page with the total."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/jlens/sets", model_id=model_id, set_kind=set_kind, page=page, limit=limit
            ),
        )

    @mcp.tool()
    async def dataworks_get_jlens_set(version_id: VersionId) -> Any:
        """One J-Lens set: its mark per split, the overlap state, the caveats a publish would
        carry now, its latest publish, and the decontaminate steps that would remove an overlap."""
        return await gated_call(gate, READ, lambda: client.get(f"/jlens/sets/{version_id}"))

    @mcp.tool()
    async def dataworks_send_fit_corpus(version_id: VersionId) -> Any:
        """Ask miWorkbench to download a published, non-sensitive fitting corpus at its publish
        commit. Without miWorkbench configured: ``mistudio_not_configured`` (publish to the Hub
        and import it in miWorkbench instead)."""
        return await gated_call(gate, FILES, lambda: client.post(f"/jlens/sets/{version_id}/send"))

    def _fit_body(
        model_id: str,
        inputs: list[dict[str, str]],
        n: int | None,
        seed: int | None,
        concept_share_cap: float | None,
        band: dict[str, Any] | None,
        overlap_with: list[str] | None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"model_id": model_id, "inputs": inputs}
        for key, value in (
            ("n", n),
            ("seed", seed),
            ("concept_share_cap", concept_share_cap),
            ("band", band),
            ("overlap_with", overlap_with),
        ):
            if value is not None:
                body[key] = value
        return body

    @mcp.tool()
    async def dataworks_plan_fit_corpus(
        model_id: FitModel,
        inputs: InputRefs,
        n: FitN = None,
        seed: FitSeed = None,
        concept_share_cap: FitCap = None,
        band: FitBand = None,
        overlap_with: OverlapWith = None,
    ) -> Any:
        """Dry run of a J-Lens fitting corpus from the model's built-in recipe: the character band
        and where it came from (the recipe's fit default, miWorkbench's measurement, or your
        entry), the rows inside it against the 100-row floor, and every refusal a build would
        meet (``buildable``). Writes nothing. No measured band for the model:
        ``jlens_band_unmeasured`` with the next step."""
        body = _fit_body(model_id, inputs, n, seed, concept_share_cap, band, overlap_with)
        return await gated_call(
            gate, FILES, lambda: client.post("/jlens/fit-corpus/plan", json_body=body)
        )

    @mcp.tool()
    async def dataworks_build_fit_corpus(
        model_id: FitModel,
        inputs: InputRefs,
        dataset_id: Annotated[
            str, Field(pattern=ID_PATTERN, description="The dataset to build into.")
        ],
        n: FitN = None,
        seed: FitSeed = None,
        concept_share_cap: FitCap = None,
        band: FitBand = None,
        overlap_with: OverlapWith = None,
    ) -> Any:
        """Build a J-Lens fitting corpus: saves the model's built-in recipe with these parameters
        and its band (the same parameters give the same recipe and, built again, the same
        version), then starts the build (202 with the job; 200 with the version an identical
        request built). Poll dataworks_job_status; then dataworks_run_jlens_overlap."""
        body = {
            **_fit_body(model_id, inputs, n, seed, concept_share_cap, band, overlap_with),
            "dataset_id": dataset_id,
        }
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/jlens/fit-corpus", json_body=body)
        )
