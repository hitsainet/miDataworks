"""Category ``detector_sets``: feature 009's detector sets, sends to miWorkbench and probe results
(009 FR-009.72 - FR-009.76; 010 FTID sections 3.7, 3.8).

``dataworks_send_detector_set`` ALWAYS waits for the operator when an agent calls it (``hub_push``,
P-06): one approval covers the whole send. ``dataworks_create_reproduction_link`` waits too
(``gate_target_write``): a link sets the target the reproduction gate compares against, as a
calibration gate target does (S3-08), while a reward mark or an agreement report only records.
Every other tool runs at once. A reward-marked probe
never appears among a result's evaluations (FR-009.70).

``POST /detector-sends/{id}/cancel`` has no tool: ``dataworks_cancel_job`` reaches the same
cancellation. There is no ``dataworks_run_detector_operator`` (retired 2026-10-16, operator decision
D6): agents run 009's detector operators with ``dataworks_save_recipe`` and
``dataworks_build_version`` (``docs/detector-sets.md``, "Detector operators from an agent").

Tools reach the backend over HTTP only (ADR-016; ``test_mcp_tools_stay_on_http``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..client import DataworksClient, DataworksError
from ..context import (
    BEHAVIOUR_KEY_PATTERN,
    FILES,
    ID_PATTERN,
    JOB,
    JOB_FILES,
    READ,
    ArchitectureFilter,
    BehaviourFilter,
    Limit,
    Page,
    ToolContext,
)
from ..health_gate import gated_call

SetId = Annotated[str, Field(description="Detector set ID, dts_...", pattern=ID_PATTERN)]
SendId = Annotated[str, Field(description="Detector-set send ID, dsn_...", pattern=ID_PATTERN)]
SetName = Annotated[
    str,
    Field(description="Lower case, digits and hyphens.", pattern=r"^[a-z0-9][a-z0-9-]{0,99}$"),
]
Roles = Annotated[
    list[dict[str, Any]],
    Field(
        description=(
            "Roles: each {role: train|id_test|ood_eval|calibration_negatives|extra_eval, version_id, split, "
            "input_column (text, or chat messages: lengths and lexical checks read the message "
            "contents), label_column, label_mapping: {value: positive|negative|excluded} (a "
            'boolean label\'s values are the lower-case keys "true" and "false"), '
            "pair_column?, label_source_columns? (columns the label was computed from; D-3's "
            "shortcut audit excludes and reports them), negatives_basis? (required for "
            "calibration_negatives: {kind: labeler_filtered, labeler_identity_hash, rule} | "
            "{kind: human_labelled, label_column, negative_values, labelled_by, rule} | "
            "{kind: assumed_negative, screen?: [{name, version, sha256}], second_opinion?: "
            "{sample_rows, estimated_positive_rate, label_run_id?}}; a behaviour's set names the "
            "screen or the second-opinion sample), display_name?}. "
            "Exactly one train, id_test and calibration_negatives; one or more ood_eval; zero or more "
            "extra_eval (an extra evaluation view such as a human-graded test set: registered "
            "eval, in_distribution, never counted toward rung 2; D-4 refuses it only against "
            "train). "
            'A null label value is mapped by the key "None".'
        ),
        max_length=32,
    ),
]
MonitoredRef = Annotated[
    dict[str, Any] | None,
    Field(
        description=(
            "The text the probe will monitor: {kind: role, role_index} or {kind: version, "
            "version_id, split, column}. Default: the first out-of-distribution role."
        )
    ),
]


# --- minimal pairs (types and body; the tools are registered in ``register``) ---------------

ChainId = Annotated[str, Field(description="Minimal-pair chain ID, mpc_...", pattern=ID_PATTERN)]


def _chain_body(
    input_version_id: str,
    text_column: str,
    seed_splits: list[str],
    sample_size: int,
    respond_template_id: str,
    rubric_id: str,
    flip_from: str,
    flip_to: str,
    seed: int | None,
    generator_setting: dict[str, Any] | None,
    judge_field: str | None,
    judge_seed: int | None,
    max_edit_chars: int | None,
    max_edit_words: int | None,
    concept_mode: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "input_version_id": input_version_id,
        "text_column": text_column,
        "seed_splits": seed_splits,
        "sample_size": sample_size,
        "respond_template_id": respond_template_id,
        "rubric_id": rubric_id,
        "flip_from": flip_from,
        "flip_to": flip_to,
        "seed": seed,
        "generator_setting": generator_setting,
        "judge_field": judge_field,
        "judge_seed": judge_seed,
        "max_edit_chars": max_edit_chars,
        "max_edit_words": max_edit_words,
        "concept_mode": concept_mode,
    }
    return {k: v for k, v in body.items() if v is not None}


VersionArg = Annotated[str, Field(description="Version holding the seed rows.", pattern=ID_PATTERN)]
TextColumn = Annotated[
    str, Field(description="The text column each seed is edited in.", min_length=1)
]
SeedSplits = Annotated[
    list[str], Field(description="Splits to draw seeds from (never held out).", min_length=1)
]
SampleSize = Annotated[int, Field(description="Seed rows to edit.", ge=1, le=100_000)]
Template = Annotated[
    str,
    Field(
        description="A respond template asking for the minimal flip (clone minimal-pair-v1).",
        pattern=ID_PATTERN,
    ),
]
RubricArg = Annotated[
    str, Field(description="The judge's rubric, pinned by ID.", pattern=ID_PATTERN)
]
FlipFrom = Annotated[str, Field(description="The verdict the judge must give the seed.")]
FlipTo = Annotated[str, Field(description="The verdict the judge must give the counterpart.")]
OptSeed = Annotated[int | None, Field(description="Seed for the seed draw.", ge=0)]
Generator = Annotated[
    dict[str, Any] | None,
    Field(
        description='Generator steering: {"kind": "none"} (default), a profile, inline, or '
        '{"kind": "jlens", "profile_id": "jp_..."} (a J-Lens profile active in miServer).'
    ),
]
ConceptModeArg = Annotated[
    dict[str, Any] | None,
    Field(
        description="J-Lens concept mode (026): {model_id, concept_column, answer_column, "
        "concept_b_column, answer_b_column, uses: [swap|clamp], latent?, test_fraction?}. The judge "
        "says 'a' for the seed and 'b' for the counterpart (flip_from 'a', flip_to 'b'); latent "
        "drops a pair whose prompt states its concept; pairs split dev/test with both rows in one."
    ),
]
JudgeField = Annotated[
    str | None, Field(description="Rubric input field for the text, when it has several.")
]
JudgeSeed = Annotated[int | None, Field(description="Sampling seed for the judge.", ge=0)]
MaxChars = Annotated[int | None, Field(description="Largest edit, in characters.", ge=1)]
MaxWords = Annotated[int | None, Field(description="Largest edit, in words.", ge=1)]


#: Seconds between polls of a pending publish build (PII run L4); tests set it to 0.
BUILD_POLL_S = 5.0
#: Sends tried in one call: the first, and one per round of builds it was waiting for.
MAX_SEND_ROUNDS = 3


async def send_waiting_for_builds(
    post: Callable[[], Awaitable[Any]], read_build: Callable[[str], Awaitable[Any]], wait_s: int
) -> Any:
    """POST the send; on ``409 builds_pending`` wait for THOSE publish builds, then send again
    (PII run L4, 2026-10-20). The run polled dataworks_get_publish_build itself and re-sent.

    The approval semantics are the route's: every attempt is the same request through the same
    ``hub_push`` gate, which files the approval only once the plan (and its digest) can be made.
    A failed build or the deadline raises with the builds named; nothing is retried blindly.
    """
    import asyncio

    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_s
    for _ in range(MAX_SEND_ROUNDS):
        try:
            return await post()
        except DataworksError as exc:
            if exc.code != "builds_pending" or wait_s == 0:
                raise
            builds = [str(b["build_id"]) for b in exc.details.get("builds") or []]
        while builds:
            states = {b: await read_build(b) for b in builds}
            failed = {b: s for b, s in states.items() if s.get("status") in ("failed", "cancelled")}
            if failed:
                raise DataworksError(
                    409,
                    "publish_build_failed",
                    "A publish build the send needs did not complete: "
                    + ", ".join(f"{b} {s.get('status')}" for b, s in failed.items())
                    + ". Read it with dataworks_get_publish_build.",
                    {"builds": sorted(failed)},
                )
            builds = [b for b, s in states.items() if s.get("status") != "completed"]
            if builds and loop.time() >= deadline:
                raise DataworksError(
                    409,
                    "builds_pending",
                    f"The publish builds {builds} are still running after {wait_s} s; call "
                    "dataworks_send_detector_set again when they finish.",
                    {"builds": builds},
                )
            if builds:
                await asyncio.sleep(BUILD_POLL_S)
    return await post()


#: 017 FR-017.11: the definition a set records (dataworks_resolve_behaviour's ``record``).
BenchmarkIds = Annotated[
    list[str] | None,
    Field(
        description="017: the benchmark sources (feature 001 source ids) to check this "
        "behaviour's data against; the contamination catalogue is their union. [] clears them.",
        max_length=64,
    ),
]
BorrowsFrom = Annotated[
    str | None,
    Field(
        description="ENH-006 G21: a TRAINING-ONLY set (one train role) borrows this sibling "
        "set's in-distribution test, out-of-distribution, extra and calibration roles, and its "
        "send reuses the views the sibling's last completed send registered in miWorkbench instead "
        "of registering them again. D-1 refuses unless the sibling has the same behaviour, the "
        "same definition version and positive meaning, borrows nothing itself, and was sent. On "
        "update an empty string clears it.",
        pattern=r"^$|" + ID_PATTERN,
    ),
]
DefinitionArg = Annotated[
    dict[str, Any] | None,
    Field(
        description="The behaviour definition the set is made against: the 'record' of "
        "dataworks_resolve_behaviour ({key, definition_version, positive_meaning, verified, "
        "source, read_at}). Omitted on create: the catalogue's CURRENT definition (and its "
        "positive meaning when you give none); with miWorkbench not configured or the key not "
        "catalogued, the training version's recorded definition; a catalogue that cannot be "
        "read is refused (behaviour_catalogue_unread), never replaced by an older snapshot. "
        "The answer's definition_from says which. Omitted on update: a set given its FIRST "
        "behaviour key takes the catalogue's current definition by the same rules; a set that "
        "already had a key keeps its own, and dataworks_reread_behaviour_definition moves it."
    ),
]


def register(mcp: MCPServer, client: DataworksClient, ctx: ToolContext) -> None:
    gate = ctx.gate

    @mcp.tool()
    async def dataworks_create_detector_set(
        name: SetName,
        roles: Roles,
        description: Annotated[
            str, Field(description="What the set is for.", max_length=4000)
        ] = "",
        positive_meaning: Annotated[
            str, Field(description="What the positive class means, in words.", max_length=1000)
        ] = "",
        monitored_ref: MonitoredRef = None,
        behaviour_key: Annotated[
            str | None,
            Field(
                description=(
                    "The behaviour this set trains a probe for (a slug shared with miWorkbench's "
                    "behaviour catalogue, e.g. pii). Sent to miWorkbench with the positive meaning "
                    "when miWorkbench serves both."
                ),
                pattern=BEHAVIOUR_KEY_PATTERN,
            ),
        ] = None,
        behaviour_definition: DefinitionArg = None,
        benchmark_source_ids: BenchmarkIds = None,
        borrows_from_set_id: BorrowsFrom = None,
    ) -> Any:
        """Create a detector set: training rows, an in-distribution test, out-of-distribution
        evaluations and calibration negatives bound to version splits; or a training-only set
        that borrows a sibling's evaluation roles (borrows_from_set_id, for an A/B arm that
        differs only in training rows). Run dataworks_check_detector_set before sending."""
        body: dict[str, Any] = {
            "name": name,
            "description": description,
            "positive_meaning": positive_meaning,
            "roles": roles,
            "monitored_ref": monitored_ref,
        }
        if behaviour_key is not None:
            body["behaviour_key"] = behaviour_key
        if behaviour_definition is not None:
            body["behaviour_definition"] = behaviour_definition
        if benchmark_source_ids is not None:
            body["benchmark_source_ids"] = benchmark_source_ids
        if borrows_from_set_id:
            body["borrows_from_set_id"] = borrows_from_set_id
        return await gated_call(gate, FILES, lambda: client.post("/detector-sets", json_body=body))

    @mcp.tool()
    async def dataworks_list_detector_sets(
        archived: Annotated[bool | None, Field(description="Only archived, or only live.")] = None,
        page: Page = 1,
        limit: Limit = 50,
        behaviour_key: BehaviourFilter = None,
    ) -> Any:
        """Detector sets with their role summary, last send state and last result rung."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/detector-sets",
                archived=archived,
                page=page,
                limit=limit,
                behaviour_key=behaviour_key,
            ),
        )

    @mcp.tool()
    async def dataworks_get_detector_set(set_id: SetId) -> Any:
        """One detector set: roles, length profiles, sends."""
        return await gated_call(gate, READ, lambda: client.get(f"/detector-sets/{set_id}"))

    @mcp.tool()
    async def dataworks_update_detector_set(
        set_id: SetId,
        description: Annotated[
            str | None, Field(description="New description.", max_length=4000)
        ] = None,
        positive_meaning: Annotated[
            str | None, Field(description="New meaning of the positive class.", max_length=1000)
        ] = None,
        roles: Annotated[
            list[dict[str, Any]] | None,
            Field(description="Replaces every role (same shape as create).", max_length=32),
        ] = None,
        monitored_ref: MonitoredRef = None,
        behaviour_key: Annotated[
            str | None,
            Field(
                description="New behaviour key; an empty string clears it.",
                pattern=r"^$|" + BEHAVIOUR_KEY_PATTERN,
            ),
        ] = None,
        behaviour_definition: DefinitionArg = None,
        benchmark_source_ids: BenchmarkIds = None,
        borrows_from_set_id: BorrowsFrom = None,
    ) -> Any:
        """Change a set. Earlier sends keep the snapshot of what they sent."""
        body = {
            k: v
            for k, v in {
                "description": description,
                "positive_meaning": positive_meaning,
                "roles": roles,
                "monitored_ref": monitored_ref,
                "behaviour_key": behaviour_key,
                "behaviour_definition": behaviour_definition,
                "benchmark_source_ids": benchmark_source_ids,
                "borrows_from_set_id": borrows_from_set_id,
            }.items()
            if v is not None
        }
        return await gated_call(
            gate, FILES, lambda: client.patch(f"/detector-sets/{set_id}", json_body=body)
        )

    @mcp.tool()
    async def dataworks_reread_behaviour_definition(set_id: SetId) -> Any:
        """Re-read the set's behaviour definition from miWorkbench's catalogue now (ENH-006 G20): the
        set takes the current definition and its positive meaning; the one it replaces is kept
        in behaviour_definition.reread.replaced, with who asked. The versions the set binds keep
        what they were built against (rebuild to move those). D-10 names this tool when the
        catalogue has moved past the set. Refused with the reason, changing nothing, when the set
        has no behaviour key, miWorkbench is not configured, the key is not catalogued, or the
        catalogue could not be read."""
        return await gated_call(
            gate,
            READ,
            lambda: client.post(f"/detector-sets/{set_id}/behaviour-definition/reread"),
        )

    @mcp.tool()
    async def dataworks_archive_detector_set(set_id: SetId) -> Any:
        """Archive a set. A set that was sent is never deleted."""
        return await gated_call(gate, READ, lambda: client.post(f"/detector-sets/{set_id}/archive"))

    @mcp.tool()
    async def dataworks_unarchive_detector_set(set_id: SetId) -> Any:
        """Bring an archived set back to the default list (ENH-014 D12). Nothing else changes, and
        nothing is lost either way."""
        return await gated_call(
            gate, READ, lambda: client.post(f"/detector-sets/{set_id}/unarchive")
        )

    @mcp.tool()
    async def dataworks_check_detector_set(
        set_id: SetId,
        detail: Annotated[
            Literal["summary", "full"],
            Field(
                description="summary (default): every verdict, reason and next step, with long "
                "details cut; full: also the label values and both length profiles."
            ),
        ] = "summary",
    ) -> Any:
        """Run checks D-1 to D-11 (green, note or refused, each with a reason and next
        step), and return the label values each mapping must cover and both length profiles
        (detail=full). A refused check blocks the send."""
        return await gated_call(
            gate, FILES, lambda: client.post(f"/detector-sets/{set_id}/checks", detail=detail)
        )

    @mcp.tool()
    async def dataworks_plan_leakage_repair(set_id: SetId) -> Any:
        """The repair for a D-4 refusal (pairs crossing roles): for each role that gives rows
        up, how many it loses and a one-step drop_leakage_pairs recipe pinned to the leakage
        report D-4 read. Evaluation roles stay whole (ood_eval > id_test > extra_eval >
        calibration_negatives > train; extra_eval crosses only train). It stores D-4's leakage
        report the first time (the recipe is pinned to it) and nothing else: save the recipe,
        build it (the ordinary build gate), bind the new version, then
        dataworks_check_detector_set."""
        return await gated_call(
            gate, FILES, lambda: client.post(f"/detector-sets/{set_id}/leakage-repair/plan")
        )

    @mcp.tool()
    async def dataworks_send_detector_set(
        set_id: SetId,
        repositories: Annotated[
            dict[str, str] | None,
            Field(
                description="version ID -> owner/name. Others default to <namespace>/<dataset>-v<n>."
            ),
        ] = None,
        namespace: Annotated[
            str | None, Field(description="Hub namespace for default repositories.", max_length=96)
        ] = None,
        visibility: Annotated[
            Literal["private", "public"], Field(description="Hub visibility; default private.")
        ] = "private",
        wait_for_builds_s: Annotated[
            int,
            Field(
                ge=0,
                le=3600,
                description="How long to wait for the publish file builds the send starts "
                "itself, then send again (0: return builds_pending at once).",
            ),
        ] = 900,
    ) -> Any:
        """Send the set to miWorkbench: publish each version to the Hugging Face Hub, download it into
        miWorkbench and register every role. ALWAYS waits for the operator's approval when called by
        an agent (hub_push): returns {"approval_id", "status": "pending", ...}. Poll
        dataworks_get_approval_status, then dataworks_get_detector_send. When the send first has
        to write the versions' publish files, this tool waits for those builds (up to
        wait_for_builds_s) and sends again, so the approval is filed in one call."""
        body = {
            "repositories": repositories or {},
            "namespace": namespace,
            "visibility": visibility,
        }

        async def send() -> Any:
            return await send_waiting_for_builds(
                lambda: client.post(f"/detector-sets/{set_id}/send", json_body=body),
                lambda build_id: client.get(f"/publish-builds/{build_id}"),
                wait_for_builds_s,
            )

        return await gated_call(gate, JOB_FILES, send)

    @mcp.tool()
    async def dataworks_send_detector_sets(
        set_ids: Annotated[
            list[str],
            Field(
                description="The sets to send together: a behaviour's main set and one per "
                "sub-question (at most DETECTOR_MAX_SETS_PER_SEND).",
                min_length=1,
                max_length=256,
            ),
        ],
        repositories: Annotated[
            dict[str, str] | None,
            Field(
                description="version ID -> owner/name. Others default to <namespace>/<dataset>-v<n>."
            ),
        ] = None,
        namespace: Annotated[
            str | None, Field(description="Hub namespace for default repositories.", max_length=96)
        ] = None,
        visibility: Annotated[
            Literal["private", "public"], Field(description="Hub visibility; default private.")
        ] = "private",
        wait_for_builds_s: Annotated[
            int,
            Field(
                ge=0,
                le=3600,
                description="How long to wait for the publish file builds the send starts "
                "itself, then send again (0: return builds_pending at once).",
            ),
        ] = 900,
    ) -> Any:
        """Send several detector sets to miWorkbench under ONE approval (017): one send per set
        sharing a send_group_id; a version the sets share is published once. ALWAYS waits for the
        operator's approval when called by an agent (hub_push), listing every set and version."""
        body = {
            "set_ids": set_ids,
            "repositories": repositories or {},
            "namespace": namespace,
            "visibility": visibility,
        }

        async def send() -> Any:
            return await send_waiting_for_builds(
                lambda: client.post("/detector-sets/send", json_body=body),
                lambda build_id: client.get(f"/publish-builds/{build_id}"),
                wait_for_builds_s,
            )

        return await gated_call(gate, JOB_FILES, send)

    @mcp.tool()
    async def dataworks_list_detector_sends(
        set_id: Annotated[
            str | None,
            Field(
                description="Only this detector set's sends (dts_...). Omit for every set.",
                pattern=ID_PATTERN,
            ),
        ] = None,
        state: Annotated[
            Literal[
                "active",
                "awaiting_approval",
                "queued",
                "running",
                "completed",
                "failed",
                "cancelled",
                "rejected",
            ]
            | None,
            Field(description="Only sends in this state; active is queued or running."),
        ] = None,
        page: Page = 1,
        limit: Limit = 50,
    ) -> Any:
        """Detector sends of every set, or of one, newest first, one page with the total. Is any
        send in flight anywhere? One call: state="active" with no set_id (total 0 means none)."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/detector-sends", set_id=set_id, state=state, page=page, limit=limit
            ),
        )

    @mcp.tool()
    async def dataworks_get_detector_send(
        send_id: SendId,
        detail: Annotated[
            Literal["summary", "full"],
            Field(
                description="summary (default) gives each step's miWorkbench request body as its "
                "size and hash; full includes the bodies (tens of KB per registered view)."
            ),
        ] = "summary",
    ) -> Any:
        """A send's steps (publish, download, register), its checks and notes, and the miWorkbench
        run-request skeleton once every role is registered."""
        return await gated_call(
            gate, READ, lambda: client.get(f"/detector-sends/{send_id}", detail=detail)
        )

    @mcp.tool()
    async def dataworks_resume_detector_send(send_id: SendId) -> Any:
        """Resume a failed or cancelled send; recorded steps are never repeated."""
        return await gated_call(
            gate, JOB_FILES, lambda: client.post(f"/detector-sends/{send_id}/resume")
        )

    @mcp.tool()
    async def dataworks_refresh_probe_results(set_id: SetId) -> Any:
        """Read miWorkbench's runs, probes and reports for the set into a new snapshot: per-set AUROC
        with its interval, the rung in miWorkbench's words, firing rates and caveats. Also
        run_discovery (filter, or a scan of the newest 200 runs with its note), each role's commit
        with commit_check and its phrase (verified by miWorkbench / claimed / not checked), and each
        paired score's source (`mistudio` or `millm`) with the reasons other sources were skipped.
        """
        return await gated_call(
            gate, FILES, lambda: client.post(f"/detector-sets/{set_id}/results/refresh")
        )

    @mcp.tool()
    async def dataworks_get_probe_results(
        set_id: SetId,
        snapshot: Annotated[
            str, Field(description="latest, or a snapshot ID.", pattern=ID_PATTERN)
        ] = "latest",
        architecture: ArchitectureFilter = None,
    ) -> Any:
        """A stored results snapshot. Probes marked as training rewards appear only under
        training_reward, never among evaluations. Each reward probe's evaluation_slot lists who may
        evaluate it: a detector is allowed only when separate (another probe, no shared training
        row, and no near-duplicate training row: near_check `passed`; `not_run` is never a pass).
        run_discovery and commits (commit_check, raw and as a phrase) are null on a snapshot taken
        before feature 011. architecture filters both lists by probe head; each probe states its
        architecture (null = unknown) and architecture_counts counts the whole snapshot."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                f"/detector-sets/{set_id}/results", snapshot=snapshot, architecture=architecture
            ),
        )

    @mcp.tool()
    async def dataworks_mark_reward_probe(
        mistudio_probe_id: Annotated[
            str, Field(description="miWorkbench probe ID, pm_...", pattern=ID_PATTERN)
        ],
        reason: Annotated[
            str, Field(description="Why it is a reward probe.", min_length=1, max_length=2000)
        ],
    ) -> Any:
        """Mark a miWorkbench probe as used as a training reward. A mark is never removed; the probe
        is never shown as an evaluation again."""
        body = {"mistudio_probe_id": mistudio_probe_id, "reason": reason}
        return await gated_call(gate, READ, lambda: client.post("/reward-marks", json_body=body))

    @mcp.tool()
    async def dataworks_list_reward_marks(page: Page = 1, limit: Limit = 50) -> Any:
        """The probes marked as a training reward, one page with the total."""
        return await gated_call(
            gate, READ, lambda: client.get("/reward-marks", page=page, limit=limit)
        )

    @mcp.tool()
    async def dataworks_create_reproduction_link(
        mistudio_probe_id: Annotated[
            str,
            Field(
                description="The miWorkbench probe (pm_...) a miServer probe was imported from.",
                pattern=ID_PATTERN,
            ),
        ],
        probe_dataset_id: Annotated[
            str,
            Field(
                description="The miWorkbench view (pmd_...) miWorkbench evaluated it on; the plan's "
                "REPRODUCTION_UNAVAILABLE refusal lists them under link_candidates.",
                pattern=ID_PATTERN,
            ),
        ],
        version_id: Annotated[
            str, Field(description="The version holding those rows.", pattern=ID_PATTERN)
        ],
        split: Annotated[str, Field(description="Its split.", min_length=1, max_length=200)],
        input_column: Annotated[
            str | None, Field(description="Default: the view's input column.", max_length=200)
        ] = None,
        label_column: Annotated[
            str | None, Field(description="Default: the view's label column.", max_length=200)
        ] = None,
        label_mapping: Annotated[
            dict[str, Literal["positive", "negative", "excluded"]] | None,
            Field(description="{value: positive|negative|excluded}. Default: the view's."),
        ] = None,
    ) -> Any:
        """Link a version split to an evaluation miWorkbench already recorded for a probe, so the
        reproduction gate can run for an imported probe (FR-009.77 option (b)). Rows are checked
        now: count and class balance always, a content hash when miWorkbench serves the rows; rows
        that provably differ are refused. An agent call WAITS for the operator's approval
        (gate_target_write): a link sets what a gate compares against."""
        body: dict[str, Any] = {
            "mistudio_probe_id": mistudio_probe_id,
            "probe_dataset_id": probe_dataset_id,
            "version_id": version_id,
            "split": split,
            "input_column": input_column,
            "label_column": label_column,
            "label_mapping": label_mapping,
        }
        return await gated_call(
            gate, FILES, lambda: client.post("/reproduction-links", json_body=body)
        )

    @mcp.tool()
    async def dataworks_list_reproduction_links(
        mistudio_probe_id: Annotated[
            str | None, Field(description="Only links for this miWorkbench probe.", max_length=128)
        ] = None,
        page: Page = 1,
        limit: Limit = 50,
    ) -> Any:
        """Reproduction links with their checks (content or counts only) and the runs that used
        them, one page with the total."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/reproduction-links", mistudio_probe_id=mistudio_probe_id, page=page, limit=limit
            ),
        )

    @mcp.tool()
    async def dataworks_get_reproduction_link(
        link_id: Annotated[str, Field(description="Link ID, rpl_...", pattern=ID_PATTERN)],
    ) -> Any:
        """One reproduction link: the miWorkbench figure, every check and the scoring forms."""
        return await gated_call(gate, READ, lambda: client.get(f"/reproduction-links/{link_id}"))

    @mcp.tool()
    async def dataworks_delete_reproduction_link(
        link_id: Annotated[str, Field(description="Link ID, rpl_...", pattern=ID_PATTERN)],
        acknowledge_permanent: Annotated[
            bool,
            Field(
                description="Must be true: the delete cannot be undone. Without it nothing is "
                "sent (ENH-014 D14 class 3)."
            ),
        ] = False,
    ) -> Any:
        """Delete a reproduction link no label run has used (a used link is evidence and is
        refused, link_in_use). It cannot be undone, so pass acknowledge_permanent=true; without it
        the tool sends nothing. Make the link again with dataworks_create_reproduction_link."""
        if acknowledge_permanent is not True:
            raise ToolError(
                "acknowledgement_required: deleting a reproduction link cannot be undone. Call "
                "again with acknowledge_permanent=true. Nothing was sent."
            )
        return await gated_call(
            gate,
            READ,
            lambda: client.delete(f"/reproduction-links/{link_id}", acknowledge_permanent=True),
        )

    @mcp.tool()
    async def dataworks_create_agreement_report(
        version_id: Annotated[
            str, Field(description="Version both runs scored.", pattern=ID_PATTERN)
        ],
        split: Annotated[str, Field(description="Split compared.", min_length=1, max_length=200)],
        probe_label_run_id: Annotated[
            str, Field(description="The probe-verdict label run.", pattern=ID_PATTERN)
        ],
        judge_label_run_id: Annotated[
            str, Field(description="The judge label run.", pattern=ID_PATTERN)
        ],
        reference: Annotated[
            dict[str, Any],
            Field(
                description=(
                    "{kind: label_column, column, positive_values, negative_values} or "
                    "{kind: label_run, label_run_id}."
                )
            ),
        ],
        training_version_id: Annotated[
            str | None,
            Field(description="Flags a judge that labelled the training rows.", pattern=ID_PATTERN),
        ] = None,
        send_disagreements_to_review: Annotated[
            bool, Field(description="Open a review queue over the disagreements.")
        ] = False,
    ) -> Any:
        """Compare a probe-verdict run with a judge run on the same rows: two AUROCs with
        intervals, agreement and kappa. Starts no miWorkbench judge run."""
        body = {
            "version_id": version_id,
            "split": split,
            "probe_label_run_id": probe_label_run_id,
            "judge_label_run_id": judge_label_run_id,
            "reference": reference,
            "training_version_id": training_version_id,
            "send_disagreements_to_review": send_disagreements_to_review,
        }
        return await gated_call(
            gate, FILES, lambda: client.post("/agreement-reports", json_body=body)
        )

    @mcp.tool()
    async def dataworks_get_agreement_report(
        report_id: Annotated[
            str, Field(description="Agreement report ID, agr_...", pattern=ID_PATTERN)
        ],
    ) -> Any:
        """One agreement report."""
        return await gated_call(gate, READ, lambda: client.get(f"/agreement-reports/{report_id}"))

    # --- minimal pairs as a chain (009 FR-009.60 - FR-009.64; operator decision 2026-10-07) ----

    @mcp.tool()
    async def dataworks_plan_minimal_pairs(
        input_version_id: VersionArg,
        text_column: TextColumn,
        seed_splits: SeedSplits,
        sample_size: SampleSize,
        respond_template_id: Template,
        rubric_id: RubricArg,
        flip_from: FlipFrom,
        flip_to: FlipTo,
        seed: OptSeed = None,
        generator_setting: Generator = None,
        judge_field: JudgeField = None,
        judge_seed: JudgeSeed = None,
        max_edit_chars: MaxChars = None,
        max_edit_words: MaxWords = None,
        concept_mode: ConceptModeArg = None,
    ) -> Any:
        """Dry run of a minimal-pair chain: every refusal (held-out seeds, a judge that is the
        generator, no judge, an unknown verdict), the generation plan and the judge. Writes
        nothing."""
        body = _chain_body(
            input_version_id, text_column, seed_splits, sample_size, respond_template_id,
            rubric_id, flip_from, flip_to, seed, generator_setting, judge_field, judge_seed,
            max_edit_chars, max_edit_words, concept_mode,
        )  # fmt: skip
        return await gated_call(
            gate, FILES, lambda: client.post("/minimal-pair-chains/plan", json_body=body)
        )

    @mcp.tool()
    async def dataworks_start_minimal_pairs(
        input_version_id: VersionArg,
        text_column: TextColumn,
        seed_splits: SeedSplits,
        sample_size: SampleSize,
        respond_template_id: Template,
        rubric_id: RubricArg,
        flip_from: FlipFrom,
        flip_to: FlipTo,
        seed: OptSeed = None,
        generator_setting: Generator = None,
        judge_field: JudgeField = None,
        judge_seed: JudgeSeed = None,
        max_edit_chars: MaxChars = None,
        max_edit_words: MaxWords = None,
        concept_mode: ConceptModeArg = None,
    ) -> Any:
        """Start a minimal-pair chain: a generation run edits each seed, a build keeps the pairs,
        a judge run with the pinned rubric labels them, and a build keeps only verified flips with
        a pair_id. Returns the chain with each stage's run, job and version ID."""
        body = _chain_body(
            input_version_id, text_column, seed_splits, sample_size, respond_template_id,
            rubric_id, flip_from, flip_to, seed, generator_setting, judge_field, judge_seed,
            max_edit_chars, max_edit_words, concept_mode,
        )  # fmt: skip
        return await gated_call(
            gate, JOB_FILES, lambda: client.post("/minimal-pair-chains", json_body=body)
        )

    @mcp.tool()
    async def dataworks_list_minimal_pair_chains(
        state: Annotated[
            Literal["running", "completed", "failed", "cancelled"] | None,
            Field(description="Only chains in this state."),
        ] = None,
        input_version_id: Annotated[
            str | None, Field(description="Only chains over this version.", pattern=ID_PATTERN)
        ] = None,
        page: Page = 1,
        limit: Limit = 50,
    ) -> Any:
        """Minimal-pair chains, newest first, each with its stages."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get(
                "/minimal-pair-chains",
                state=state,
                input_version_id=input_version_id,
                page=page,
                limit=limit,
            ),
        )

    @mcp.tool()
    async def dataworks_get_minimal_pair_chain(chain_id: ChainId) -> Any:
        """One chain: its state, the stage it stands at (or failed at, and why), each stage's run,
        job and version ID, and the counts of verified and unverified pairs."""
        return await gated_call(gate, READ, lambda: client.get(f"/minimal-pair-chains/{chain_id}"))

    @mcp.tool()
    async def dataworks_resume_minimal_pair_chain(chain_id: ChainId) -> Any:
        """Resume a failed or cancelled chain at the stage that stopped."""
        return await gated_call(
            gate, JOB_FILES, lambda: client.post(f"/minimal-pair-chains/{chain_id}/resume")
        )

    @mcp.tool()
    async def dataworks_cancel_minimal_pair_chain(chain_id: ChainId) -> Any:
        """Cancel a running chain and the stage that is live."""
        return await gated_call(
            gate, JOB, lambda: client.post(f"/minimal-pair-chains/{chain_id}/cancel")
        )
