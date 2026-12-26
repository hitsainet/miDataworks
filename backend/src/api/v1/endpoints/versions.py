"""Versions REST (FR-002.2–002.9, 002.16, 002.45, 002.50; FTDD 002 section 5.2)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import (
    Actor,
    RefusedBeforeGate,
    get_actor,
    requires_approval_when_agent,
    resolve_who,
)
from ....core.database import get_db, get_sync_db
from ....core.errors import ConflictError, NotFoundError, UnprocessableError
from ....models.enums import VersionState
from ....schemas.answers_common import attachment_answer
from ....schemas.answers_versions import (
    BuildPlanAnswer,
    CrosstabAnswer,
    DropLogAnswer,
    LineageAnswer,
    RowEventsPage,
    RowHistoryAnswer,
    SplitDownloadUrl,
    VersionCompareAnswer,
    VersionFieldsAnswer,
)
from ....schemas.versions import (
    VERSION_IDENTITY,
    BuildAccepted,
    DeleteIn,
    DownloadUrlIn,
    RowPage,
    VerifyAccepted,
    VersionBuildRequest,
    VersionList,
    VersionOut,
    WspPartitionsOut,
)
from ....services import (
    compare_service,
    lineage_service,
    version_delete_service,
    version_read_service,
)
from ....services.agent_label_ledger import build_action, build_gate_when, sensitivity_enrich
from ._builds import _dispatch, respond
from ._paging import Page, paging

router = APIRouter(prefix="/api/v1/versions", tags=["versions"])


@router.post(
    "",
    response_model=None,  # 023 DW3: documented in `responses`; every answer is a JSONResponse
    status_code=202,
    responses={200: {"model": VersionOut}, 202: {"model": BuildAccepted}},
)
@requires_approval_when_agent(
    "agent_label_rows",
    when=build_gate_when,
    action_for=build_action,
    actions=("sensitivity_declare",),
    enrich=sensitivity_enrich,
    when_marker="state:agent_label_plan_or_sensitivity_lowering",
)
async def build_version(
    body: VersionBuildRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> Any:
    """Build a version: ``200`` with the existing version for the same request (FR-002.5), or
    ``202`` with the job. An agent build whose recipe labels more rows than P-07 allows waits for
    approval (FR-002.50)."""
    return await respond(db, actor, body)


@router.post(
    "/plan",
    responses={
        200: {"model": BuildPlanAnswer, "description": "The build's dry run; writes nothing."}
    },
)
async def plan_build(
    body: VersionBuildRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """A dry run of ``POST /versions`` (PII run G6, L3): the recipe checked against the inputs,
    the rows the agent labelling window would count and whether an agent would wait for
    approval, and each cell_balancer's cells and global cap. Writes nothing; never gated."""
    from fastapi.concurrency import run_in_threadpool

    from ....services.build_plan_service import plan_build as plan
    from .recipes import with_designer_rules

    async def designer_check(validation: Any, recipe_body: Any, seen: Any) -> Any:
        return await run_in_threadpool(with_designer_rules, validation, recipe_body, seen)

    return await plan(db, body, designer_check)


@router.get("", response_model=VersionList)
async def list_versions(
    dataset_id: str | None = Query(None),
    state: VersionState | None = Query(None),
    order: Literal["name", "recent"] = Query(
        "name",
        description="name: by dataset name, newest version first; recent: newest version first "
        "across datasets (the Label step's list, novice walk 2026-10-19 finding 5).",
    ),
    include_archived: bool = Query(
        False,
        description="Also list the versions of archived datasets. A dataset_id filter lists that "
        "dataset's versions whether it is archived or not.",
    ),
    wsp_role: (
        Literal[
            "wsp_practice",
            "wsp_heldout",
            "wsp_validation",
            "wsp_calibration",
            "wsp_hidden_regression",
        ]
        | None
    ) = Query(None, description="Only versions with at least one split of this WSP role (021)."),
    page: Page = Depends(paging),
    db: AsyncSession = Depends(get_db),
) -> VersionList:
    items, total = await version_read_service.list_versions(
        db,
        dataset_id=dataset_id,
        state=state.value if state else None,
        page=page.page,
        limit=page.limit,
        order=order,
        hide_archived_datasets=not include_archived and not dataset_id,
        wsp_role=wsp_role,
    )
    return VersionList(items=items, total=total, page=page.page, limit=page.limit)


def select_fields(out: VersionOut, fields: str | None) -> VersionOut | JSONResponse:
    """FU-7a MCP gap (e), 2026-11-27: the read trimmed to ``fields`` (comma-separated
    ``VersionOut`` names) plus ``VERSION_IDENTITY``; the whole read when none are named. A name
    the read does not have is refused, listing the accepted ones."""
    names = [n.strip() for n in (fields or "").split(",") if n.strip()]
    if not names:
        return out
    unknown = sorted(set(names) - set(VersionOut.model_fields))
    if unknown:
        raise UnprocessableError(
            f"A version read has no field {', '.join(unknown)}.",
            code="unknown_field",
            details={"unknown": unknown, "accepted": sorted(VersionOut.model_fields)},
        )
    keep = set(VERSION_IDENTITY) | set(names)
    return JSONResponse(out.model_dump(mode="json", include=keep))


@router.get(
    "/{version_id}",
    # The whole read, or the read trimmed to ``fields`` (FU-7a gap (e)): both are answers (023).
    response_model=VersionOut | VersionFieldsAnswer,
)
async def get_version(
    version_id: str,
    fields: str | None = Query(
        None,
        max_length=2000,
        description="Only these fields, comma-separated (e.g. splits,drop_summary), plus the "
        "version's id, dataset, number, state and sensitivity. Omit for the whole read.",
    ),
    db: AsyncSession = Depends(get_db),
) -> VersionOut | JSONResponse:
    return select_fields(await version_read_service.version_out(db, version_id), fields)


@router.get("/{version_id}/wsp-partitions", response_model=WspPartitionsOut)
async def get_wsp_partitions(
    version_id: str,
    role: (
        Literal[
            "wsp_practice",
            "wsp_heldout",
            "wsp_validation",
            "wsp_calibration",
            "wsp_hidden_regression",
        ]
        | None
    ) = Query(None, description="Only the partitions of this role."),
    db: AsyncSession = Depends(get_db),
) -> WspPartitionsOut:
    """021 FR-021.26: the version's weight-space programming (WSP) partitions and its sensitivity
    now. Answers from the stored marks (``version_length`` was measured at build time); opens no
    file. A version with no marks answers an empty list."""
    return await version_read_service.wsp_partitions_out(db, version_id, role)


@router.get(
    "/{version_id}/manifest",
    response_class=Response,
    responses={200: attachment_answer("the stored manifest bytes, unchanged, with their ETag")},
)
async def get_manifest(version_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    """The stored manifest bytes, unchanged, with ``ETag: <manifest_sha256>`` — also for a
    tombstoned version, whose record outlives its rows (FR-002.9, FR-002.37)."""
    row = await version_read_service.get_version_row(db, version_id)
    return Response(
        content=row.manifest,
        media_type="application/json",
        headers={"ETag": row.manifest_sha256},
    )


@router.get("/{version_id}/rows", response_model=RowPage)
async def get_rows(
    version_id: str,
    split: str | None = Query(None, max_length=64),
    q: str | None = Query(None, max_length=200),
    where: str | None = Query(
        None, max_length=4000, description="JSON list of {column, op, value}"
    ),
    columns: str | None = Query(
        None,
        max_length=4000,
        description="Comma-separated columns to return (plus _dw_row_key); all when omitted",
    ),
    page: Page = Depends(paging),
    db: AsyncSession = Depends(get_db),
) -> RowPage:
    """Rows from Parquet through DuckDB, with structured filters only (FR-002.33), optionally
    projected to named columns (PII run G8)."""
    projection = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    result = await lineage_service.rows_page(
        db,
        version_id,
        split=split,
        query=q,
        where=where,
        page=page.page,
        limit=page.limit,
        columns=projection,
    )
    return RowPage(**result)


@router.get(
    "/{version_id}/crosstab",
    responses={
        200: {
            "model": CrosstabAnswer,
            "description": "Rows per split per combination of the columns.",
        }
    },
)
async def get_crosstab(
    version_id: str,
    columns: list[str] = Query(..., min_length=1, max_length=4),
    split: str | None = Query(None, max_length=64),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Rows per split per combination of up to four columns, through DuckDB, largest first, with a
    cap and a ``truncated`` flag (ENH-006 D116 G5). Reads the version's files as built."""
    from ....services import version_crosstab

    version = await version_read_service.get_version_row(db, version_id)
    return await run_in_threadpool(version_crosstab.crosstab, version, columns, split)


@router.post(
    "/{version_id}/splits/{split}/download-url",
    responses={
        200: {"model": SplitDownloadUrl, "description": "A signed, expiring URL for one split."}
    },
)
async def split_download_url(
    version_id: str, split: str, body: DownloadUrlIn, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """A signed, expiring URL that streams one split, optionally projected (PII run G8)."""
    from ....services import split_download

    version = await version_read_service.get_version_row(db, version_id)
    published = None
    if body.publish_id is not None:
        publish_id = body.publish_id

        def find() -> dict[str, Any]:
            with get_sync_db() as session:
                return split_download.published_file(session, version, split, publish_id)

        published = await run_in_threadpool(find)
    return await run_in_threadpool(
        split_download.mint,
        version,
        split,
        body.columns,
        body.format,
        body.expires_in_s,
        purpose=body.purpose,
        published=published,
    )


@router.get(
    "/{version_id}/rows/history",
    responses={200: {"model": RowHistoryAnswer, "description": "Each matching row's history."}},
)
async def get_row_history(
    version_id: str,
    row_key: str | None = Query(None, max_length=64),
    q: str | None = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """ "Why did this row leave?" for a row key (or a unique prefix of 12+), or a text search."""
    return await lineage_service.history(db, version_id, row_key, q)


@router.get(
    "/{version_id}/drop-log",
    responses={200: {"model": DropLogAnswer, "description": "Drops by step and reason."}},
)
async def get_drop_log(version_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await lineage_service.drop_log(db, version_id)


@router.get(
    "/{version_id}/events",
    responses={
        200: {"model": RowEventsPage, "description": "One page of the version's row events."}
    },
)
async def get_events(
    version_id: str,
    step_index: int | None = Query(None, ge=0),
    kind: str | None = Query(None, max_length=16),
    reason_code: str | None = Query(None, max_length=64),
    row_key: str | None = Query(None, max_length=64),
    page: Page = Depends(paging),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await lineage_service.events_page(
        db,
        version_id,
        step_index=step_index,
        kind=kind,
        reason_code=reason_code,
        row_key=row_key,
        page=page.page,
        limit=page.limit,
    )


@router.get(
    "/{version_id}/lineage",
    responses={
        200: {
            "model": LineageAnswer,
            "description": "The version's inputs, steps, children and splits.",
        }
    },
)
async def get_lineage(version_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await lineage_service.lineage(db, version_id)


@router.get(
    "/{version_id}/compare",
    responses={
        200: {
            "model": VersionCompareAnswer,
            "description": "The comparison with the parent or another version.",
        }
    },
)
async def compare_versions(
    version_id: str,
    with_: str | None = Query(None, alias="with"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Compare with the parent, or with ``?with=<version_id>`` (FR-002.38)."""
    return await compare_service.compare(db, version_id, with_)


@router.post("/{version_id}/verify-rebuild", response_model=VerifyAccepted, status_code=202)
async def verify_rebuild(
    version_id: str,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> VerifyAccepted:
    """Rebuild with step reuse off and compare logical digests (FR-002.6)."""
    who = await resolve_who(actor, db)
    job_id = await version_delete_service.request_verify(db, who, version_id)
    await run_in_threadpool(_dispatch)
    return VerifyAccepted(job_id=job_id)


async def _version_exists(values: dict[str, Any], db: AsyncSession) -> bool:
    """Always gated, but a version that does not exist (404) or is already deleted (409
    ``version_deleted``: the delete would do nothing) is refused before an approval is queued (the
    G22 rule, review minor 4 and re-review minor 1): an agent's typo is not an operator's click."""
    try:
        row = await version_read_service.get_version_row(db, str(values["version_id"]))
    except NotFoundError as missing:
        raise RefusedBeforeGate(missing) from missing
    if row.state == VersionState.DELETED:
        raise RefusedBeforeGate(
            ConflictError(
                f"Version {row.number} was already deleted; there is nothing to delete.",
                code="version_deleted",
                details={"version_id": row.id},
            )
        )
    return True


@router.delete("/{version_id}", response_model=VersionOut)
# ``_version_exists`` only refuses a missing or deleted version before the gate; the gate itself
# is always taken (022 FR-022.30: published ``always``).
@requires_approval_when_agent("version_delete", when=_version_exists, when_marker="always")
async def delete_version(
    version_id: str,
    body: DeleteIn,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> VersionOut:
    """Tombstone a version; an agent's request waits for the operator's approval (FR-002.37)."""
    who = await resolve_who(actor, db)
    version = await version_delete_service.delete(db, who, version_id, body.reason)
    return await version_read_service.version_out(db, version.id)
