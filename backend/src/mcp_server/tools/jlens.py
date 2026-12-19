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
            Field(ge=8, le=50, description="Shortest evaluation row measured at its own length."),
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

    # --- phase 3: the token check (FR-026.23) ----------------------------------------------------

    @mcp.tool()
    async def dataworks_run_jlens_token_check(version_id: VersionId) -> Any:
        """Check that a minimal-pairs set's concept and answer strings (or a control vocabulary's
        strings) are single tokens of the set's model: one miWorkbench call per 32 strings,
        stored as a report the set's mark carries. Without miWorkbench, its route or the model it
        answers ``not_measured`` with the reason; nothing refuses."""
        return await gated_call(
            gate, READ, lambda: client.post(f"/jlens/sets/{version_id}/token-check")
        )

    @mcp.tool()
    async def dataworks_get_jlens_token_check(version_id: VersionId) -> Any:
        """The newest stored token check of a set: per string, single token or not, and its id.
        None yet: ``jlens_token_check_not_run`` naming dataworks_run_jlens_token_check."""
        return await gated_call(
            gate, READ, lambda: client.get(f"/jlens/sets/{version_id}/token-check")
        )

    # --- phase 4: calibration sets and control vocabularies (FR-026.25 - .30) --------------------

    @mcp.tool()
    async def dataworks_build_watchlist_calibration_set(
        dataset_id: Annotated[str, Field(pattern=ID_PATTERN, description="The dataset.")],
        input_version_id: VersionId,
        model_id: FitModel,
        watchlist: Annotated[
            dict[str, Any] | None,
            Field(description="The miWorkbench watchlist document (mistudio.jspace-watchlist/v1)."),
        ] = None,
        watchlist_name: Annotated[
            str | None,
            Field(min_length=1, description="The watchlist's name, when not a document."),
        ] = None,
        scoring_definition: Annotated[
            str | None, Field(min_length=1, description="Its scoring definition, with the name.")
        ] = None,
        subject_model: Annotated[
            str | None, Field(min_length=1, description="The model the rows are about.")
        ] = None,
        judge_label_run_ids: Annotated[
            list[str] | None, Field(max_length=8, description="Judge label runs to record (0 - 8).")
        ] = None,
        held_out_fraction: Annotated[
            float | None, Field(gt=0, lt=1, description="The held-out share (default 0.3).")
        ] = None,
        seed: Annotated[int | None, Field(ge=0, description="The split's seed.")] = None,
    ) -> Any:
        """Build a watchlist calibration set from a labelled version (``label``, ``source_kind``,
        ``label_origin``): splits threshold_fit, held_out (every row human-labelled) and the
        real-usage splits. Answers the build (202 with the job) and the realism-edit rubric id."""
        body: dict[str, Any] = {
            "dataset_id": dataset_id,
            "input_version_id": input_version_id,
            "model_id": model_id,
        }
        for key, value in (
            ("watchlist", watchlist),
            ("watchlist_name", watchlist_name),
            ("scoring_definition", scoring_definition),
            ("subject_model", subject_model),
            ("judge_label_run_ids", judge_label_run_ids),
            ("held_out_fraction", held_out_fraction),
            ("seed", seed),
        ):
            if value is not None:
                body[key] = value
        return await gated_call(
            gate,
            JOB_FILES,
            lambda: client.post("/jlens/watchlist-calibration-sets", json_body=body),
        )

    @mcp.tool()
    async def dataworks_build_control_vocabulary(
        dataset_id: Annotated[str, Field(pattern=ID_PATTERN, description="The dataset.")],
        model_id: FitModel,
        strings: Annotated[
            list[str] | None, Field(max_length=100_000, description="A typed list of strings.")
        ] = None,
        source_id: Annotated[
            str | None, Field(pattern=ID_PATTERN, description="An uploaded source with `token`.")
        ] = None,
        watchlist: Annotated[
            dict[str, Any] | None, Field(description="A watchlist document (its concepts' tokens).")
        ] = None,
    ) -> Any:
        """Build a control vocabulary (one split ``control``) from exactly one of a typed list, an
        uploaded source or a watchlist document. Then dataworks_run_jlens_token_check."""
        body: dict[str, Any] = {"dataset_id": dataset_id, "model_id": model_id}
        for key, value in (
            ("strings", strings),
            ("source_id", source_id),
            ("watchlist", watchlist),
        ):
            if value is not None:
                body[key] = value
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/jlens/control-vocabularies", json_body=body)
        )

    # --- phase 5: annotation sets (FR-026.31 - .35) -------------------------------------------

    @mcp.tool()
    async def dataworks_import_annotation_features(
        dataset_id: Annotated[str, Field(pattern=ID_PATTERN, description="The dataset.")],
        rows: Annotated[
            list[dict[str, Any]] | None,
            Field(
                min_length=1,
                max_length=100_000,
                description="Upload: the feature rows, every one of the sixteen columns.",
            ),
        ] = None,
        sae_id: Annotated[
            str | None,
            Field(min_length=1, description="Pull: the SAE whose rows miWorkbench serves."),
        ] = None,
        model_id: Annotated[
            str | None, Field(min_length=1, description="Refuse rows for any other model.")
        ] = None,
        subject_model: Annotated[
            str | None, Field(min_length=1, description="The model the labels describe.")
        ] = None,
    ) -> Any:
        """Build an annotation features set (one split ``features``) from uploaded ``rows`` (works
        without miWorkbench) or by pulling ``sae_id`` from miWorkbench, paged to its total. A
        miWorkbench that does not serve the needed fields is refused
        ``jlens_annotation_fields_not_served`` before any page. A row whose lens is not gated open
        needs an override record for the same lens. A pulled row with no J-lens (gate ``no_lens``
        or ``lens_missing``) is skipped and counted in ``skipped.by_reason``; a pull with nothing
        left refuses ``jlens_pull_all_lensless``. ``rubric_ids`` names the built-in judge rubrics
        (``label_agreement``, ``readout_class``) to start each judge label run with."""
        body: dict[str, Any] = {"dataset_id": dataset_id}
        for key, value in (
            ("rows", rows),
            ("sae_id", sae_id),
            ("model_id", model_id),
            ("subject_model", subject_model),
        ):
            if value is not None:
                body[key] = value
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/jlens/annotation-features", json_body=body)
        )

    @mcp.tool()
    async def dataworks_start_annotation_judging(
        features_version_id: VersionId,
        judge_label_run_ids: Annotated[
            list[str],
            Field(min_length=2, max_length=8, description="Completed judge runs (2 - 8)."),
        ],
        families: Annotated[
            list[str],
            Field(min_length=2, max_length=8, description="Each judge's model family, in order."),
        ],
    ) -> Any:
        """Bind two or more completed judge label runs over one features version (start them with
        dataworks_start_label_run, passing subject_model and the import's
        ``rubric_ids.label_agreement``) and aggregate them. The families must
        differ (``jlens_judges_same_family``). Answers the aggregate run and the independence
        warnings (a judge that is the subject model or a row's existing labeler); never refused
        for those."""
        body = {
            "features_version_id": features_version_id,
            "judge_label_run_ids": judge_label_run_ids,
            "families": families,
        }
        return await gated_call(
            gate, READ, lambda: client.post("/jlens/annotation-runs", json_body=body)
        )

    @mcp.tool()
    async def dataworks_create_annotation_queues(
        labels_version_id: VersionId,
        label_run_id: Annotated[
            str, Field(pattern=ID_PATTERN, description="The run whose labels are reviewed.")
        ],
        sample: Annotated[
            int | None, Field(ge=1, le=5000, description="Rows per class and gold rows (25).")
        ] = None,
        seed: Annotated[int | None, Field(ge=0, description="The draw's seed.")] = None,
        question: Annotated[
            str | None, Field(min_length=1, description="The gold queue's question.")
        ] = None,
        label_set: Annotated[
            list[str] | None, Field(min_length=2, max_length=64, description="Gold labels.")
        ] = None,
    ) -> Any:
        """Create four review queues over an annotation labels set in one call: judges disagree,
        lexical disagree, stratified by workspace class, and a gold queue."""
        body: dict[str, Any] = {
            "labels_version_id": labels_version_id,
            "label_run_id": label_run_id,
        }
        for key, value in (
            ("sample", sample),
            ("seed", seed),
            ("question", question),
            ("label_set", label_set),
        ):
            if value is not None:
                body[key] = value
        return await gated_call(
            gate, READ, lambda: client.post("/jlens/annotation-queues", json_body=body)
        )

    @mcp.tool()
    async def dataworks_build_annotation_labels(
        dataset_id: Annotated[str, Field(pattern=ID_PATTERN, description="The dataset.")],
        features_version_id: VersionId,
        judge_label_run_ids: Annotated[
            list[str], Field(min_length=1, max_length=8, description="The judge runs (1 - 8).")
        ],
        aggregate_run_id: Annotated[
            str | None, Field(pattern=ID_PATTERN, description="The aggregate run, if any.")
        ] = None,
    ) -> Any:
        """Build the annotation labels set (one split ``labels``): each judge's verdict, the
        aggregate (else the majority), the reviewed label and the four gate columns. Rows that
        passed their gate by override give the version the amber ``jlens_lens_ungated`` caveat."""
        body: dict[str, Any] = {
            "dataset_id": dataset_id,
            "features_version_id": features_version_id,
            "judge_label_run_ids": judge_label_run_ids,
        }
        if aggregate_run_id is not None:
            body["aggregate_run_id"] = aggregate_run_id
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/jlens/annotation-labels", json_body=body)
        )
