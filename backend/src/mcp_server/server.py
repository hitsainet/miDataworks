# Origin: miWorkbench (Onegaishimas/miWorkbench) backend/src/mcp_server/server.py @ c829a2cc
# Mode: adapt (docs/REUSE.md). Kept: BearerAuthMiddleware (UTF-8 constant-time compare, /health
# exempt), both startup refusals, the stateless JSON server, the non-blocking /health, the audit
# wrapper, registry-derived instruction counts. Changed: the audit line carries the agent identity
# and secret arguments are redacted before the digest; one registry and one register signature;
# /health reports per-dependency state (010 FTID section 3.5); MCP SDK 2.x (``MCPServer``, the
# transport settings on the app factory, see ``build_http_app``).
"""miDataworks MCP server assembly: MCPServer (mcp SDK 2.x), bearer auth, category gating, audit (FR-010.1-.14).

Auth (FR-010.3): the streamable-HTTP transport requires ``Authorization: Bearer
<MCP_AUTH_TOKEN>``. Start is refused without a token, and ``MCP_ALLOW_ANONYMOUS`` is honoured on
stdio only: miWorkbench once let the flag alone satisfy the guard on HTTP, which served destructive
tools unauthenticated on the LAN.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import pydantic_core
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase, _convert_to_content
from mcp_types import CallToolResult
from pydantic import ConfigDict, model_validator
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import origins
from .annotations import apply_annotations
from .auth import BackendAuth, McpAuthMiddleware
from .client import DataworksClient
from .config import MCPSettings
from .context import ALWAYS_REDACTED, SECRET_PARAMS, ToolContext
from .health_gate import DEPENDENCIES, HealthGate
from .teaching import DataworksMCPServer
from .tools import CATEGORY_MODULES
from .tools.datasets import TRANSPORT_MAX_BYTES

logger = logging.getLogger(__name__)

SERVER_INSTRUCTIONS = """\
miDataworks MCP server: import, curate, label, check and publish datasets.

**Call `dataworks_howto` first.** {tool_count} tools across {category_count} categories; that tool
holds the workflows and the three result shapes.

Every tool returns one of three things:
1. the backend's resource;
2. a pending approval, {"approval_id": ..., "status": "pending", ...}: the action waits for the
   operator in miDataworks. Poll `dataworks_get_approval_status`. You cannot approve it yourself.
   It also carries `approval` {id, status, decide_in, then, summary}, the suite's shared shape
   (mistudio.result-language/v1); `then: server_runs` means miDataworks runs it once approved.
   A hint to call next is in `next_steps`;
3. {"unavailable": "<dependency>", "reason": ...}: the backend or one of its dependencies is down.
   Report the reason; do not retry in a loop.

Long work runs as a job: poll `dataworks_job_status`. A tool refuses an argument name it does not
declare and lists the names it accepts; nothing runs.
"""

REDACTED = "<redacted>"

#: The largest MCP request body the HTTP app accepts. mcp 2.x refuses a body over 4 MiB with a 413
#: by default, which is below the 10 MiB file ``dataworks_upload_file`` carries once base64 makes
#: it 4/3 larger (about 13.3 MiB). Derived from the transport ceiling, plus 1 MiB for the JSON-RPC
#: envelope and the other arguments, so the two cannot drift apart. mcp 1.x had no limit at all.
MAX_REQUEST_BODY_BYTES = (TRANSPORT_MAX_BYTES * 4) // 3 + 1024 * 1024


class BearerAuthMiddleware(McpAuthMiddleware):
    """Feature 010's static-token check, now ``auth.McpAuthMiddleware`` with no backend: the old
    token alone (kept for the tests and callers that build their own app)."""

    def __init__(self, app: Any, token: str) -> None:
        super().__init__(app, token, None)


def redact(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """The arguments with every ``SECRET_PARAMS`` value, and every ``ALWAYS_REDACTED`` name on any
    tool (ENH-014 D1b: a token sent to a tool that no longer takes one), replaced by
    ``"<redacted>"``."""
    secret = SECRET_PARAMS.get(tool, frozenset()) | ALWAYS_REDACTED
    return {k: (REDACTED if k in secret and v is not None else v) for k, v in args.items()}


class AuditToolLogger:
    """One structured line per tool call, carrying the caller identity (FR-010.5)."""

    @staticmethod
    def digest(tool: str, args: dict[str, Any]) -> str:
        canonical = json.dumps(redact(tool, args), sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()[:12]

    @staticmethod
    def log(
        tool: str, identity: str, args: dict[str, Any], status: str, duration_ms: float
    ) -> None:
        logger.info(
            "mcp_tool_call tool=%s identity=%s args_digest=%s status=%s duration_ms=%.0f",
            tool,
            identity,
            AuditToolLogger.digest(tool, args),
            status,
            duration_ms,
        )


def tool_names_declared(module: Any) -> list[str]:
    """Tool names a module declares, read from its AST (``@mcp.tool()`` decorators).

    Not obtained by registering the module, which would ask the registration path to vouch for
    itself; the reachability test compares this with the live registry.
    """
    tree = ast.parse(inspect.getsource(module))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                if isinstance(target, ast.Attribute) and target.attr == "tool":
                    names.append(node.name)
                    break
    return names


def _server_instructions() -> str:
    """The instructions with counts DERIVED from the tool modules (FR-010.21).

    miWorkbench's hand-written counts drifted three ways at once. Counted by AST because building a
    server here would recurse (``build_server`` calls this).
    """
    tool_count = sum(
        len(tool_names_declared(module))
        for modules in CATEGORY_MODULES.values()
        for module in modules
    )
    # `.replace`, not `.format`: the text carries literal braces.
    return SERVER_INSTRUCTIONS.replace("{tool_count}", str(tool_count)).replace(
        "{category_count}", str(len(CATEGORY_MODULES))
    )


def build_server(settings: MCPSettings, stdio: bool = False) -> tuple[MCPServer, DataworksClient]:
    """Create the MCPServer with only the enabled categories registered (FR-010.2, .9)."""
    if not settings.auth_token and not stdio:
        raise SystemExit(
            "MCP_AUTH_TOKEN is required: the MCP port is reachable on the LAN. Set a token, or use "
            "the stdio transport with MCP_ALLOW_ANONYMOUS=true for local development only."
        )
    if settings.allow_anonymous and not stdio:
        raise SystemExit(
            "MCP_ALLOW_ANONYMOUS is honoured on the stdio transport only. Over HTTP the port is "
            "reachable on the LAN and exposes publishing and deletion, so anonymous access is "
            "refused. Set MCP_AUTH_TOKEN instead."
        )
    if stdio and not settings.auth_token and not settings.allow_anonymous:
        raise SystemExit(
            "Set MCP_ALLOW_ANONYMOUS=true to run the stdio transport without MCP_AUTH_TOKEN."
        )
    try:
        table = origins.load()
    except origins.OriginConfigError as exc:
        raise SystemExit(str(exc)) from exc
    if table and not settings.internal_token and not stdio:
        raise SystemExit(
            "MCP_OAUTH_ORIGINS is set but INTERNAL_API_SECRET is not: the MCP pod checks each "
            "client token with the backend (ENH-015), and cannot without it."
        )

    categories = settings.enabled_categories()
    # mcp 2.x: name positional, everything else by keyword (its second positional slot is now
    # `title`, which would silently swallow the instructions). The transport settings live on
    # `build_http_app`, not here.
    # 022 FR-022.11: the subclass returns every tool error code-first (``teaching.py``).
    mcp = DataworksMCPServer("midataworks", instructions=_server_instructions())
    client = DataworksClient(settings.api_url, settings.agent_identity)
    gate = HealthGate(settings.api_url)
    # ENH-015: the pod's one path to the backend's token check and old-token counter.
    backend_auth = (
        BackendAuth(settings.api_url, settings.internal_token) if settings.internal_token else None
    )
    ctx = ToolContext(settings=settings, gate=gate)

    registered: list[str] = []
    for category, modules in CATEGORY_MODULES.items():
        if category not in categories:
            continue
        for module in modules:
            module.register(mcp, client, ctx)
        registered.append(category)
    logger.info("MCP tool categories enabled: %s", sorted(registered))
    refuse_unknown_arguments(mcp)
    # 022 FR-022.15: title and hints on every tool, from one table; an unclassified tool refuses
    # the start (022-D3).
    apply_annotations(mcp)
    # 022 FR-022.21 - .23: a generated outputSchema per typed tool, and its structuredContent.
    schemas = attach_output_schemas(mcp)
    shape_results(mcp, schemas)

    @mcp.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(request: Request) -> JSONResponse:
        """Never blocks on a probe (snapshots only); reasons are coarse because the route is
        unauthenticated and detailed reasons carry internal URLs."""
        dependencies = {}
        for dep in DEPENDENCIES:
            available, reason = gate.snapshot(dep)
            dependencies[dep] = {"available": available, "reason": gate.public_reason(reason)}
        body: dict[str, Any] = {
            "status": "ok",
            "service": "midataworks-mcp",
            "categories": sorted(registered),
            "dependencies": dependencies,
        }
        unknown = sorted(settings.unknown_categories())
        if unknown:
            body["unknown_categories"] = unknown
        # ENH-015 FR-18: the old static token's use, from the backend's persisted counts.
        if backend_auth is not None:
            block = await backend_auth.legacy_block(accepted=bool(settings.auth_token))
            if block is not None:
                body["legacy_mcp_token"] = block
        return JSONResponse(body)

    async def _close_backend_clients() -> None:
        closers = [client.close, gate.aclose]
        if backend_auth is not None:
            closers.append(backend_auth.aclose)
        for close in closers:
            try:
                await close()
            except Exception:  # noqa: BLE001 - best-effort shutdown
                logger.debug("Closing an MCP backend client failed", exc_info=True)

    mcp.close_backend_clients = _close_backend_clients  # type: ignore[attr-defined]
    mcp.dataworks_identity = settings.agent_identity  # type: ignore[attr-defined]
    mcp.backend_auth = backend_auth  # type: ignore[attr-defined]
    return mcp, client


def as_one_block(result: Any) -> Any:
    """A list result as ONE JSON text block (the PII run's L5, 2026-10-20).

    The SDK renders a returned list as one content block PER ITEM, so an empty list arrived as
    ``content: []``: indistinguishable from a dropped response, and a client that read the first
    block crashed on it. A ``None`` result is the same zero blocks. Every list (and ``None``) is
    therefore serialised here, so ``[]`` is a block that says ``[]`` and a non-empty list is one
    JSON array rather than N fragments (finding F-6 of the same run).
    """
    if result is None:
        return "null"
    if isinstance(result, list | tuple):
        return pydantic_core.to_json(list(result), fallback=str, indent=2).decode()
    return result


def _strict_arguments(tool_name: str, base: type[ArgModelBase]) -> type[ArgModelBase]:
    """``base`` (the SDK's argument model for one tool) refusing any name it does not declare.

    The refusal names the unknown arguments and every accepted one, so a caller can correct the
    call. ``hide_input_in_errors`` keeps the submitted values out of the error text: a secret
    argument (``SECRET_PARAMS``) sent beside a misspelt name must not be echoed back.
    """
    accepted = sorted({field.alias or name for name, field in base.model_fields.items()})
    known = set(accepted) | set(base.model_fields)

    class Strict(base):  # type: ignore[valid-type, misc]
        model_config = ConfigDict(hide_input_in_errors=True, title=f"{tool_name} arguments")

        @model_validator(mode="before")
        @classmethod
        def _refuse_unknown(cls, data: Any) -> Any:
            if isinstance(data, dict):
                unknown = sorted(str(key) for key in data if key not in known)
                if unknown:
                    raise ValueError(
                        f"unknown argument(s) {', '.join(unknown)}; {tool_name} accepts "
                        f"{', '.join(accepted) if accepted else 'no arguments'}. Nothing was run."
                    )
            return data

    return Strict


def refuse_unknown_arguments(mcp: MCPServer) -> int:
    """Make EVERY registered tool refuse an argument name it does not declare. Returns the count.

    The SDK's argument models ignore extra keys, so a misplaced or misspelt name was dropped and
    the call ran on defaults: miWorkbench's server changed GPU work that way (2026-11-10). This is
    server-wide, applied once after registration, so no tool can opt out by omission. The
    published input schema says the same (``additionalProperties: false``).
    """
    manager = mcp._tool_manager  # noqa: SLF001 - the SDK offers no public hook
    count = 0
    for tool in manager.list_tools():
        tool.fn_metadata.arg_model = _strict_arguments(tool.name, tool.fn_metadata.arg_model)
        tool.parameters = {**tool.parameters, "additionalProperties": False}
        count += 1
    return count


#: The generated per-tool output schemas (``scripts/generate_output_schemas.py``; FR-022.21).
OUTPUT_SCHEMAS_FILE = "output_schemas.json"


def load_output_schemas() -> dict[str, dict[str, Any]]:
    """``{tool: schema}`` from the generated file shipped in this package (no backend import)."""
    from importlib import resources

    text = resources.files(__package__).joinpath(OUTPUT_SCHEMAS_FILE).read_text(encoding="utf-8")
    tools: dict[str, dict[str, Any]] = json.loads(text)["tools"]
    return tools


def attach_output_schemas(
    mcp: MCPServer, schemas: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, Any]]:
    """Publish each typed tool's ``outputSchema``. Returns ``{tool: schema}`` for the registered ones.

    Set on ``fn_metadata`` before the first ``list_tools()``: ``Tool.output_schema`` is a cached
    property. ``output_model`` stays ``None``, so the SDK advertises without validating. A schema
    naming a tool that no module declares is a stale file and refuses the start; a tool of a
    disabled category is skipped.
    """
    schemas = load_output_schemas() if schemas is None else schemas
    declared = {
        name
        for modules in CATEGORY_MODULES.values()
        for module in modules
        for name in tool_names_declared(module)
    }
    stale = sorted(set(schemas) - declared)
    if stale:
        raise SystemExit(
            f"output_schemas.json names tools no module declares: {', '.join(stale)}. Regenerate: "
            "cd backend && python -m scripts.generate_output_schemas --write"
        )
    manager = mcp._tool_manager  # noqa: SLF001 - the SDK offers no public hook
    attached: dict[str, dict[str, Any]] = {}
    for tool in manager.list_tools():
        schema = schemas.get(tool.name)
        if schema is not None:
            tool.fn_metadata.output_schema = schema
            tool.__dict__.pop("output_schema", None)  # drop a cached value, if any
            attached[tool.name] = schema
    return attached


def shaped(result: Any, structured: bool) -> Any:
    """One tool result as the client receives it (FR-022.23; the PII run's L5 for lists).

    Without a schema: a list or ``None`` becomes one JSON text block (:func:`as_one_block`), anything
    else is left to the SDK. With a schema: a ``CallToolResult`` whose text is byte-identical to that
    and whose ``structuredContent`` is the value when it is a dict, else ``{"result": value}`` (a
    list, a scalar or ``None``), so every answer of a schema'd tool is structured (A30).
    """
    if isinstance(result, CallToolResult):
        return result
    text = as_one_block(result)
    if not structured:
        return text
    content = _convert_to_content(text)
    data = (
        result
        if isinstance(result, dict)
        else {"result": pydantic_core.to_jsonable_python(result, fallback=str)}
    )
    return CallToolResult(content=content, structured_content=data)


def shape_results(mcp: MCPServer, schemas: dict[str, dict[str, Any]]) -> int:
    """Route every registered tool's result through :func:`shaped`. Returns the count."""
    manager = mcp._tool_manager  # noqa: SLF001 - the SDK offers no public hook
    wrapped = 0
    for tool in manager.list_tools():

        def make(
            fn: Callable[..., Awaitable[Any]], structured: bool
        ) -> Callable[..., Awaitable[Any]]:
            async def one_result(*args: Any, **kwargs: Any) -> Any:
                return shaped(await fn(*args, **kwargs), structured)

            return one_result

        tool.fn = make(tool.fn, tool.name in schemas)
        wrapped += 1
    return wrapped


def wrap_list_results(mcp: MCPServer) -> int:
    """Lists as one block, without structured output (kept for callers that build their own
    server; ``build_server`` uses :func:`shape_results`)."""
    return shape_results(mcp, {})


def build_http_app(mcp: MCPServer, settings: MCPSettings) -> Starlette:
    """The streamable-HTTP ASGI app ``__main__`` serves: stateless JSON, bearer-gated.

    mcp 1.x took these on the server's constructor; 2.x takes them here. ``host`` is passed on
    purpose: the app factory defaults to ``127.0.0.1``, and that default switches on DNS-rebinding
    protection with an allow-list of loopback ``Host`` headers only, so every request arriving as
    ``midataworks-mcp:8765`` (the in-cluster service) or through the ingress would be answered
    ``421 Invalid Host header``. With the bind host (``0.0.0.0`` in the pod) the protection stays
    off, as it was under 1.x; the bearer token is the gate.
    """
    app = mcp.streamable_http_app(
        json_response=True,
        stateless_http=True,
        host=settings.host,
        max_request_body_size=MAX_REQUEST_BODY_BYTES,
    )
    # ENH-015 FR-1: every request but /health and the PRM documents needs a live credential: the
    # old token (counted), or an access token or per-client key the backend vouches for.
    app.add_middleware(
        McpAuthMiddleware,
        token=settings.auth_token,
        backend=getattr(mcp, "backend_auth", None),
    )
    return app


def wrap_tool_with_audit(mcp: MCPServer) -> int:
    """Wrap every registered tool's function with the audit logger. Returns the count wrapped."""
    identity = getattr(mcp, "dataworks_identity", "agent:unknown")
    manager = mcp._tool_manager  # noqa: SLF001 - the SDK offers no public hook
    wrapped = 0
    for tool in manager.list_tools():
        original = tool.fn

        def make_wrapper(
            fn: Callable[..., Awaitable[Any]], tool_name: str
        ) -> Callable[..., Awaitable[Any]]:
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                start = time.monotonic()
                try:
                    result = await fn(*args, **kwargs)
                except Exception as exc:
                    AuditToolLogger.log(
                        tool_name,
                        identity,
                        kwargs,
                        f"error:{type(exc).__name__}",
                        (time.monotonic() - start) * 1000,
                    )
                    raise
                # 022: a schema'd tool's result arrives shaped; read its structured value.
                value = result.structured_content if isinstance(result, CallToolResult) else result
                status = (
                    "pending"
                    if isinstance(value, dict)
                    and value.get("status") == "pending"
                    and "approval_id" in value
                    else (
                        "unavailable"
                        # The unavailable shape names a dependency (a string); the HF preview's
                        # own ``unavailable`` list of missing facts is not it (review R2).
                        if isinstance(value, dict) and isinstance(value.get("unavailable"), str)
                        else "ok"
                    )
                )
                AuditToolLogger.log(
                    tool_name, identity, kwargs, status, (time.monotonic() - start) * 1000
                )
                return result

            return wrapper

        tool.fn = make_wrapper(original, tool.name)
        wrapped += 1
    return wrapped
