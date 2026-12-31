"""Detector-set routes (FTDD 009 section 5.1): sets, checks, sends, results.

- Every write resolves who through ``resolve_who`` (C5); a who in a body is refused by
  ``extra="forbid"``.
- The services are synchronous on a ``Session`` and run through ``AsyncSession.run_sync``, so a
  route and the send worker share one code path. Calls to miWorkbench run in a worker thread. A route
  that measures rows (create, change, check, send, results, agreement) uses ``run_in_own_session``:
  numeric work never runs on ``run_sync``'s greenlet (``core.database``).
- ``POST /detector-sets/{id}/send`` is gated for agents as ``hub_push`` (P-06): one approval covers
  the whole send. The stored request carries the send's ID and its approval digest (FR-009.82); the
  approved replay recomputes the plan and refuses ``approval_mismatch`` when it changed.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import Actor, get_actor, requires_approval_when_agent, resolve_who
from ....core.database import get_db, run_in_own_session
from ....core.env_names import setting_name
from ....core.errors import AppError
from ....core.sibling_origins import Sibling, call_base
from ....schemas.answers_detector_sets import (
    AgreementReportAnswer,
    DetectorResultsAnswer,
    DetectorSendAnswer,
    DetectorSendList,
    DetectorSetAnswer,
    DetectorSetChanged,
    DetectorSetCreated,
    DetectorSetListAnswer,
    DetectorSetReread,
    DetectorSetWithSends,
    GroupSendStarted,
    LeakageRepairPlan,
    ReproductionLinkAnswer,
    ReproductionLinkList,
    RewardMarkAnswer,
    RewardMarkList,
    SendCancelled,
    SendResumed,
    SendStarted,
    SetChecksFull,
    SetChecksSummary,
)
from ....schemas.detector_sets import (
    AgreementReportIn,
    DetectorSetCreate,
    DetectorSetUpdate,
    GroupSendRequest,
    ReproductionLinkIn,
    RewardMarkIn,
    SendRequest,
)
from ....services import probe_architecture as arch
from ....services.detector_sets import integration, set_service
from ....services.detector_sets.set_service import Who
from ._paging import OptionalPage, Page, behaviour_filter, optional_paging, paging

router = APIRouter(prefix="/api/v1", tags=["detector-sets"])


async def _who(actor: Actor, db: AsyncSession) -> Who:
    resolved = await resolve_who(actor, db)
    return Who(resolved.who, resolved.origin)


@router.post(
    "/detector-sets",
    status_code=201,
    responses={
        201: {
            "model": DetectorSetCreated,
            "description": "The set, and where its definition came from",
        }
    },
)
async def create_detector_set(
    body: DetectorSetCreate,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    """Create a detector set: four kinds of role bound to version splits (FR-009.1 - FR-009.8)."""
    who = await _who(actor, db)
    data = body.model_dump(mode="json")

    def run(s: Any) -> dict[str, Any]:
        how: dict[str, Any] = {}
        row = set_service.create_set(s, data, who, how=how)
        return {**set_service.set_out(s, row), **how}

    return await run_in_own_session(run)


@router.get(
    "/detector-sets",
    responses={200: {"model": DetectorSetListAnswer, "description": "A page of sets"}},
)
async def list_detector_sets(
    archived: bool | None = Query(None),
    page: Page = Depends(paging),
    behaviour_key: str | None = Depends(behaviour_filter),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Sets with their role summary, last send state and last result rung (FR-009.13)."""

    def run(s: Any) -> dict[str, Any]:
        rows, total = set_service.list_sets(
            s, page=page.page, limit=page.limit, archived=archived, behaviour_key=behaviour_key
        )
        return {
            "items": [set_service.set_summary(s, r) for r in rows],
            "total": total,
            "page": page.page,
            "limit": page.limit,
        }

    return await db.run_sync(run)


@router.get(
    "/detector-sets/{set_id}",
    responses={
        200: {
            "model": DetectorSetWithSends,
            "description": "The set with its roles, profiles and sends",
        }
    },
)
async def get_detector_set(set_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """A set with its roles, cached length profiles, sends and latest results."""

    def run(s: Any) -> dict[str, Any]:
        from ....services.detector_sets import send_service

        out = set_service.set_out(s, set_service.get_set(s, set_id))
        out["sends"] = [send_service.send_summary(x) for x in send_service.sends_of(s, set_id)]
        return out

    return await db.run_sync(run)


@router.patch(
    "/detector-sets/{set_id}",
    responses={200: {"model": DetectorSetChanged, "description": "The changed set"}},
)
async def update_detector_set(
    set_id: str,
    body: DetectorSetUpdate,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    """Change any set or role field. Previous sends keep their snapshots (FR-009.12)."""
    await _who(actor, db)
    # Only the TOP level omits unset fields (an absent field leaves it). ``exclude_unset`` applies
    # at every depth, so it stored a role's ``negatives_basis`` and a supplied
    # ``behaviour_definition`` with fewer keys than ``POST`` stores (train D-3; 023 P3 debt).
    data = {k: v for k, v in body.model_dump(mode="json").items() if k in body.model_fields_set}

    def run(s: Any) -> dict[str, Any]:
        how: dict[str, Any] = {}
        row = set_service.update_set(s, set_id, data, how=how)
        return {**set_service.set_out(s, row), **how}

    return await run_in_own_session(run)


@router.post(
    "/detector-sets/{set_id}/archive",
    responses={200: {"model": DetectorSetAnswer, "description": "The archived set"}},
)
async def archive_detector_set(
    set_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Archive a set. A set referenced by a send is never deleted (FR-009.13)."""
    await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        return set_service.set_out(s, set_service.archive_set(s, set_id))

    return await db.run_sync(run)


@router.post(
    "/detector-sets/{set_id}/unarchive",
    responses={200: {"model": DetectorSetAnswer, "description": "The set, listed again"}},
)
async def unarchive_detector_set(
    set_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Bring an archived set back to the default list (ENH-014 D12). Ungated (D14 class 4): it
    restores a listing flag, and nothing is lost either way."""
    await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        return set_service.set_out(s, set_service.unarchive_set(s, set_id))

    return await db.run_sync(run)


@router.post(
    "/detector-sets/{set_id}/behaviour-definition/reread",
    responses={
        200: {
            "model": DetectorSetReread,
            "description": "The set with the catalogue's current definition",
        }
    },
)
async def reread_behaviour_definition(
    set_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """ENH-006 G20: the set takes miWorkbench's catalogue's CURRENT definition of its behaviour (and
    its positive meaning), recording the one it replaces and who asked. The versions it binds
    keep theirs. Refused with the reason when the catalogue cannot answer; nothing changes."""
    who = await _who(actor, db)
    return await run_in_own_session(lambda s: set_service.reread_definition(s, set_id, who))


@router.post(
    "/detector-sets/{set_id}/leakage-repair/plan",
    responses={
        200: {"model": LeakageRepairPlan, "description": "The repair per role that gives rows up"}
    },
)
async def plan_leakage_repair(set_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """The repair D-4 names (PII run F-4): per role that gives rows up, the rows it loses and a
    one-step drop_leakage_pairs recipe pinned to the leakage report D-4 read. D-4's report and its
    pairs file are stored when this is the first read at these parameters (the recipe needs them),
    so it is not read-only; nothing else is written, and building the recipe is an ordinary build.
    """
    from ....services.detector_sets import leakage_repair

    return await db.run_sync(lambda s: leakage_repair.plan(s, set_id))


@router.post(
    "/detector-sets/{set_id}/checks",
    responses={
        200: {
            "model": SetChecksFull | SetChecksSummary,
            "description": "The checks: in full, or with detail=summary their summary",
        }
    },
)
async def check_detector_set(
    set_id: str,
    detail: Literal["full", "summary"] = Query("full"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """D-1 to D-9 and D-11 with reasons and next steps, the label values each mapping must cover, and the
    length profiles (FR-009.5, FR-009.9, FR-009.14). ``detail=summary`` keeps every verdict and
    reason and cuts the profiles and histograms (e2e run G9)."""
    from ....core.compact import summarise_checks

    result: dict[str, Any] = await run_in_own_session(lambda s: set_service.run_checks(s, set_id))
    return summarise_checks(result) if detail == "summary" else result


# --- sends -------------------------------------------------------------------------------------


async def _send_facts(values: dict[str, Any], db: AsyncSession) -> dict[str, Any]:
    """Stored inside the approval's digest: the send's future ID and its approval digest
    (FR-009.82), and the 008 publish digests the approval covers (P-06)."""
    from ....services.detector_sets import send_service

    body: SendRequest = values["body"]
    who = Who("agent", "agent")
    return await db.run_sync(
        lambda s: send_service.approval_facts(
            s,
            values["set_id"],
            explicit_repos=body.repositories,
            namespace=body.namespace,
            visibility=body.visibility,
            who=who,
        )
    )


def _send_summary(payload: dict[str, Any]) -> str:
    return (
        f"Send detector set {payload.get('set_name')} to miWorkbench: publish "
        f"{len(payload.get('repositories') or {})} version(s) "
        f"({payload.get('visibility')}) and register {payload.get('registrations')} view(s)."
    )


async def _group_facts(values: dict[str, Any], db: AsyncSession) -> dict[str, Any]:
    """017 TD-017.29: one approval binding every set's send ID and digest, every version and
    repository, and every publish digest (a shared version once)."""
    from ....services.detector_sets import send_service

    body: GroupSendRequest = values["body"]
    who = Who("agent", "agent")
    return await db.run_sync(
        lambda s: send_service.group_facts(
            s,
            body.set_ids,
            explicit_repos=body.repositories,
            namespace=body.namespace,
            visibility=body.visibility,
            who=who,
        )
    )


def _group_summary(payload: dict[str, Any]) -> str:
    sends = payload.get("sends") or []
    return (
        f"Send {len(sends)} detector set(s) to miWorkbench ("
        + ", ".join(str(x.get("set_name")) for x in sends)
        + f"): publish {len(payload.get('repositories') or {})} version(s) "
        f"({payload.get('visibility')}) once each and register {payload.get('registrations')} "
        "view(s)."
    )


@router.post(
    "/detector-sets/send",
    status_code=202,
    response_model=None,
    responses={
        202: {"model": GroupSendStarted, "description": "The operator's sends, one per set"}
    },
)
@requires_approval_when_agent("hub_push", enrich=_group_facts, summary=_group_summary)
async def send_detector_sets(
    body: GroupSendRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    """017 TD-017.29 (FR-017.30, FR-017.50): send several sets (a behaviour's main set and its
    sub-question sets) under ONE approval: one send per set sharing a ``send_group_id``, each
    shared version published once. Operator: the jobs start at once. Agent: ``202``."""
    from ....services.detector_sets import send_service

    who = await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        group_id, sends = send_service.start_group(
            s,
            body.set_ids,
            explicit_repos=body.repositories,
            namespace=body.namespace,
            visibility=body.visibility,
            who=who,
            approval_id=actor.approval_id,
        )
        return {
            "send_group_id": group_id,
            "sends": [
                {"set_id": x.set_id, "send_id": x.id, "job_id": x.job_id, "state": x.state}
                for x in sends
            ],
        }

    return await run_in_own_session(run)


@router.post(
    "/detector-sets/{set_id}/send",
    status_code=202,
    response_model=None,
    responses={202: {"model": SendStarted, "description": "The operator's send, queued"}},
)
@requires_approval_when_agent("hub_push", enrich=_send_facts, summary=_send_summary)
async def send_detector_set(
    set_id: str,
    body: SendRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    """Publish each version, download it into miWorkbench and register every role (FR-009.17 -
    FR-009.25). Operator: the job starts at once. Agent: ``202`` with an approval ID (P-06)."""
    from ....services.detector_sets import send_service

    who = await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        send = send_service.start(
            s,
            set_id,
            explicit_repos=body.repositories,
            namespace=body.namespace,
            visibility=body.visibility,
            who=who,
            approval_id=actor.approval_id,
        )
        return {"id": send.id, "send_id": send.id, "job_id": send.job_id, "state": send.state}

    return await run_in_own_session(run)


@router.get(
    "/detector-sets/{set_id}/sends",
    responses={200: {"model": DetectorSendList, "description": "The set's sends"}},
)
async def list_detector_sends(
    set_id: str,
    paging: OptionalPage = Depends(optional_paging),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from ....services.detector_sets import send_service

    def run(s: Any) -> dict[str, Any]:
        set_service.get_set(s, set_id)
        sends, meta = paging.cut(list(send_service.sends_of(s, set_id)))
        return {"items": [send_service.send_summary(x) for x in sends], **meta}

    return await db.run_sync(run)


#: A send state, or ``active`` (queued or running). Pinned to ``SEND_STATES`` by
#: ``tests/integration/detector_sets/test_list_sends_across_sets.py``.
SendStateFilter = Literal[
    "active",
    "awaiting_approval",
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
    "rejected",
]


@router.get(
    "/detector-sends",
    responses={200: {"model": DetectorSendList, "description": "Sends of every set, newest first"}},
)
async def list_sends_across_sets(
    set_id: str | None = Query(None, description="Only this set's sends."),
    state: SendStateFilter | None = Query(
        None, description="Only sends in this state; active is queued or running."
    ),
    paging: OptionalPage = Depends(optional_paging),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Sends of every detector set, newest first (2026-11-11): one reading answers "is any send
    in flight anywhere?" (``state=active``). ``set_id`` narrows to one set and refuses an unknown
    one, as the per-set list does."""
    from ....services.detector_sets import send_service

    def run(s: Any) -> dict[str, Any]:
        if set_id is not None:
            set_service.get_set(s, set_id)
        sends, meta = paging.cut(send_service.sends_matching(s, set_id=set_id, state=state))
        return {"items": [send_service.send_summary(x) for x in sends], **meta}

    return await db.run_sync(run)


@router.get(
    "/detector-sends/{send_id}",
    responses={
        200: {
            "model": DetectorSendAnswer,
            "description": "The send with its snapshot, checks and steps",
        }
    },
)
async def get_detector_send(
    send_id: str,
    detail: Literal["full", "summary"] = Query("full"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """A send with its snapshot, checks, steps and the run-request skeleton (FR-009.29).
    ``summary`` (ENH-006 G34) gives each step's miWorkbench request body as its size and hash."""
    from ....services.detector_sets import send_service

    return await db.run_sync(
        lambda s: send_service.send_out(
            s, send_service.get_send(s, send_id), bodies=detail == "full"
        )
    )


@router.post(
    "/detector-sends/{send_id}/resume",
    status_code=202,
    responses={202: {"model": SendResumed, "description": "A new job for the send"}},
)
async def resume_detector_send(
    send_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """A new job for the same send; recorded steps are never repeated (FR-009.27)."""
    from ....services.detector_sets import send_service

    who = await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        send = send_service.resume(s, send_id, who)
        return {"send_id": send.id, "job_id": send.job_id, "state": send.state}

    return await db.run_sync(run)


@router.post(
    "/detector-sends/{send_id}/cancel",
    responses={200: {"model": SendCancelled, "description": "The job's status after the cancel"}},
)
async def cancel_detector_send(
    send_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Cancel the send's job; it stops at the next step boundary (ADR-007)."""
    from ....services.detector_sets import send_service
    from ....services.job_service import JobService

    await _who(actor, db)
    send = await db.run_sync(lambda s: send_service.get_send(s, send_id))
    job, detail = await JobService.cancel(db, send.job_id, "cancelled from the detector set")
    if job.status == "cancelled":
        await db.run_sync(lambda s: send_service.mark(s, send_id, "cancelled"))
    return {"send_id": send_id, "job_id": job.id, "status": job.status, "detail": detail}


# --- results -----------------------------------------------------------------------------------


@router.post(
    "/detector-sets/{set_id}/results/refresh",
    responses={200: {"model": DetectorResultsAnswer, "description": "The new results snapshot"}},
)
async def refresh_probe_results(
    set_id: str, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Read miWorkbench's runs, probes and reports for the set's latest send into a new snapshot
    (FR-009.31 - FR-009.41). miWorkbench unreachable: ``502``, the previous snapshot is kept."""
    import anyio

    from ....clients import miworkbench_client as mc
    from ....services.detector_sets import results_service
    from ....services.detector_sets.errors import DetectorSetError

    integration.require_mistudio("Refreshing results")
    who = await _who(actor, db)

    def view_of(s: Any) -> Any:
        set_service.get_set(s, set_id)
        return results_service.send_view(s, results_service.latest_completed_send(s, set_id))

    view = await db.run_sync(view_of)

    def fetch() -> Any:
        # C2 (020): a send stored under a previous miWorkbench origin is read at the current one.
        with mc.MiWorkbenchClient(call_base(Sibling.MIWORKBENCH, view.base_url)) as client:
            return results_service.collect(client, view)

    try:
        collected = await anyio.to_thread.run_sync(fetch)
    except mc.MiWorkbenchNotJson as exc:
        raise DetectorSetError("mistudio_not_json", exc.message) from exc
    except mc.MiWorkbenchError as exc:
        raise DetectorSetError(
            "mistudio_unreachable",
            f"{exc.message} The previous snapshot is kept.",
            {"status": exc.status},
        ) from exc
    return await run_in_own_session(
        lambda s: results_service.results_out(
            results_service.store(s, set_id, view, collected, who)
        )
    )


@router.get(
    "/detector-sets/{set_id}/results",
    responses={200: {"model": DetectorResultsAnswer, "description": "A stored results snapshot"}},
)
async def get_probe_results(
    set_id: str,
    snapshot: str = Query("latest", max_length=64),
    architecture: str | None = Query(None, max_length=48, description=arch.FILTER_DESCRIPTION),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """A stored results snapshot; reward-marked probes are never in ``evaluations`` (FR-009.70).
    ``architecture`` filters both probe lists; ``architecture_counts`` counts the whole snapshot."""
    from ....services.detector_sets import results_service

    return await db.run_sync(
        lambda s: results_service.results_out(
            results_service.snapshot(s, set_id, snapshot), architecture
        )
    )


# --- reward marks and agreement reports ---------------------------------------------------------


@router.post(
    "/reward-marks",
    status_code=201,
    responses={201: {"model": RewardMarkAnswer, "description": "The mark"}},
)
async def mark_reward_probe(
    body: RewardMarkIn, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Mark a miWorkbench probe as used as a training reward. There is no unmark (TQ9)."""
    from ....services.detector_sets import reward_marks

    base_url = integration.require_mistudio("Marking a probe as a training reward")
    who = await _who(actor, db)

    def run(s: Any) -> dict[str, Any]:
        return reward_marks.mark_out(
            reward_marks.mark(
                s,
                base_url=base_url,
                probe_id=body.mistudio_probe_id,
                reason=body.reason,
                who=who,
                source=who.origin,
            )
        )

    return await db.run_sync(run)


@router.get(
    "/reward-marks",
    responses={200: {"model": RewardMarkList, "description": "Every reward mark"}},
)
async def list_reward_marks(
    paging: OptionalPage = Depends(optional_paging), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    from ....services.detector_sets import reward_marks

    def run(s: Any) -> dict[str, Any]:
        marks, meta = paging.cut(list(reward_marks.list_marks(s)))
        return {"items": [reward_marks.mark_out(m) for m in marks], **meta}

    return await db.run_sync(run)


@router.post(
    "/agreement-reports",
    status_code=201,
    responses={201: {"model": AgreementReportAnswer, "description": "The stored report"}},
)
async def create_agreement_report(
    body: AgreementReportIn, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Probe and judge on the same rows: two AUROCs, agreement, kappa (FR-009.52 - FR-009.56). No
    miWorkbench judge run is started (T-48)."""
    from ....core.agent_origin import Who as OriginWho
    from ....schemas.review import LabelReviewQueueCreate
    from ....services.detector_sets import agreement
    from ....services.review import queue_service

    who = await _who(actor, db)
    data = body.model_dump(mode="json")
    row = await run_in_own_session(lambda s: agreement.prepare(s, data, who))
    disagreements = list(row.figures.get("disagreements") or [])
    if body.send_disagreements_to_review and disagreements:
        # FR-009.53 / FR-006.40: the queue is opened first, so the (append-only) report names it.
        queue = await queue_service.create_label_review(
            db,
            LabelReviewQueueCreate(
                kind="label_review",
                label_run_id=body.judge_label_run_id,
                row_keys=disagreements,
            ),
            OriginWho(who.who, who.origin),  # type: ignore[arg-type]
        )
        row.review_queue_id = queue.id
    return await db.run_sync(lambda s: agreement.report_out(agreement.save(s, row)))


@router.get(
    "/agreement-reports/{report_id}",
    responses={200: {"model": AgreementReportAnswer, "description": "The report"}},
)
async def get_agreement_report(
    report_id: str, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    from ....services.detector_sets import agreement

    return await db.run_sync(lambda s: agreement.report_out(agreement.get(s, report_id)))


# --- reproduction links (FR-009.77 option (b), operator decision 2026-10-07) --------------------


def _link_summary(payload: dict[str, Any]) -> str:
    body = payload.get("body") or {}
    return (
        f"Link version {body.get('version_id')} split {body.get('split')!r} to miWorkbench's "
        f"evaluation of probe {body.get('mistudio_probe_id')} on view "
        f"{body.get('probe_dataset_id')}: the reproduction gate would compare miServer's AUROC with "
        "that recorded interval."
    )


async def _link_version_exists(values: dict[str, Any], db: AsyncSession) -> bool:
    """Always gated, but a link naming a version this deployment does not hold, one that is not
    completed (a deleted version included) or a split it lacks is refused before an approval is
    queued (the G22 rule, review minor 4). The checks are the route's own
    (``set_service._version``, ``_require_completed``, ``_split``), so the refusal is the one the
    route would give after the click. miWorkbench's ids are checked by the route itself, after
    approval: reading them here would call miWorkbench inside the gate."""
    from ....core.agent_origin import RefusedBeforeGate
    from ....core.errors import AppError

    body: ReproductionLinkIn = values["body"]

    def check(s: Any) -> None:
        version = set_service._version(s, body.version_id)  # noqa: SLF001 - the route's own check
        set_service._require_completed(version)  # noqa: SLF001
        set_service._split(version, body.split)  # noqa: SLF001

    try:
        await db.run_sync(check)
    except AppError as refused:
        raise RefusedBeforeGate(refused) from refused
    return True


@router.post(
    "/reproduction-links",
    status_code=201,
    response_model=None,
    responses={
        201: {"model": ReproductionLinkAnswer, "description": "The stored link"},
        202: {"description": "An agent's request waits for approval (gate_target_write)"},
    },
)
# ``_link_version_exists`` only refuses a bad version or split before the gate; the gate itself
# is always taken (022 FR-022.30: published ``always``).
@requires_approval_when_agent(
    "gate_target_write",
    summary=_link_summary,
    when=_link_version_exists,
    when_marker="always",
)
async def create_reproduction_link(
    body: ReproductionLinkIn, db: AsyncSession = Depends(get_db), actor: Actor = Depends(get_actor)
) -> dict[str, Any]:
    """Link a version split to an evaluation miWorkbench already recorded for a probe, so the
    reproduction gate can use it for an imported probe. The rows are checked now (count, class
    balance, and a content hash when miWorkbench serves them); rows that provably differ are refused
    and nothing is stored. An agent's link waits for the operator (``gate_target_write``): like a
    calibration gate target, it sets what a gate compares against."""
    import anyio

    from ....clients import miworkbench_client as mc
    from ....core.config import get_settings
    from ....services.detector_sets import reproduction_links
    from ....services.detector_sets.errors import DetectorSetError
    from ....services.sources.source_service import approval_ref

    who = await _who(actor, db)
    base_url = get_settings().mistudio_base_url
    if not base_url:
        raise DetectorSetError(
            "mistudio_not_configured",
            "A reproduction link reads the evaluation miWorkbench recorded, and miWorkbench is not "
            f"configured ({setting_name('mistudio_base_url')}). Set it in the deployment "
            "configuration; everything else in miDataworks works without it.",
            {"setting": setting_name("mistudio_base_url")},
        )
    approval = await approval_ref(db, actor.approval_id)

    def fetch() -> Any:
        with mc.MiWorkbenchClient(base_url) as client:
            return reproduction_links.read_mistudio(
                client, body.mistudio_probe_id, body.probe_dataset_id
            )

    try:
        side = await anyio.to_thread.run_sync(fetch)
    except mc.MiWorkbenchNotJson as exc:
        raise DetectorSetError("mistudio_not_json", exc.message) from exc
    except mc.MiWorkbenchError as exc:
        raise DetectorSetError(
            "mistudio_unreachable",
            f"{exc.message} Nothing was linked.",
            {"status": exc.status},
        ) from exc
    data = body.model_dump(mode="json")

    def run(s: Any) -> dict[str, Any]:
        row = reproduction_links.create(
            s,
            data,
            side,
            who,
            (approval.approval_id, approval.approved_by) if approval else None,
        )
        return reproduction_links.link_out(s, row)

    return await db.run_sync(run)


@router.get(
    "/reproduction-links",
    responses={200: {"model": ReproductionLinkList, "description": "Every link, newest first"}},
)
async def list_reproduction_links(
    mistudio_probe_id: str | None = Query(None, max_length=128),
    paging: OptionalPage = Depends(optional_paging),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Every reproduction link, newest first, optionally for one miWorkbench probe."""
    from ....services.detector_sets import reproduction_links

    def run(s: Any) -> dict[str, Any]:
        links, meta = paging.cut(list(reproduction_links.list_links(s, mistudio_probe_id)))
        return {"items": [reproduction_links.link_out(s, r) for r in links], **meta}

    return await db.run_sync(run)


@router.get(
    "/reproduction-links/{link_id}",
    responses={200: {"model": ReproductionLinkAnswer, "description": "The link"}},
)
async def get_reproduction_link(link_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    from ....services.detector_sets import reproduction_links

    return await db.run_sync(
        lambda s: reproduction_links.link_out(s, reproduction_links.get(s, link_id))
    )


@router.delete("/reproduction-links/{link_id}", status_code=204)
async def delete_reproduction_link(
    link_id: str,
    acknowledge_permanent: bool = Query(
        False,
        description="An agent must pass true: the delete cannot be undone (ENH-014 D14 class 3). "
        "The operator's own call does not need it.",
    ),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> None:
    """Delete a link no label run has used; a used link is immutable evidence (``link_in_use``).

    D14 class 3 (ENH-014 Q-PW2-7 (a)): an agent-origin delete without
    ``acknowledge_permanent=true`` is refused ``422 acknowledgement_required`` and nothing changes.
    """
    from ....services.detector_sets import reproduction_links

    if actor.origin == "agent" and not acknowledge_permanent:
        raise AppError(
            "Deleting a reproduction link cannot be undone. Call again with "
            "acknowledge_permanent=true to confirm.",
            code="acknowledgement_required",
            status_code=422,
            details={"parameter": "acknowledge_permanent", "link_id": link_id},
        )
    await _who(actor, db)
    await db.run_sync(lambda s: reproduction_links.delete(s, link_id))
