"""Feature 007's routes (FTDD 007 section 5.1; FTID 007 section 5).

Thin handlers: parse, call the service, map typed exceptions to the envelope. No route takes a
secret, loads a model or adds an approval action (FR-007.30, FR-007.31): an agent's start runs at
once and returns ``202`` with its job; a judge run over the generated rows inherits 005's
``agent_label_rows`` gate. Cancel is also reachable through Foundation's job cancel.

Importing this module installs feature 007 into 002's binding resolvers, 002's delete guard and
006's metric registry (an ASGI test client runs no lifespan).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import Actor, get_actor, resolve_who
from ....core.database import get_db, get_sync_db
from ....core.errors import NotFoundError
from ....core.job_kinds import get_job_kind
from ....models.generation import GenerationPair, GenerationRecord, GenerationTemplate
from ....schemas.archive import ArchiveRequest
from ....schemas.generation import (
    CandidateBuildRequest,
    CompareOut,
    CompareRequest,
    DiversityAccepted,
    DiversityReportOut,
    DiversityRequest,
    GenerationBreakdownOut,
    GenerationPlanIn,
    GenerationRunCreate,
    GenerationRunList,
    GenerationRunOut,
    IndependenceOut,
    IndependenceRequest,
    PairOut,
    PairPage,
    PlanOut,
    PreviewOut,
    PreviewRequest,
    RecordOut,
    RecordPage,
    TemplateBody,
    TemplateClone,
    TemplateCreate,
    TemplateList,
    TemplateOut,
)
from ....schemas.versions import BuildAccepted, VersionOut
from ....services import archive_service
from ....services.generation import breakdown as breakdown_service
from ....services.generation import (
    diversity_service,
    record_store,
    rules,
    seed_selection,
    template_service,
)
from ....services.generation import install as generation_install
from ....services.generation import run_service as svc
from ....services.labeling_ports import register_bindings
from ._builds import respond as build_respond
from ._ids import uuid_filter, version_path_id
from ._paging import Page, behaviour_filter, paging

router = APIRouter(prefix="/api/v1", tags=["generation"])

register_bindings()
generation_install.install()


# --- templates ------------------------------------------------------------------------------


@router.get("/generation-templates", response_model=TemplateList)
async def list_templates(
    kind: str | None = Query(None, pattern="^(expand|respond)$"),
    page: Page = Depends(paging),
    behaviour_key: str | None = Depends(behaviour_filter),
    db: AsyncSession = Depends(get_db),
) -> TemplateList:
    rows, total = await template_service.list_templates(
        db, kind=kind, page=page.page, limit=page.limit, behaviour_key=behaviour_key
    )
    return TemplateList(
        items=[template_service.template_out(r) for r in rows],
        total=total,
        page=page.page,
        limit=page.limit,
    )


async def _check_template(
    db: AsyncSession,
    label: str,
    template: dict[str, Any],
    rule_sets: list[Any],
    phrases: list[str],
) -> None:
    """017 FR-017.16: the template check at save, when rule sets or phrases are named."""
    if not rule_sets and not phrases:
        return
    from ....services.generation import template_check

    documents = await template_check.load_documents(db, [p.model_dump() for p in rule_sets])
    template_check.refuse(template_check.hits({label: template}, documents, phrases))


@router.post("/generation-templates", response_model=TemplateOut, status_code=201)
async def create_template(
    body: TemplateCreate, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> TemplateOut:
    who = await resolve_who(actor, db)
    await _check_template(
        db,
        body.name,
        body.body.model_dump(mode="json"),
        body.check_rule_sets,
        body.check_phrases,
    )
    row = await template_service.create(
        db,
        who,
        name=body.name,
        kind=body.kind,
        description=body.description,
        body=body.body,
        behaviour_key=body.behaviour_key,
    )
    return template_service.template_out(row)


@router.get("/generation-templates/{template_id}", response_model=TemplateOut)
async def get_template(template_id: str, db: AsyncSession = Depends(get_db)) -> TemplateOut:
    await template_service.ensure_builtins(db)
    return template_service.template_out(await template_service.get(db, template_id))


@router.post(
    "/generation-templates/{template_id}/clone", response_model=TemplateOut, status_code=201
)
async def clone_template(
    template_id: str,
    body: TemplateClone,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> TemplateOut:
    who = await resolve_who(actor, db)
    source = await template_service.get(db, template_id)
    new_body = body.body.model_dump(mode="json") if body.body is not None else dict(source.body)
    if body.substitutions:  # 017 FR-017.59: JSON Pointer substitutions into the copied body
        from ....services.recipe_service import substitute

        new_body = substitute(
            new_body,
            [s.model_dump() for s in body.substitutions],
            what=f"template {source.name}@{source.version}",
            read_with={
                "tool": "dataworks_get_generation_template",
                "args": {"template_id": source.id},
            },
        )
    await _check_template(db, source.name, new_body, body.check_rule_sets, body.check_phrases)
    row = await template_service.clone(
        db,
        who,
        template_id,
        body=TemplateBody.model_validate(new_body) if body.substitutions else body.body,
        description=body.description,
        behaviour_key=body.behaviour_key,
        keep_key="behaviour_key" not in body.model_fields_set,
    )
    return template_service.template_out(row)


# --- runs -----------------------------------------------------------------------------------


@router.post("/generation-runs/plan", response_model=PlanOut)
async def plan_run(
    body: GenerationPlanIn, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> PlanOut:
    """A dry run of ``POST /generation-runs``: every guard, counts and identities; writes nothing.
    ``assume_model`` plans against a model that is not resident yet (MCP gap G-b)."""
    run = GenerationRunCreate.model_validate(body.model_dump(exclude={"assume_model"}))
    return (await svc.plan(db, run, actor.origin, assume_model=body.assume_model)).out


@router.post(
    "/generation-runs",
    response_model=GenerationRunOut,
    status_code=202,
    responses={202: {"description": "The run's first job is queued"}},
)
async def start_run(
    body: GenerationRunCreate, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> JSONResponse:
    who = await resolve_who(actor, db)  # NO_IDENTITY
    planned = await svc.plan(db, body, who.origin)
    run = await svc.start(db, body, planned, who)
    out = await svc.run_out(db, run)
    return JSONResponse(status_code=202, content=out.model_dump(mode="json"))


@router.get("/generation-runs", response_model=GenerationRunList)
async def list_runs(
    input_version_id: uuid.UUID | None = Query(None),
    state: str | None = Query(None, max_length=24),
    mode: str | None = Query(
        None, pattern="^(standard|steered_pairs|minimal_pairs|carrier_slot|carrier_instructed)$"
    ),
    include_archived: bool = Query(False, description="Also list archived runs."),
    page: Page = Depends(paging),
    behaviour_key: str | None = Depends(behaviour_filter),
    db: AsyncSession = Depends(get_db),
) -> GenerationRunList:
    rows, total = await svc.list_runs(
        db,
        input_version_id=uuid_filter(input_version_id),
        state=state,
        mode=mode,
        page=page.page,
        limit=page.limit,
        include_archived=include_archived,
        behaviour_key=behaviour_key,
    )
    return GenerationRunList(
        items=[await svc.run_out(db, r) for r in rows],
        total=total,
        page=page.page,
        limit=page.limit,
    )


@router.post("/generation-runs/preview", response_model=PreviewOut)
async def preview(body: PreviewRequest, db: AsyncSession = Depends(get_db)) -> PreviewOut:
    """≤ 5 prompts, ≤ 60 s, no lease, refuse-load; writes no row, no file and no job."""
    return await svc.preview(db, body)


@router.post("/generation-runs/independence-check", response_model=IndependenceOut)
async def independence_check(
    body: IndependenceRequest, db: AsyncSession = Depends(get_db)
) -> IndependenceOut:
    return await svc.independence(db, body)


@router.post("/steering-settings/compare", response_model=CompareOut)
async def compare_settings(body: CompareRequest, db: AsyncSession = Depends(get_db)) -> CompareOut:
    return await svc.compare(db, body)


@router.get("/generation-runs/{run_id}", response_model=GenerationRunOut)
async def get_run(run_id: str, db: AsyncSession = Depends(get_db)) -> GenerationRunOut:
    return await svc.run_out(db, await svc.get_run(db, run_id))


def _texts(run_id: str, wanted: set[tuple[str, int]]) -> dict[tuple[str, int], Any]:
    with get_sync_db() as session:
        return record_store.records_for(session, run_id, wanted)


def _pair_texts(
    run_id: str, wanted: set[tuple[str, int]]
) -> dict[tuple[str, int], tuple[str | None, str | None]]:
    """``(prompt, text)`` per record, the shape the pairs route unpacks. ``_texts`` answers whole
    records since FU-7a gap (t) (``35f29d12``); the pairs route kept unpacking tuples and answered
    500 for every run with a pair (found by 023's called-route case, train D1, 2026-11-28)."""
    with get_sync_db() as session:
        return record_store.texts_for(session, run_id, wanted)


#: Why a ``messages=true`` read leaves ``messages`` null (FU-7a gap (t)).
EXPANDED_NOTE = (
    "This run has an expand stage: its respond requests were rendered from the expanded prompts, "
    "not from the seed rows, so their messages are not rebuilt here; read the expand records' text."
)
NO_SEEDS_NOTE = "This run recorded no seed rows yet, so its messages cannot be rebuilt."


def _messages(
    run: Any, rows: list[GenerationRecord]
) -> tuple[dict[tuple[str, int], list[dict[str, Any]]], str | None]:
    """FU-7a gap (t): each record's request messages, rendered from its template and its seed row
    (the run's own ``seeds.parquet``) with the run's slot token, by the run's own functions. A
    carrier run's records store ``prompt: ""`` (a plan row has no prompt), so this is the only way
    to read a discard against what its template sent."""
    if "expand" in (run.stages or []):
        return {}, EXPANDED_NOTE
    seeds = record_store.read_seeds(run.id)
    if seeds is None:
        return {}, NO_SEEDS_NOTE
    by_position = {int(r["position"]): r for r in seeds.to_pylist()}
    with get_sync_db() as session:
        bodies = {
            t.id: t.body
            for t in session.execute(
                select(GenerationTemplate).where(
                    GenerationTemplate.id.in_({r.template_id for r in rows if r.template_id})
                )
            ).scalars()
        }
    out: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for r in rows:
        seed = by_position.get(int(r.seed_position))
        body = bodies.get(r.template_id or "")
        if seed is None or body is None:
            continue
        values = seed_selection.unit_values(
            json.loads(seed["values"] or "{}"), str(seed["prompt"] or ""), run.slot_token
        )
        out[(r.stage, int(r.record_index))] = seed_selection.render_messages(body, values)
    return out, None


@router.get("/generation-runs/{run_id}/records", response_model=RecordPage)
async def get_records(
    run_id: str,
    outcome: str | None = Query(None, pattern="^(generated|discarded|skipped)$"),
    stage: str | None = Query(None, pattern="^(expand|respond)$"),
    messages: bool = Query(
        False,
        description="Also return each record's request messages, rendered from its template and "
        "seed row (large: a template's system message is sent with every record).",
    ),
    page: Page = Depends(paging),
    db: AsyncSession = Depends(get_db),
) -> RecordPage:
    run = await svc.get_run(db, run_id)
    query = select(GenerationRecord).where(GenerationRecord.run_id == run_id)
    if outcome:
        query = query.where(GenerationRecord.outcome == outcome)
    if stage:
        query = query.where(GenerationRecord.stage == stage)
    total = int((await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one())
    rows = list(
        (
            await db.execute(
                query.order_by(GenerationRecord.stage, GenerationRecord.record_index)
                .offset(page.offset)
                .limit(page.limit)
            )
        ).scalars()
    )
    texts = await run_in_threadpool(_texts, run_id, {(r.stage, int(r.record_index)) for r in rows})
    rendered, note = await run_in_threadpool(_messages, run, rows) if messages else ({}, None)
    # W3-d: which of these records a retry superseded (the record one stride above exists).
    later = {
        (str(st), int(i))
        for st, i in (
            await db.execute(
                select(GenerationRecord.stage, GenerationRecord.record_index).where(
                    GenerationRecord.run_id == run_id,
                    GenerationRecord.record_index.in_(
                        [int(r.record_index) + rules.RETRY_STRIDE for r in rows]
                    ),
                )
            )
        ).all()
    }
    items = []
    for r in rows:
        record = texts.get((r.stage, int(r.record_index)))
        items.append(
            RecordOut(
                stage=r.stage,
                record_index=int(r.record_index),
                seed_position=r.seed_position,
                row_key=r.row_key,
                seed_row_key=r.seed_row_key,
                prompt_row_key=r.prompt_row_key,
                response_index=r.response_index,
                side=r.side,
                template_id=r.template_id,
                model_id=r.model_id,
                model_revision=r.model_revision,
                requested_set_hash=r.requested_set_hash,
                reported_steering=r.reported_steering,
                steering_check=r.steering_check,
                check_reasons=list(r.check_reasons),
                seed_sent=r.seed_sent,
                seed_confirmed=r.seed_confirmed,
                latency_ms=r.latency_ms,
                finish_reason=r.finish_reason,
                outcome=r.outcome,
                reason_code=r.reason_code,
                chunk_index=r.chunk_index,
                prompt=record.prompt if record else None,
                text=record.text if record else None,
                slot_repaired_from=(
                    list(record.slot_repaired_from)
                    if record and record.slot_repaired_from
                    else None
                ),
                messages=rendered.get((r.stage, int(r.record_index))) if messages else None,
                attempt=rules.attempt_of(int(r.record_index)),
                retry_of=(
                    int(r.record_index) - rules.RETRY_STRIDE
                    if r.record_index >= rules.RETRY_STRIDE
                    else None
                ),
                superseded_by=(
                    int(r.record_index) + rules.RETRY_STRIDE
                    if (r.stage, int(r.record_index) + rules.RETRY_STRIDE) in later
                    else None
                ),
            )
        )
    return RecordPage(
        items=items, total=total, page=page.page, limit=page.limit, messages_note=note
    )


@router.get("/generation-runs/{run_id}/breakdown", response_model=GenerationBreakdownOut)
async def get_breakdown(
    run_id: str,
    column: str | None = Query(
        None,
        min_length=1,
        max_length=200,
        description="The input column to count by (default: the run's template_map column, a "
        "carrier run's genre).",
    ),
    db: AsyncSession = Depends(get_db),
) -> GenerationBreakdownOut:
    """A run's records by outcome per template and per value of one input column, with no row
    text (MCP gap W3-a, 2026-11-26)."""
    return await breakdown_service.breakdown(db, await svc.get_run(db, run_id), column)


@router.get("/generation-runs/{run_id}/pairs", response_model=PairPage)
async def get_pairs(
    run_id: str, page: Page = Depends(paging), db: AsyncSession = Depends(get_db)
) -> PairPage:
    await svc.get_run(db, run_id)
    query = select(GenerationPair).where(GenerationPair.run_id == run_id)
    total = int((await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one())
    rows = list(
        (
            await db.execute(
                query.order_by(GenerationPair.chunk_index, GenerationPair.record_index_a)
                .offset(page.offset)
                .limit(page.limit)
            )
        ).scalars()
    )
    wanted = {("respond", int(p.record_index_a)) for p in rows} | {
        ("respond", int(p.record_index_b)) for p in rows
    }
    texts = await run_in_threadpool(_pair_texts, run_id, wanted)
    headers: dict[int, str | None] = {}
    if rows:
        for rec in (
            await db.execute(
                select(GenerationRecord).where(
                    GenerationRecord.run_id == run_id,
                    GenerationRecord.stage == "respond",
                    GenerationRecord.record_index.in_([i for _, i in wanted]),
                )
            )
        ).scalars():
            headers[int(rec.record_index)] = rec.reported_steering
    items = []
    for p in rows:
        prompt_a, text_a = texts.get(("respond", int(p.record_index_a)), (None, None))
        _, text_b = texts.get(("respond", int(p.record_index_b)), (None, None))
        items.append(
            PairOut(
                prompt_row_key=p.prompt_row_key,
                pair_index=p.pair_index,
                record_index_a=int(p.record_index_a),
                record_index_b=int(p.record_index_b),
                chosen_side=p.chosen_side,
                shared_seed=int(p.shared_seed),
                prompt=prompt_a,
                text_a=text_a,
                text_b=text_b,
                steering_a=headers.get(int(p.record_index_a)),
                steering_b=headers.get(int(p.record_index_b)),
            )
        )
    return PairPage(items=items, total=total, page=page.page, limit=page.limit)


@router.post("/generation-runs/{run_id}/archive", response_model=GenerationRunOut)
async def archive_run(
    run_id: str,
    body: ArchiveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> GenerationRunOut:
    """Hide a finished run from default lists and pickers; its records stay readable."""
    who = await resolve_who(actor, db)
    run = await archive_service.set_archived(
        db, "generation_run", run_id, who, archived=True, reason=body.reason if body else None
    )
    return await svc.run_out(db, run)


@router.post("/generation-runs/{run_id}/unarchive", response_model=GenerationRunOut)
async def unarchive_run(
    run_id: str,
    body: ArchiveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> GenerationRunOut:
    who = await resolve_who(actor, db)
    run = await archive_service.set_archived(
        db, "generation_run", run_id, who, archived=False, reason=body.reason if body else None
    )
    return await svc.run_out(db, run)


@router.post("/generation-runs/{run_id}/cancel", response_model=GenerationRunOut)
async def cancel_run(run_id: str, db: AsyncSession = Depends(get_db)) -> GenerationRunOut:
    return await svc.run_out(db, await svc.cancel(db, run_id))


@router.post("/generation-runs/{run_id}/resume", response_model=GenerationRunOut)
async def resume_run(
    run_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> GenerationRunOut:
    who = await resolve_who(actor, db)
    return await svc.run_out(db, await svc.resume(db, run_id, who))


@router.post(
    "/generation-runs/{run_id}/candidate-build",
    status_code=202,
    response_model=None,
    responses={
        200: {"model": VersionOut, "description": "The version already built from this request."},
        202: {"model": BuildAccepted, "description": "The build job, new or already running."},
    },
)
async def candidate_build(
    run_id: str,
    body: CandidateBuildRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> JSONResponse:
    """Build candidate version C through 002 (``200`` existing version or ``202`` with the job)."""
    who = await resolve_who(actor, db)
    request = await svc.candidate_request(db, run_id, who, body.seed)
    return await build_respond(db, actor, request)


# --- diversity ------------------------------------------------------------------------------


def _report_out(row: Any) -> DiversityReportOut:
    return DiversityReportOut(
        id=row.id,
        version_id=str(row.version_id),
        reference_version_id=str(row.reference_version_id) if row.reference_version_id else None,
        column=row.column,
        method_hash=row.method_hash,
        method_version=diversity_service.method_version_of(row.method),
        method=row.method,
        splits=list(row.splits),
        sample_size=row.sample_size,
        seed=int(row.seed),
        embedding_identity=row.embedding_identity,
        clustering=row.clustering,
        figures=row.figures,
        checks=list(row.checks),
        verdict=row.verdict,
        reason=row.reason,
        job_id=row.job_id,
        created_by=row.created_by,
        created_by_origin=row.created_by_origin,
        created_at=row.created_at,
    )


def _latest(version_id: str, column: str | None) -> tuple[Any, str | None]:
    with get_sync_db() as session:
        row = diversity_service.latest(session, version_id, column)
        if row is not None:
            session.expunge(row)
            return row, None
        job = (
            diversity_service.live_job(session, version_id, column) if column is not None else None
        )
        return None, job


@router.get("/versions/{version_id}/diversity", response_model=DiversityReportOut)
async def get_diversity(
    version_id: str, column: str | None = Query(None, max_length=200)
) -> DiversityReportOut:
    row, job = await run_in_threadpool(_latest, version_path_id(version_id), column)
    if row is None:
        raise NotFoundError(
            "No diversity report for this version"
            + (f" and column {column!r}" if column else "")
            + (f"; job {job} is computing one." if job else "; start one with POST."),
            code="DIVERSITY_REPORT_NOT_FOUND",
            details={"job_id": job},
        )
    return _report_out(row)


def _request(
    version_id: str,
    column: str | None,
    who: str,
    origin: str,
    breakdown_by: list[str] | None = None,
) -> DiversityAccepted:
    from ....services.job_service import dispatch_queued

    with get_sync_db() as session:
        version, chosen = diversity_service.plan_request(session, version_id, column)
        by = diversity_service.check_breakdown(version, breakdown_by)
        job_id = diversity_service.create_job(session, version.id, chosen, who, origin, by)
        dispatch_queued(session)
        return DiversityAccepted(
            job_id=job_id,
            room=get_job_kind("diversity_report").room(job_id),
            column=chosen,
        )


@router.post("/versions/{version_id}/diversity", response_model=DiversityAccepted, status_code=202)
async def request_diversity(
    version_id: str,
    body: DiversityRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> DiversityAccepted:
    """Start a report job (``DIVERSITY_INCOMPARABLE`` before any job when the sides differ)."""
    who = await resolve_who(actor, db)
    return await run_in_threadpool(
        _request, version_path_id(version_id), body.column, who.who, who.origin, body.breakdown_by
    )
