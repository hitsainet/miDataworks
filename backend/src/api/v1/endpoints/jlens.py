"""J-Lens sets (feature 026; FTDD §5.1; FTASKS 9.4): the phase 2 routes under ``/api/v1/jlens``.

- ``POST /jlens/overlap`` runs the composed overlap check (``services/jlens/overlap.run``, through
  ``report_runs.run_report``, the runner the curation routes call); ``GET /jlens/overlap`` reads it
  (``overlap.read``). Overlap never refuses anything (FR-026.20).
- ``GET /jlens/sets`` and ``GET /jlens/sets/{version_id}``: the shelf (FR-026.37).
- ``POST /jlens/sets/{version_id}/send``: the optional download by miWorkbench (FR-026.16). It is
  an integration action: with no miWorkbench configured it refuses ``mistudio_not_configured``.

- ``POST /jlens/fit-corpus/plan`` and ``POST /jlens/fit-corpus`` (FR-026.11): the built-in recipe of
  a model, its band read from miWorkbench when it serves one, else the operator's entry; the dry
  run writes nothing, the build saves the recipe (idempotent by hash) and requests its build.

- ``POST``/``GET /jlens/sets/{version_id}/token-check`` (FR-026.23, phase 3): miWorkbench's
  single-token check over a set's strings, stored as a ``jlens_token_check`` report; with no
  miWorkbench (or no route, or no such model there) it stores ``not_measured`` and refuses nothing.
- ``POST /jlens/watchlist-calibration-sets`` (FR-026.25) and ``POST /jlens/control-vocabularies``
  (FR-026.30), phase 4: save the recipe (idempotent by hash) and request its build.

No route here adds an approval action (FR-026.41).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ....clients import miworkbench_client as mc
from ....core.agent_origin import Actor, get_actor, resolve_who
from ....core.database import get_db, sync_session_factory
from ....core.errors import AppError
from ....schemas.jlens import (
    AnnotationBuildAnswer,
    AnnotationFeaturesImport,
    AnnotationJudging,
    AnnotationJudgingAnswer,
    AnnotationLabelsBuild,
    AnnotationQueues,
    AnnotationQueuesAnswer,
    ControlVocabularyAnswer,
    ControlVocabularyBuild,
    FitCorpusBuild,
    FitCorpusBuildAnswer,
    FitCorpusPlan,
    FitCorpusPlanAnswer,
    JlensSendAnswer,
    JlensSetDetail,
    JlensSetList,
    OverlapReadAnswer,
    OverlapRun,
    OverlapRunAnswer,
    TokenCheckAnswer,
    WatchlistCalibrationAnswer,
    WatchlistCalibrationBuild,
)
from ....services.curation.api import require_version
from ....services.detector_sets import capabilities, integration
from ....services.jlens import (
    annotation,
    calibration,
    control_vocabulary,
    fit_corpus,
    overlap,
    sets,
    token_check,
)
from ....services.operator_port import OperatorRefusal
from ._paging import OptionalPage, optional_paging

router = APIRouter(prefix="/api/v1/jlens", tags=["jlens"])


def _sync(fn: Callable[[Session], Any]) -> Any:
    def run() -> Any:
        with sync_session_factory()() as session:
            return fn(session)

    return run_in_threadpool(run)


@router.post(
    "/overlap",
    response_model=None,
    responses={
        200: {"model": OverlapRunAnswer, "description": "Every report stored or computed inline."},
        202: {"model": OverlapRunAnswer, "description": "At least one report runs as a job."},
    },
)
async def run_overlap(
    body: OverlapRun, actor: Actor = Depends(get_actor), db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    """FR-026.17: the leakage report of the fitting version against the evaluation versions, and
    one contamination report per evaluation version with the fitting version as its benchmark."""
    who = await resolve_who(actor, db)

    def run(session: Session) -> tuple[int, dict[str, Any]]:
        ran = overlap.run(
            session,
            body.fit_version_id,
            body.eval_version_ids,
            near_threshold=body.near_threshold,
            n=body.n,
            n_min=body.n_min,
            started_by=who.who,
            origin=who.origin,
        )
        session.commit()
        statuses = [ran["leakage"].pop("status")] + [
            c.pop("status") for c in ran["contamination"].values()
        ]
        version = require_version(session, body.fit_version_id)
        block = overlap.read(session, version, list(body.eval_version_ids))
        status = 202 if any(s == 202 for s in statuses) else 200
        return status, {"fit_version_id": str(version.id), **ran, "overlap": block}

    status, answer = await _sync(run)
    return JSONResponse(status_code=status, content=answer)


@router.get(
    "/overlap",
    responses={
        200: {"model": OverlapReadAnswer, "description": "The overlap block as it reads now."}
    },
)
async def read_overlap(
    fit_version_id: str = Query(min_length=1),
    eval_version_ids: list[str] | None = Query(default=None, max_length=15),
) -> dict[str, Any]:
    """The overlap block for the named evaluation versions, or those the declaration named."""

    def read(session: Session) -> dict[str, Any]:
        version = require_version(session, fit_version_id)
        return {
            "fit_version_id": str(version.id),
            "overlap": sets.overlap_state(session, version, eval_version_ids),
        }

    result: dict[str, Any] = await _sync(read)
    return result


@router.get(
    "/sets",
    responses={200: {"model": JlensSetList, "description": "The J-Lens sets, newest first."}},
)
async def list_sets(
    model_id: str | None = Query(default=None, min_length=1),
    set_kind: str | None = Query(default=None, min_length=1),
    paging: OptionalPage = Depends(optional_paging),
) -> dict[str, Any]:
    items = await _sync(lambda s: sets.list_sets(s, model_id=model_id, set_kind=set_kind))
    page, meta = paging.cut(items)
    return {"items": page, **meta}


@router.get(
    "/sets/{version_id}",
    responses={200: {"model": JlensSetDetail, "description": "One J-Lens set."}},
)
async def get_set(version_id: str) -> dict[str, Any]:
    result: dict[str, Any] = await _sync(lambda s: sets.get_set(s, version_id))
    return result


def _download(
    base_url: str, repo_id: str, split: str, commit: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One download; the publish commit is pinned when miWorkbench serves ``revision``."""
    try:
        with mc.MiWorkbenchClient(base_url) as client:
            revision = commit if capabilities.read(client, fresh=True).download_revision else None
            body = mc.download_body(repo_id, None, split, revision)
            return body, client.download(repo_id, None, split, revision=revision)
    except mc.MiWorkbenchError as exc:
        raise AppError(
            f"{exc.message} Nothing was sent.",
            code=exc.code,
            status_code=502 if exc.status is None else 409,
            details={"status": exc.status, "detail": exc.detail},
        ) from exc


@router.post(
    "/sets/{version_id}/send",
    responses={200: {"model": JlensSendAnswer, "description": "miWorkbench took the download."}},
)
async def send_set(version_id: str) -> dict[str, Any]:
    """FR-026.16: miWorkbench downloads the published fitting corpus at its publish commit."""
    result: dict[str, Any] = await _sync(
        lambda s: sets.send(s, version_id, integration.require_mistudio, _download)
    )
    return result


@router.post(
    "/fit-corpus/plan",
    responses={200: {"model": FitCorpusPlanAnswer, "description": "The dry run; writes nothing."}},
)
async def plan_fit_corpus(body: FitCorpusPlan, db: AsyncSession = Depends(get_db)) -> Any:
    """FR-026.11: the band and its basis, the rows the recipe's filters keep against the 100-row
    floor (R7), and every refusal a build would meet."""
    return await fit_corpus.plan(db, body)


@router.post(
    "/fit-corpus",
    response_model=None,
    status_code=202,
    responses={
        200: {"model": FitCorpusBuildAnswer, "description": "An identical build exists."},
        202: {"model": FitCorpusBuildAnswer, "description": "The build's job."},
    },
)
async def build_fit_corpus(
    body: FitCorpusBuild, actor: Actor = Depends(get_actor), db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    """FR-026.11: save the built-in recipe with these parameters and its band, then build it."""
    from ._builds import _dispatch

    who = await resolve_who(actor, db)
    try:
        answer = await fit_corpus.build(db, body, who, actor)
    except OperatorRefusal as refusal:
        raise AppError(refusal.message, code=refusal.code, status_code=422) from None
    if answer["build"] == "started":
        await run_in_threadpool(_dispatch)
    return JSONResponse(status_code=200 if answer["build"] == "existing" else 202, content=answer)


@router.post(
    "/sets/{version_id}/token-check",
    responses={200: {"model": TokenCheckAnswer, "description": "The stored token check."}},
)
async def run_token_check(
    version_id: str, actor: Actor = Depends(get_actor), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """FR-026.23: one call per 32 strings to miWorkbench, stored as a report; ``not_measured``
    with its reason when miWorkbench, its route or the model is absent."""
    who = await resolve_who(actor, db)

    def run(session: Session) -> dict[str, Any]:
        answer = token_check.run(session, version_id, started_by=who.who, origin=who.origin)
        session.commit()
        return answer

    result: dict[str, Any] = await _sync(run)
    return result


@router.get(
    "/sets/{version_id}/token-check",
    responses={200: {"model": TokenCheckAnswer, "description": "The newest token check."}},
)
async def read_token_check(version_id: str) -> dict[str, Any]:
    def read(session: Session) -> dict[str, Any]:
        version = require_version(session, version_id)
        found = token_check.read(session, version)
        if found is None:
            raise AppError(
                f"Version {version.number} has no token check; run one.",
                code="jlens_token_check_not_run",
                status_code=404,
                details={
                    "version_id": str(version.id),
                    "next": ["dataworks_run_jlens_token_check"],
                },
            )
        return found

    result: dict[str, Any] = await _sync(read)
    return result


def _build_answer(answer: dict[str, Any]) -> JSONResponse:
    return JSONResponse(status_code=200 if answer["build"] == "existing" else 202, content=answer)


@router.post(
    "/watchlist-calibration-sets",
    response_model=None,
    status_code=202,
    responses={
        200: {"model": WatchlistCalibrationAnswer, "description": "An identical build exists."},
        202: {"model": WatchlistCalibrationAnswer, "description": "The build's job."},
    },
)
async def build_watchlist_calibration_set(
    body: WatchlistCalibrationBuild,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.25: save the calibration recipe for one watchlist and build it."""
    from ._builds import _dispatch

    who = await resolve_who(actor, db)
    try:
        answer = await calibration.build(db, body, who, actor)
    except OperatorRefusal as refusal:
        raise AppError(refusal.message, code=refusal.code, status_code=422) from None
    if answer["build"] == "started":
        await run_in_threadpool(_dispatch)
    return _build_answer(answer)


@router.post(
    "/control-vocabularies",
    response_model=None,
    status_code=202,
    responses={
        200: {"model": ControlVocabularyAnswer, "description": "An identical build exists."},
        202: {"model": ControlVocabularyAnswer, "description": "The build's job."},
    },
)
async def build_control_vocabulary(
    body: ControlVocabularyBuild,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.30: a typed list, an uploaded source or a watchlist document, built into one split
    ``control``."""
    from ._builds import _dispatch

    who = await resolve_who(actor, db)
    try:
        answer = await control_vocabulary.build(db, body, who, actor)
    except OperatorRefusal as refusal:
        raise AppError(refusal.message, code=refusal.code, status_code=422) from None
    if answer["build"] == "started":
        await run_in_threadpool(_dispatch)
    return _build_answer(answer)


# --- annotation sets (phase 5; FR-026.31 - .35) -------------------------------------------------


@router.post(
    "/annotation-features",
    response_model=None,
    status_code=202,
    responses={
        200: {"model": AnnotationBuildAnswer, "description": "An identical build exists."},
        202: {"model": AnnotationBuildAnswer, "description": "The build's job."},
    },
)
async def import_annotation_features(
    body: AnnotationFeaturesImport,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.31: upload ``rows`` (standalone) or pull ``sae_id`` from miWorkbench, then build one
    split ``features``."""
    from ._builds import _dispatch

    who = await resolve_who(actor, db)
    try:
        answer = await annotation.import_features(db, body, who, actor)
    except OperatorRefusal as refusal:
        raise AppError(refusal.message, code=refusal.code, status_code=422) from None
    if answer["build"] == "started":
        await run_in_threadpool(_dispatch)
    return _build_answer(answer)


@router.post(
    "/annotation-runs",
    status_code=201,
    responses={201: {"model": AnnotationJudgingAnswer, "description": "The aggregate run."}},
)
async def start_annotation_judging(
    body: AnnotationJudging,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.32 - .33: two or more judge runs over one features version, from different declared
    families, aggregated; the independence warnings recomputed over them."""
    answer = await annotation.start_judging(db, body, await resolve_who(actor, db))
    return JSONResponse(status_code=201, content=answer)


@router.post(
    "/annotation-queues",
    status_code=201,
    responses={201: {"model": AnnotationQueuesAnswer, "description": "The four queues."}},
)
async def create_annotation_queues(
    body: AnnotationQueues,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.34: judges-disagree, lexical-disagree, stratified and gold queues in one call."""
    answer = await annotation.create_queues(db, body, await resolve_who(actor, db))
    return JSONResponse(status_code=201, content=answer)


@router.post(
    "/annotation-labels",
    response_model=None,
    status_code=202,
    responses={
        200: {"model": AnnotationBuildAnswer, "description": "An identical build exists."},
        202: {"model": AnnotationBuildAnswer, "description": "The build's job."},
    },
)
async def build_annotation_labels(
    body: AnnotationLabelsBuild,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """FR-026.35: the labels set (judge verdicts, the aggregate, the reviewed label, the gate
    columns) built into one split ``labels``."""
    from ._builds import _dispatch

    who = await resolve_who(actor, db)
    try:
        answer = await annotation.build_labels(db, body, who, actor)
    except OperatorRefusal as refusal:
        raise AppError(refusal.message, code=refusal.code, status_code=422) from None
    if answer["build"] == "started":
        await run_in_threadpool(_dispatch)
    return _build_answer(answer)
