"""Agent origin, "who", and the approval gate (ADR-013, ADR-014; Foundation tasks 8.7, 9.2, 9.4).

**Origin.** A request carrying ``X-Dataworks-Agent: agent:<name>`` is agent-originated; anything
else is the operator's. A malformed header is refused (``400 INVALID_AGENT_IDENTITY``); an empty
header is malformed, not absent (010 FTDD section 5.1).

**Who** (C5; operator decision D8, 2026-10-16, closing PADR open question 2). Operator actions
record the ``operator_name`` app setting (Settings, "Your name"), else the deployment's
``OPERATOR_NAME`` (default ``operator``); only when both are empty is the action refused with
``422 NO_IDENTITY`` and a pointer to Settings. Agent actions record the agent identity from the
header (``agent:<client>``: ``agent:dataworks-mcp`` from this app's MCP server,
``agent:mistudio-mcp`` from miWorkbench's proxy, ``agent:miforge``). A ``who`` field in a request body
is never trusted.

**The gate** (C6). :func:`requires_approval_when_agent` wraps a route. Operator calls run
unchanged. Agent calls are stored as a pending approval and answered ``202`` unless the optional
``when`` predicate returns false; a predicate that raises fails CLOSED (gated), except that a
predicate may raise :class:`RefusedBeforeGate` to answer a request naming something that does not
exist with its refusal instead (ENH-006 G22). The gate lives in
the REST layer, so the MCP server, miWorkbench's proxy and any future caller all pass through it.
"""

from __future__ import annotations

import functools
import inspect
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, get_type_hints

from fastapi import Depends, Request
from fastapi.params import Depends as DependsParam
from fastapi.responses import JSONResponse
from pydantic import BaseModel, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from .database import get_db
from .errors import AppError

logger = logging.getLogger(__name__)

AGENT_HEADER = "X-Dataworks-Agent"
_AGENT_VALUE = re.compile(r"^agent:[a-z0-9][a-z0-9-]{0,47}$")

#: The approval action names (010 FTDD section 5.3; operator decisions D6b, P-11, S3-01, S3-08).
#: Features attach these to their routes; Foundation attaches `secret_write` to the settings
#: and endpoint-key writes.
APPROVAL_ACTIONS: dict[str, str] = {
    "hub_push": "Any push to the Hugging Face Hub, including a detector-set send",
    "agent_label_rows": "Agent label rows over 5,000 per version per 24 h (P-07)",
    "version_delete": "Deleting a version",
    "millm_model_load": "Anything that loads or swaps a model in miServer (no route in v1, T-37)",
    "secret_write": "Writing an API key or the Hugging Face token (P-11)",
    "source_annotate": "Annotating a source's licence or terms (S3-01)",
    "gate_target_write": (
        "Changing a gate target: a calibration gate target (S3-08) or a probe reproduction link "
        "(009 FR-009.77)"
    ),
    "config_write": (
        "Changing or resetting a runtime environment setting (feature 012), or an endpoint's "
        "configuration without a key (feature 014), on the Settings screen"
    ),
    "paid_classifier_run": (
        "Any agent label run, start or resume, on a paid classifier endpoint, whatever its size "
        "(017 FR-017.40): the rows' text is sent to that endpoint and it costs money"
    ),
    "code_rule_save": (
        "An agent's save of a code rule whose content hash is not approved (018 FR-018.28): the "
        "operator reads the source, its cases and their results before it can run anywhere"
    ),
    "warning_level_write": (
        "An agent's request to change or clear a shortcut-audit warning level, the global one or "
        "a dataset's (P-09 as amended 2026-11-07, ENH-006 G30): the change is the operator's, "
        "recorded with the agent's reason"
    ),
    "family_alias_write": (
        "An agent's request to set or clear a model-family alias (TD-027-1, operator decision "
        "2026-12-18): every judge-independence decision reads the table, so the change is the "
        "operator's, recorded with the agent's reason"
    ),
    "sensitivity_declare": (
        "An agent lowering a privacy declaration: a build that declares a version not sensitive "
        "over data not already declared so (021, suite P42: the operator decides what may reach "
        "an external model), or a recipe revision that removes its visibility floor (train D4)"
    ),
    "external_endpoint_override": (
        "An agent's request that ONE run send rows of a version marked private_only or sensitive "
        "to an external endpoint (ENH-011 Q2b): the operator decides, and it lets that run "
        "through once"
    ),
    "mcp_client_connect": (
        "An MCP client asking to connect to miDataworks's MCP server (ENH-015 FR-6): filed by the "
        "authorize page, never by an agent; the operator approves or denies it here, and it "
        "expires after 10 minutes"
    ),
}

#: Actions filed by the server itself, never by a gated route: no agent call can cause one, so
#: none is in what an agent's call may wait for (ENH-015: ``mcp_client_connect`` is filed by the
#: authorize page). A route gate naming one is refused at import.
SERVER_FILED_ACTIONS: frozenset[str] = frozenset({"mcp_client_connect"})

#: The actions an AGENT's call can wait for: the 202 pending answer's ``action`` set, the Agent
#: access card's list and the MCP howto's list (pinned to this).
AGENT_GATED_ACTIONS: dict[str, str] = {
    name: what for name, what in APPROVAL_ACTIONS.items() if name not in SERVER_FILED_ACTIONS
}


class RefusedBeforeGate(Exception):
    """Raised by a ``when=`` predicate when the request can never run: it names a revision,
    recipe, dataset or input that does not exist (ENH-006 G22). The gate answers the wrapped
    refusal (a ``404``) instead of queueing an approval, so an agent's typo is not an operator's
    click. Only this exception does so; anything else a predicate raises still fails CLOSED."""

    def __init__(self, error: AppError) -> None:
        super().__init__(error.message)
        self.error = error


@dataclass(frozen=True)
class Actor:
    """Who is calling, as far as the request says."""

    origin: Literal["operator", "agent"]
    agent: str | None = None
    #: Set while an approved action executes, so the action can record its approval.
    approval_id: str | None = None


def get_actor(request: Request) -> Actor:
    """FastAPI dependency: parse the agent header."""
    raw = request.headers.get(AGENT_HEADER)
    if raw is None:
        return Actor(origin="operator")
    if not _AGENT_VALUE.fullmatch(raw):
        raise AppError(
            f"{AGENT_HEADER} must look like agent:<name> (lower case, digits and hyphens).",
            code="INVALID_AGENT_IDENTITY",
            status_code=400,
        )
    return Actor(origin="agent", agent=raw)


@dataclass(frozen=True)
class Who:
    who: str
    origin: Literal["operator", "agent"]


async def resolve_who(actor: Actor, db: AsyncSession) -> Who:
    """The "who" to record for this action, or ``422 NO_IDENTITY``."""
    if actor.origin == "agent":
        assert actor.agent is not None
        return Who(actor.agent, "agent")
    from ..services.app_setting_service import AppSettingService
    from .config import get_settings

    name = (await AppSettingService.get_plain(db, "operator_name") or "").strip()
    if not name:
        name = get_settings().operator_name.strip()
    if not name:
        raise AppError(
            "Set your name in Settings before starting work; it is recorded as who did it "
            "(OPERATOR_NAME is empty in this deployment).",
            code="NO_IDENTITY",
            status_code=422,
            details={"setting": "operator_name"},
        )
    return Who(name, "operator")


# --------------------------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------------------------

WhenPredicate = Callable[[dict[str, Any], AsyncSession], "bool | Awaitable[bool]"]

#: What each gate waits on, published as ``x-approval-when`` beside ``x-approval-action`` on
#: EVERY gated route (022 FR-022.30; suite CHAIN_PLAN A19, A33). The one vocabulary: a consumer
#: (the suite's front door and its playbooks) reads a route's marker from the live OpenAPI, verbatim, and
#: never copies this list or names a Python predicate. ``field:<location>.<name>`` gates when a
#: request field is present; ``state:<name>`` on stored state the caller cannot see; ``always``
#: on every call (the default of a gate without ``when=``, and of a ``when=`` that only refuses
#: before an always-taken gate).
WHEN_MARKERS: dict[str, str] = {
    "always": "every agent call waits for the operator",
    "field:body.access_token": "waits when the request carries an access token",
    "state:agent_label_plan_or_sensitivity_lowering": "waits when the rows it labels exceed the "
    "agent label allowance, or the build declares data not sensitive over inputs not already so",
    "state:agent_label_plan_or_paid_endpoint": "waits when the rows exceed the agent label "
    "allowance, or the run is on a paid endpoint",
    "state:paid_endpoint": "waits when the run is on a paid endpoint",
    "state:code_hash_unapproved": "waits unless the operator has approved this code's hash",
}
#: Picks the approval action for one agent request (feature 012: one settings route carries
#: ``secret_write`` for a secret and ``config_write`` for a runtime setting). A function of TWO
#: parameters is given the stored payload too, after ``enrich`` (017: the label-run start reads
#: whether its plan is paid).
ActionFor = Callable[..., str]
#: Runs for an agent call BEFORE anything is stored; raises an AppError to refuse outright.
BeforeHook = Callable[[dict[str, Any], "Actor"], None]


@dataclass(frozen=True)
class Executor:
    """How to run a stored request once the operator approves it."""

    key: str
    action: str
    fn: Callable[..., Awaitable[Any]]
    db_param: str
    actor_param: str
    value_params: dict[str, Any]  # name -> resolved annotation
    secret_fields: tuple[str, ...]


#: Every gated route, keyed by ``module.qualname``. Read by the approval service on approve.
EXECUTORS: dict[str, Executor] = {}


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return TypeAdapter(type(value)).dump_python(value, mode="json")


def _split_path(path: str) -> list[str]:
    return [p for p in path.split(".") if p]


def pop_secret(payload: dict[str, Any], path: str) -> Any:
    """Remove the value at a dotted path, returning it (None when absent)."""
    *parents, leaf = _split_path(path)
    node: Any = payload
    for part in parents:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    if isinstance(node, dict) and node.get(leaf) is not None:
        return node.pop(leaf)
    return None


def put_value(payload: dict[str, Any], path: str, value: Any) -> None:
    *parents, leaf = _split_path(path)
    node = payload
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = value


def _find_dependency(sig: inspect.Signature, dependency: Callable[..., Any]) -> str | None:
    for name, param in sig.parameters.items():
        if isinstance(param.default, DependsParam) and param.default.dependency is dependency:
            return name
    return None


def requires_approval_when_agent(
    action: str,
    *,
    when: WhenPredicate | None = None,
    secret_fields: tuple[str, ...] = (),
    summary: Callable[[dict[str, Any]], str] | None = None,
    enrich: Callable[[dict[str, Any], AsyncSession], Awaitable[dict[str, Any]]] | None = None,
    action_for: ActionFor | None = None,
    actions: tuple[str, ...] = (),
    before: BeforeHook | None = None,
    pending_next: Callable[[dict[str, Any], str], dict[str, Any]] | None = None,
    when_marker: str | None = None,
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    """Gate a route for agent-originated calls (task 9.2).

    The route must declare ``db: AsyncSession = Depends(get_db)`` and
    ``actor: Actor = Depends(get_actor)``; every other parameter must be a plain value (path,
    query or body) so the stored request can be replayed exactly. Anything else is refused at
    import time, not discovered at approve time.

    ``secret_fields`` are dotted paths into the stored request (``"body.api_key"``). Their values
    are removed from the stored payload, replaced in it by an HMAC, and kept only encrypted.

    ``enrich(values, db)`` returns fields merged into the stored payload BEFORE it is digested —
    the facts an approval card shows, and state the approval binds to (feature 001's
    ``expected_current_id``, S3-01). A key that names a value parameter is replayed into it on
    approval; any other key is digested and displayed only.

    ``action_for(values)`` names the action of one request when a route carries more than one
    (it must return one of ``actions``, which are published with the route as
    ``x-approval-actions``; ``action`` is the route's default and stays ``x-approval-action``).
    ``before(values, actor)`` runs for every agent call ahead of the gate and refuses by raising,
    so a request that could never be executed is never queued for the operator (feature 012).
    ``pending_next(payload, approval_id)`` adds a ``next`` to the 202 answer (feature 018,
    FR-018.36: every code-rule result names the tool to call after it).

    ``when_marker`` (022 FR-022.30) is what the gate waits on, from ``WHEN_MARKERS``, published as
    ``x-approval-when``. A gate without ``when`` is ``always`` without being told; a gate WITH
    ``when`` must name its marker, so a predicate never ships without saying what it decides.
    Refused at import: a ``when`` without a marker, a conditional marker without a ``when``, and
    a marker outside the vocabulary.
    """
    if when is None:
        when_marker = when_marker or "always"
        if when_marker != "always":
            raise ValueError(f"when_marker {when_marker!r} needs its when= predicate")
    elif when_marker is None:
        raise ValueError("a when= predicate needs its when_marker= (022 FR-022.30)")
    if when_marker not in WHEN_MARKERS:
        raise ValueError(f"{when_marker!r} is not a registered approval predicate marker")
    if action not in AGENT_GATED_ACTIONS:
        raise ValueError(f"{action!r} is not a registered approval action a route may gate")
    possible = tuple(dict.fromkeys((action, *actions)))
    for name in possible:
        if name not in AGENT_GATED_ACTIONS:
            raise ValueError(f"{name!r} is not a registered approval action a route may gate")
    if action_for is not None and len(possible) < 2:
        raise ValueError("action_for needs the actions it may return")
    takes_payload = action_for is not None and len(inspect.signature(action_for).parameters) == 2

    def decorate(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        sig = inspect.signature(fn)
        db_param = _find_dependency(sig, get_db)
        actor_param = _find_dependency(sig, get_actor)
        if db_param is None or actor_param is None:
            raise TypeError(
                f"{fn.__qualname__}: a gated route must declare Depends(get_db) and "
                "Depends(get_actor)"
            )
        hints = get_type_hints(fn)
        value_params: dict[str, Any] = {}
        for name, param in sig.parameters.items():
            if name in (db_param, actor_param):
                continue
            if isinstance(param.default, DependsParam):
                raise TypeError(
                    f"{fn.__qualname__}: parameter {name!r} is a dependency the approval "
                    "executor cannot replay"
                )
            value_params[name] = hints.get(name, Any)
        key = f"{fn.__module__}.{fn.__qualname__}"
        EXECUTORS[key] = Executor(
            key, action, fn, db_param, actor_param, value_params, tuple(secret_fields)
        )

        @functools.wraps(fn)
        async def wrapper(**kwargs: Any) -> Any:
            actor: Actor = kwargs[actor_param]
            db: AsyncSession = kwargs[db_param]
            if actor.origin != "agent":
                return await fn(**kwargs)
            values = {name: kwargs[name] for name in value_params}
            if before is not None and actor.approval_id is None:
                before(values, actor)
            gated = True
            if when is not None:
                try:
                    outcome = when(values, db)
                    if inspect.isawaitable(outcome):
                        outcome = await outcome
                    gated = bool(outcome)
                except RefusedBeforeGate as refused:
                    raise refused.error from None
                except Exception:
                    # FAIL CLOSED: a predicate that cannot decide gates the call.
                    logger.exception("Approval predicate for %s raised; gating the call", key)
                    gated = True
            if not gated:
                return await fn(**kwargs)

            from ..rules.next_step import add_next_steps
            from ..services.approval_service import ApprovalService
            from ..services.result_language import approval_view
            from .clock import utc_now

            payload = {name: _to_jsonable(value) for name, value in values.items()}
            if enrich is not None:
                payload.update(await enrich(values, db))
            if action_for is None:
                chosen = action
            elif takes_payload:
                chosen = action_for(values, payload)
            else:
                chosen = action_for(values)
            if chosen not in possible:
                raise ValueError(f"{chosen!r} is not one of this route's approval actions")
            approval = await ApprovalService.create_pending(
                db,
                action=chosen,
                executor_key=key,
                payload=payload,
                secret_fields=secret_fields,
                requested_by=actor.agent or "agent:unknown",
                summary=summary(payload) if summary else chosen,
            )
            content: dict[str, Any] = {
                "approval_id": approval.id,
                "status": approval.status,
                "action": approval.action,
                "request_digest": "sha256:" + approval.request_digest,
                "expires_at": approval.expires_at.isoformat(),
                "hint": "Waiting for the operator to approve this in miDataworks.",
            }
            # 022 FR-022.3: the suite's shared approval object beside the legacy keys.
            content["approval"] = approval_view(approval, utc_now())
            if pending_next is not None:
                content["next"] = pending_next(payload, approval.id)
                add_next_steps(content)  # 022 FR-022.8: the contract's list beside it
            return JSONResponse(status_code=202, content=content)

        # Resolved annotations: FastAPI would otherwise evaluate string annotations against THIS
        # module's globals (the wrapper's), where the route's own types do not exist.
        wrapper.__signature__ = sig.replace(  # type: ignore[attr-defined]
            parameters=[
                p.replace(annotation=hints.get(name, p.annotation))
                for name, p in sig.parameters.items()
            ],
            return_annotation=inspect.Signature.empty,
        )
        wrapper.__dw_approval_action__ = action  # type: ignore[attr-defined]
        wrapper.__dw_approval_actions__ = possible  # type: ignore[attr-defined]
        wrapper.__dw_approval_when__ = when_marker  # type: ignore[attr-defined]
        wrapper.__dw_executor_key__ = key  # type: ignore[attr-defined]
        return wrapper

    return decorate


def mark_gated_routes(router: Any) -> int:
    """Publish each gated route's action as ``x-approval-action`` in the OpenAPI document, and
    what it waits on as ``x-approval-when`` (022 FR-022.30: on EVERY gated route, ``always``
    included, so a marked route without it never comes from this app).

    Called on every router BEFORE ``include_router`` copies its routes (``main.create_app``). The
    MCP server (010) reads this extension to know which tools wait for the operator, so a gated
    route without it would be presented to an agent as one that runs at once. Returns the count.
    """
    from fastapi.routing import APIRoute

    marked = 0
    for route in router.routes:
        endpoint = getattr(route, "endpoint", None)
        action = getattr(endpoint, "__dw_approval_action__", None)
        if isinstance(route, APIRoute) and action:
            extra = {**(route.openapi_extra or {}), "x-approval-action": action}
            extra["x-approval-when"] = getattr(endpoint, "__dw_approval_when__")  # noqa: B009
            possible = getattr(endpoint, "__dw_approval_actions__", (action,))
            if len(possible) > 1:
                extra["x-approval-actions"] = list(possible)
            route.openapi_extra = extra
            route.responses = _with_pending(route)
            marked += 1
    return marked


def _with_pending(route: Any) -> dict[int | str, Any]:
    """023 FR-023.8 (FTID §3.6): the route's ``responses`` with the gate's pending ``202`` declared.

    A route whose own ``202`` has a model (a send, an import's acceptance) gets ``oneOf`` [the
    pending answer, its own], told apart by ``approval_id``; any other gated route gets the pending
    answer as its ``202``, keeping a description it already gave."""
    from ..schemas.answers_common import ApprovalPending, pending_or

    responses: dict[int | str, Any] = dict(route.responses or {})
    current = dict(responses.get(202) or responses.get("202") or {})
    responses.pop("202", None)
    own = current.get("model")
    if own is ApprovalPending or getattr(own, "__pending_or__", False):
        return responses | {202: current}  # marked already: create_app() runs once per app
    if own is None and route.status_code == 202 and isinstance(route.response_model, type):
        own = route.response_model
    if own is not None:
        current["model"] = pending_or(own)
        current.setdefault("description", "The route's answer, or the pending approval")
    else:
        current["model"] = ApprovalPending
        current.setdefault("description", "An agent's call waits for the operator (approval)")
    responses[202] = current
    return responses


ActorDep = Depends(get_actor)


class AgentOriginMiddleware:
    """Validate the agent header on EVERY request and record agent activity (010 FTID 5.1).

    ``get_actor`` validates the header only on routes that declare it; this refuses a malformed
    header everywhere with ``400 INVALID_AGENT_IDENTITY`` (an empty header is malformed, not
    absent). After an agent request's response has been sent, one ``dw_agent_requests`` row is
    written with the route TEMPLATE; a write failure is logged and never fails the request.

    Pure ASGI, not ``BaseHTTPMiddleware``, so streamed responses (exports, row pages) are passed
    through untouched.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        raw: str | None = None
        for name, value in scope.get("headers", []):
            if name.decode("latin-1").lower() == AGENT_HEADER.lower():
                raw = value.decode("latin-1")
                break
        if raw is not None and not _AGENT_VALUE.fullmatch(raw):
            from .errors import envelope

            response = JSONResponse(
                status_code=400,
                content=envelope(
                    "INVALID_AGENT_IDENTITY",
                    f"{AGENT_HEADER} must look like agent:<name> (lower case, digits and hyphens).",
                ),
            )
            await response(scope, receive, send)
            return
        if raw is None:
            await self.app(scope, receive, send)
            return

        status = {"code": 500}

        async def capture(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                status["code"] = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            template = route_template(scope)
            from ..services.agent_activity_service import record_agent_request

            await record_agent_request(raw, scope.get("method", "?"), template, status["code"])


def route_template(scope: dict[str, Any]) -> str:
    """The matched route's template, or ``<unmatched>``."""
    return getattr(scope.get("route"), "path", None) or "<unmatched>"


def refusing_agents(message: str) -> Callable[[Request], Actor]:
    """A dependency that refuses agent-originated requests with ``403 agent_forbidden``.

    For routes agents may READ but never change (P-09): the operator allowlist (feature 003
    FR-003.11) and the shortcut warning levels (feature 004 FR-004.33). It runs before any body is
    turned into a write, and lives in the REST layer, so the MCP server and miWorkbench's proxy cannot
    bypass it (C6). ``message`` says where the operator makes the change.
    """

    def refuse(request: Request) -> Actor:
        actor = get_actor(request)
        if actor.origin == "agent":
            raise AppError(
                message, code="agent_forbidden", status_code=403, details={"agent": actor.agent}
            )
        return actor

    return refuse


#: The operator allowlist's refusal (feature 003); feature 010's approve/reject can reuse it.
refuse_agent_origin = refusing_agents(
    "Agents can read the operator allowlist but not change it; ask the operator to make "
    "this change on the Operators screen (P-09)."
)
