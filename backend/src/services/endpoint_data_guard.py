"""No marked rows to an external endpoint, and the operator's one-run override (ENH-011 DW-2, #4).

**The rule** (Q2a, locked 2026-11-15; planner default E11-11): a call that sends rows of a version
to a model endpoint is REFUSED when the endpoint is external (``core/endpoint_locality``) and any
version it reads is *marked*: ``visibility_floor == "private_only"``, or an effective sensitivity
of ``sensitive`` (021's one reader, ``sensitivity.effective``, as ``version_read_service.
sensitivity_of`` reads it). A source flagged as session data, and a recipe that declares its build
``private_only`` or ``sensitive``, are marked the same way. A version whose sensitivity is not
declared is NOT refused; the call is warned (``data_warnings``, and the label-run plan's
``endpoint_locality`` line).

**Callers cannot forget.** ``endpoint_resolver.resolve``, ``resolve_async`` and the operator port's
``resolve`` take ``data=`` as a required keyword: a :class:`RowsOf` naming what the call reads,
or :class:`NoRowData` (``NO_ROW_DATA``) with the reason it sends none. An AST test walks
``backend/src`` and requires it on every call.

**The refusal** is ``409 SENSITIVE_DATA_EXTERNAL_ENDPOINT`` (ADR-013 envelope). ``details`` carries
``role, host, locality, locality_basis, version_id, marking, marking_basis`` (the first marked
input), every marked input, the entry point, the request digest and ``next``: the override to file.
No row text is in the message, the details or a log line.

**The override** (Q2b, locked): ``POST /api/v1/endpoint-overrides`` (approval action
``external_endpoint_override``; an agent files it and waits, only the operator decides) writes one
``dw_endpoint_overrides`` row naming the run by its request digest. The run that matches it uses it
once (a conditional UPDATE to ``used`` with the run's reference), and its reason is recorded on
the run; a second identical run finds nothing granted and is refused again. A run's own later
checks (execution, resume, a second resolve in one call) pass by the reference that used it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core.canonical_json import canonical_sha256
from ..core.clock import utc_now
from ..core.endpoint_locality import host_of, locality_of
from ..core.errors import ConflictError

if TYPE_CHECKING:
    from .endpoint_resolver import ResolvedRoleEndpoint

logger = logging.getLogger(__name__)

#: The entry points that send rows to a model endpoint, by the word a refusal and an override use.
ENTRIES: dict[str, str] = {
    "label_run": "a label run (classifier, judge, probe verdicts or feature tags)",
    "label_sample": '"Try it on a sample"',
    "keep_share": "a keep-share estimate",
    "generation_run": "a generation run",
    "profile": "a profile's embedding near duplicates",
    "diversity": "a diversity report's embeddings",
    "build_step": "a build step that calls a model (Data Designer, or a model-calling operator)",
    "operator_preview": "an operator preview that calls a model (the Data Designer preview)",
    "generation_preview": "a generation preview from a version's seed rows",
}

REFUSAL_CODE = "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
WARNING_CODE = "UNDECLARED_DATA_EXTERNAL_ENDPOINT"
OVERRIDE_TOOL = "dataworks_request_endpoint_override"
OVERRIDE_ACTION = "external_endpoint_override"
MARKINGS = ("private_only", "sensitive")


@dataclass(frozen=True)
class NoRowData:
    """The call sends no row of any version (an identity probe, an endpoint test). ``reason`` says
    why, so a reader of the call site can check it."""

    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("NO_ROW_DATA needs the reason the call sends no rows")


#: The name the call sites use: ``data=NO_ROW_DATA("an identity probe: GET /v1/models only")``.
NO_ROW_DATA = NoRowData


@dataclass(frozen=True)
class RowsOf:
    """What a call reads and sends.

    ``request`` is the call's request as a JSON object with no row text (the start body, the
    preview request): with the entry, role, host and inputs it is digested, and an override names
    the run by that digest. ``run_ref`` names a run that has started (``label_run:<id>``): its
    checks at execution pass by the override it used. ``defer_spend``: a plan or a predicate that
    precedes the run's creation; an unused override passes unspent and the run's start spends it
    (:func:`spend`)."""

    entry: str
    version_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    #: Recipe-level declarations of a build: ``(("visibility_floor", "private_only"), ...)``.
    declared: tuple[tuple[str, str], ...] = ()
    request: Mapping[str, Any] | None = None
    run_ref: str | None = None
    defer_spend: bool = False
    #: Read LAZILY, only when the endpoint is external: the build whose inputs a step reads, or
    #: the step execution whose build an operator preview reads (``data_for_build``,
    #: ``data_for_preview``). No database read happens for a local endpoint.
    build_job_id: str | None = None
    step_execution_id: str | None = None

    def __post_init__(self) -> None:
        if self.entry not in ENTRIES:
            raise ValueError(f"{self.entry!r} is not a row-sending entry point: {sorted(ENTRIES)}")
        object.__setattr__(self, "version_ids", tuple(str(v) for v in self.version_ids if v))
        object.__setattr__(self, "source_ids", tuple(str(s) for s in self.source_ids if s))


RowData = RowsOf | NoRowData


class SensitiveDataExternalEndpoint(ConflictError):
    """``409 SENSITIVE_DATA_EXTERNAL_ENDPOINT``: marked rows would go to an external endpoint."""

    code = REFUSAL_CODE


@dataclass(frozen=True)
class Guarded:
    """What the guard let through: the override used (None when none was needed) and warnings."""

    override: dict[str, Any] | None = None
    warnings: tuple[dict[str, Any], ...] = field(default_factory=tuple)


# --------------------------------------------------------------------------------------------
# Markings
# --------------------------------------------------------------------------------------------


def _version_marking(session: Session, version_id: str) -> tuple[str | None, dict[str, Any]]:
    """``(marking | None | "undeclared", basis)`` of one version, through 021's one reader."""
    from ..models.version import Version
    from . import sensitivity

    row = session.get(Version, version_id)
    if row is None:
        return "absent", {}
    value, basis = sensitivity.effective(session, row)
    if row.visibility_floor == "private_only":
        return "private_only", {"visibility_floor": "private_only", "sensitivity": value}
    if value == "sensitive":
        return "sensitive", {
            "sensitivity": "sensitive",
            "floor": basis.get("floor"),
            "declared": basis.get("declared"),
            "raised_by": list(basis.get("raised_by") or []),
        }
    if value is None:
        return "undeclared", {"sensitivity": None}
    return None, {"sensitivity": value}


def markings(session: Session, data: RowsOf) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(marked, undeclared)``: every input the call reads that is marked, and every one whose
    sensitivity is not declared. Each item names its input (``version_id``, ``source_id`` or
    ``declared``), its ``marking`` and the ``marking_basis``."""
    from ..models.source import Source

    marked: list[dict[str, Any]] = []
    undeclared: list[dict[str, Any]] = []
    for version_id in dict.fromkeys(data.version_ids):
        marking, basis = _version_marking(session, version_id)
        item = {"version_id": version_id, "marking": marking, "marking_basis": basis}
        if marking in MARKINGS:
            marked.append(item)
        elif marking == "undeclared":
            undeclared.append({**item, "marking": None})
    for source_id in dict.fromkeys(data.source_ids):
        source = session.get(Source, source_id)
        if source is not None and source.session_data:
            marked.append(
                {
                    "source_id": source_id,
                    "marking": "sensitive",
                    "marking_basis": {"session_data_source": True},
                }
            )
        elif source is not None:
            undeclared.append({"source_id": source_id, "marking": None, "marking_basis": {}})
    for key, value in data.declared:
        if (key, value) in (("visibility_floor", "private_only"), ("sensitivity", "sensitive")):
            marked.append(
                {
                    "declared": "recipe",
                    "marking": value,
                    "marking_basis": {f"recipe_{key}": value},
                }
            )
    return marked, undeclared


# --------------------------------------------------------------------------------------------
# The request digest and the override rows
# --------------------------------------------------------------------------------------------


def request_digest(
    entry: str,
    role: str,
    host: str,
    version_ids: tuple[str, ...] | list[str],
    source_ids: tuple[str, ...] | list[str],
    declared: tuple[tuple[str, str], ...] | list[list[str]] | list[tuple[str, str]],
    request: Mapping[str, Any],
) -> str:
    """``sha256:<hex>`` naming one run: the entry point, the role, the endpoint's host, the inputs
    and the request. The refusal states it and the override route computes it again from the same
    fields, so a filed override names exactly the run that was refused."""
    return "sha256:" + canonical_sha256(
        {
            "entry": entry,
            "role": role,
            "host": host,
            "version_ids": sorted({str(v) for v in version_ids}),
            "source_ids": sorted({str(s) for s in source_ids}),
            "declared": sorted([str(k), str(v)] for k, v in declared),
            "request": dict(request),
        }
    )


def _view(row: Any) -> dict[str, Any]:
    """What a run records about the override it used (never row text)."""
    return {
        "id": row.id,
        "reason": row.reason,
        "approved_by": row.approved_by,
        "approval_id": row.approval_id,
        "request_digest": row.request_digest,
    }


@contextmanager
def _own_session() -> Iterator[Session]:
    """The guard's own session: an override is spent and committed on its own, whatever the
    caller's transaction does after, so a rolled-back caller can never leave it reusable."""
    from ..core.database import sync_session_factory

    session = sync_session_factory()()
    try:
        yield session
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def spend(override_id: str, run_ref: str) -> bool:
    """Use a granted override for ``run_ref``, once. False when it is not granted any more (used
    by another run)."""
    from ..models.endpoint_override import EndpointOverride

    with _own_session() as session:
        result = session.execute(
            update(EndpointOverride)
            .where(EndpointOverride.id == override_id, EndpointOverride.status == "granted")
            .values(status="used", used_ref=run_ref, used_at=utc_now())
        )
        session.commit()
        return bool(getattr(result, "rowcount", 0) == 1)


def spend_for_run(resolved: ResolvedRoleEndpoint, run_ref: str) -> None:
    """A run's start spends the override its plan matched (``defer_spend``); refused when another
    run used it in between. A start whose plan needed none does nothing."""
    override = resolved.override
    if override is None:
        return
    if not spend(str(override["id"]), run_ref):
        raise SensitiveDataExternalEndpoint(
            f"The override {override['id']} for this run was already used by another run; one "
            "override lets exactly one run through. Ask the operator for a new one.",
            details={"override_id": override["id"], "role": resolved.role, "run": run_ref},
        )


# --------------------------------------------------------------------------------------------
# The guard
# --------------------------------------------------------------------------------------------


def _warning(item: Mapping[str, Any], role: str, host: str) -> dict[str, Any]:
    subject = (
        f"version {item['version_id']}" if "version_id" in item else f"source {item['source_id']}"
    )
    return {
        "code": WARNING_CODE,
        **{k: item[k] for k in ("version_id", "source_id") if k in item},
        "role": role,
        "host": host,
        "message": (
            f"The sensitivity of {subject} is not declared, and the {role} endpoint at {host} is "
            "external: its rows are sent there. Declare the data sensitive to keep it on local "
            "endpoints."
        ),
    }


def require_local_for(data: RowData, resolved: ResolvedRoleEndpoint) -> Guarded:
    """Let the call through, or raise :class:`SensitiveDataExternalEndpoint` (see the module)."""
    if isinstance(data, NoRowData):
        return Guarded()
    if not isinstance(data, RowsOf):
        raise TypeError(f"data= must be RowsOf or NO_ROW_DATA, not {type(data).__name__}")
    answer = locality_of(resolved.base_url, resolved.protocol)
    if answer.locality == "local":
        return Guarded()
    host = host_of(resolved.base_url) or ""
    from ..models.endpoint_override import EndpointOverride

    with _own_session() as session:
        data = expand(session, data)
        marked, undeclared = markings(session, data)
        if not marked:
            warnings = tuple(_warning(item, resolved.role, host) for item in undeclared)
            if warnings:
                logger.info(
                    "Undeclared data sent to an external endpoint",
                    extra={
                        "code": WARNING_CODE,
                        "entry": data.entry,
                        "role": resolved.role,
                        "host": host,
                        "inputs": len(warnings),
                    },
                )
            return Guarded(None, warnings)
        if data.run_ref is not None:
            used = session.execute(
                select(EndpointOverride)
                .where(
                    EndpointOverride.status == "used",
                    EndpointOverride.used_ref == data.run_ref,
                    EndpointOverride.role == resolved.role,
                    EndpointOverride.host == host,
                )
                .order_by(EndpointOverride.used_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if used is not None:
                return Guarded(_view(used))
        digest: str | None = None
        if data.request is not None:
            digest = request_digest(
                data.entry,
                resolved.role,
                host,
                data.version_ids,
                data.source_ids,
                data.declared,
                data.request,
            )
            granted = list(
                session.execute(
                    select(EndpointOverride)
                    .where(
                        EndpointOverride.request_digest == digest,
                        EndpointOverride.status == "granted",
                    )
                    .order_by(EndpointOverride.created_at, EndpointOverride.id)
                ).scalars()
            )
            for row in granted:
                if data.defer_spend:
                    return Guarded(_view(row))
                if spend(row.id, data.run_ref or f"{data.entry}:{row.id}"):
                    return Guarded(_view(row))
    raise _refusal(data, resolved, answer.basis, host, marked, digest)


def _refusal(
    data: RowsOf,
    resolved: ResolvedRoleEndpoint,
    basis: str,
    host: str,
    marked: list[dict[str, Any]],
    digest: str | None,
) -> SensitiveDataExternalEndpoint:
    from ..rules.next_step import next_for

    first = marked[0]
    subject = (
        f"Version {first['version_id']}"
        if "version_id" in first
        else f"Source {first['source_id']}" if "source_id" in first else "The recipe"
    )
    details: dict[str, Any] = {
        "role": resolved.role,
        "host": host,
        "locality": "external",
        "locality_basis": basis,
        "version_id": first.get("version_id"),
        "marking": first["marking"],
        "marking_basis": first["marking_basis"],
        "marked": marked,
        "entry": data.entry,
        "request_digest": digest,
    }
    if data.request is not None:
        details["next"] = next_for(
            OVERRIDE_TOOL,
            {
                "entry": data.entry,
                "role": resolved.role,
                "version_ids": list(data.version_ids),
                "source_ids": list(data.source_ids),
                "declared": [list(pair) for pair in data.declared],
                "request": dict(data.request),
            },
            "ask the operator for a one-run override with your reason; only the operator "
            "decides it, and it lets exactly this run through once",
        )
    else:
        details["run"] = data.run_ref
    message = (
        f"{subject} is marked {first['marking']}, and the {resolved.role} endpoint at {host} is "
        f"external ({basis}): its rows are not sent there. Point the {resolved.role} role at a "
        "local endpoint, or ask the operator for a one-run override."
    )
    if data.request is None:
        message += (
            " This run started without one; start it again to be refused with the override to file."
        )
    logger.warning(
        "Refused marked data to an external endpoint",
        extra={
            "code": REFUSAL_CODE,
            "entry": data.entry,
            "role": resolved.role,
            "host": host,
            "marked": len(marked),
        },
    )
    return SensitiveDataExternalEndpoint(message, details=details)


# --------------------------------------------------------------------------------------------
# What a build step and an operator preview read
# --------------------------------------------------------------------------------------------


def _build_inputs(
    session: Session, job_id: str
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[tuple[str, str], ...], str]:
    """``(version_ids, source_ids, declared, request_digest)`` of a build: its version and source
    inputs, the versions its bound runs read, and its recipe's own declarations. A rule-source
    ancestor is not read for rows (016 FTID I6), so it is not listed."""
    from ..core.errors import NotFoundError
    from ..models.enums import InputKind
    from ..models.generation import GenerationRun
    from ..models.label_run import LabelRun
    from ..models.recipe import RecipeBody
    from ..models.version import VersionBuild
    from .sensitivity import BINDING_VERSION_COLUMNS

    build = session.get(VersionBuild, job_id)
    if build is None:
        # Fail closed: a step whose build record is gone cannot say what it reads.
        raise NotFoundError(
            f"The build record of job {job_id} is gone, so what its step reads is unknown.",
            code="BUILD_NOT_FOUND",
        )
    request = dict(build.request or {})
    versions: list[str] = []
    sources: list[str] = []
    for item in request.get("inputs") or []:
        if item.get("kind") == InputKind.VERSION and item.get("version_id"):
            versions.append(str(item["version_id"]))
        elif item.get("kind") == InputKind.SOURCE and item.get("source_id"):
            sources.append(str(item["source_id"]))
    models = {"label_run": LabelRun, "generation_run": GenerationRun}
    for binding in request.get("bindings") or []:
        kind = str(binding.get("kind"))
        run = session.get(models[kind], binding.get("id")) if kind in models else None
        if run is None:
            continue
        for column in BINDING_VERSION_COLUMNS[kind]:
            if getattr(run, column, None):
                versions.append(str(getattr(run, column)))
    declared: list[tuple[str, str]] = []
    body = (
        session.get(RecipeBody, request.get("recipe_hash")) if request.get("recipe_hash") else None
    )
    for key in ("visibility_floor", "sensitivity"):
        value = (body.body or {}).get(key) if body is not None else None
        if isinstance(value, str):
            declared.append((key, value))
    return tuple(versions), tuple(sources), tuple(declared), str(build.request_digest)


def data_for_build(job_id: str) -> RowsOf:
    """What a build's model-calling step reads (``build_step``): its run is the build job. The
    build's inputs are read only when the endpoint is external (:func:`expand`)."""
    return RowsOf("build_step", build_job_id=str(job_id), run_ref=f"build:{job_id}")


def data_for_preview(preview_input: Mapping[str, Any], request: Mapping[str, Any]) -> RowsOf:
    """What an operator preview reads (``operator_preview``): its version, its source, or the
    inputs of the build whose step it previews. ``request`` names the preview (the operator, its
    version and the preview id, which hashes the rest of the request)."""
    named = {k: request.get(k) for k in ("operator", "version", "preview_id")}
    if preview_input.get("version_id"):
        return RowsOf("operator_preview", (str(preview_input["version_id"]),), request=named)
    if preview_input.get("source_id"):
        return RowsOf(
            "operator_preview", source_ids=(str(preview_input["source_id"]),), request=named
        )
    return RowsOf(
        "operator_preview",
        request=named,
        step_execution_id=str(preview_input.get("step_execution_id") or ""),
    )


def expand(session: Session, data: RowsOf) -> RowsOf:
    """``data`` with a build's inputs read in (a build step's, or a previewed step's build), and a
    build step's request named by the build's request digest. Fails closed: a step or build that
    is gone raises (what it reads is unknown)."""
    from dataclasses import replace

    from ..core.errors import NotFoundError
    from ..models.step_execution import StepExecution

    job_id = data.build_job_id
    if data.step_execution_id is not None:
        step = (
            session.get(StepExecution, data.step_execution_id) if data.step_execution_id else None
        )
        if step is None:
            raise NotFoundError("No step execution with that id.", code="input_not_found")
        job_id = str(step.job_id)
    if job_id is None:
        return data
    versions, sources, declared, digest = _build_inputs(session, job_id)
    return replace(
        data,
        version_ids=(*data.version_ids, *versions),
        source_ids=(*data.source_ids, *sources),
        declared=(*data.declared, *declared),
        request=data.request if data.request is not None else {"build_request_digest": digest},
        build_job_id=None,
        step_execution_id=None,
    )


def attach_granted(data: RowsOf, resolved: ResolvedRoleEndpoint) -> ResolvedRoleEndpoint:
    """``resolved`` with the unspent override and the warnings a deferred check finds, and NEVER a
    refusal: for a plan whose refusal is another layer's (the probe-verdict and feature-tag plans,
    refused by the label-run preflight this module registers). The start spends what it attaches."""
    from dataclasses import replace

    try:
        guarded = require_local_for(replace(data, defer_spend=True), resolved)
    except SensitiveDataExternalEndpoint:
        return resolved
    return replace(resolved, override=guarded.override, data_warnings=guarded.warnings)


def apply(data: RowData, resolved: ResolvedRoleEndpoint) -> ResolvedRoleEndpoint:
    """The resolver's step: ``resolved`` with the override it used and the warnings, or the
    refusal."""
    from dataclasses import replace

    guarded = require_local_for(data, resolved)
    if guarded.override is None and not guarded.warnings:
        return resolved
    return replace(resolved, override=guarded.override, data_warnings=guarded.warnings)
