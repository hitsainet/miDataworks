"""The MCP pod's credential check (ENH-015 FR-1, FR-2, FR-15, FR-16, FR-18; contract
``www_authenticate``; P0 §3, §4).

``McpAuthMiddleware`` extends feature 010's ``BearerAuthMiddleware`` (P0 §2.5: the app's own
middleware, not the SDK's). On every request but ``/health`` and the PRM documents:

1. **No credential** (no ``Authorization``, or a scheme other than Bearer): ``401`` with
   ``WWW-Authenticate: Bearer resource_metadata="{prm}", scope="full"``.
2. **The old static token** (BRD D5): accepted, compared in constant time on bytes, and each use
   is pushed to the backend with its source and user agent (FR-18), so a pod restart loses none.
3. **Anything else** is asked of the backend's introspection route (the pod has NO database,
   ADR-016) with the resource of the origin it arrived on. ``active`` passes; otherwise ``401``
   ``Bearer error="invalid_token", resource_metadata="{prm}", scope="full"``. **No positive cache**:
   a revoke ends the very next call (FR-15).

A Host the origin table does not map is not an OAuth origin: its ``401`` is ``Bearer realm=...``,
and the static token and per-client keys still work there. The backend unreachable answers ``503``,
never a pass.

**Nothing here logs a token.** The PRM documents are served from the origin table, never from a
fixed host.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import origins

logger = logging.getLogger(__name__)

SCOPE = "full"
INTROSPECT_PATH = "/internal/mcp-auth/introspect"
LEGACY_PUSH_PATH = "/internal/mcp-auth/legacy-uses"
LEGACY_READ_PATH = "/internal/mcp-auth/legacy"
INTERNAL_HEADER = "X-Internal-Token"
LEGACY_FRESH_S = 10.0
#: The credentials the backend can vouch for: access tokens and per-client keys (contract
#: ``OpaqueToken``, prefix ``mdw``).
CHECKED_PREFIXES = ("mdw_at_", "mdw_ck_")


def no_credential(origin: origins.Origin | None) -> str:
    if origin is None:
        return f'Bearer realm="{origins.APP_ID}"'
    return f'Bearer resource_metadata="{origin.prm_url}", scope="{SCOPE}"'


def invalid_token(origin: origins.Origin | None) -> str:
    if origin is None:
        return f'Bearer realm="{origins.APP_ID}"'
    return f'Bearer error="invalid_token", resource_metadata="{origin.prm_url}", scope="{SCOPE}"'


def prm_document(origin: origins.Origin) -> dict[str, Any]:
    """Contract ``ProtectedResourceMetadata`` for one origin."""
    return {
        "resource": origin.resource,
        "authorization_servers": [origin.issuer],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "miDataworks MCP server",
    }


class BackendAuth:
    """The pod's one path to the backend's token check and old-token counter."""

    def __init__(
        self,
        api_url: str,
        internal_token: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._internal = internal_token
        self._http = httpx.AsyncClient(base_url=api_url, timeout=5.0, transport=transport)
        self._pending: dict[tuple[str, str], dict[str, Any]] = {}
        self._legacy: tuple[float, dict[str, Any]] | None = None
        self._lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        return {INTERNAL_HEADER: self._internal}

    async def introspect(
        self, token: str, resource: str | None, source: str | None, user_agent: str | None
    ) -> bool:
        """True for a live credential; raises ``httpx.HTTPError`` when the backend is down."""
        response = await self._http.post(
            INTROSPECT_PATH,
            json={
                "token": token[:400],
                "resource": resource,
                "source_address": source,
                "user_agent": (user_agent or "")[:500] or None,
            },
            headers=self._headers(),
        )
        response.raise_for_status()
        body = response.json()
        return isinstance(body, dict) and body.get("active") is True

    async def count_legacy(self, source: str | None, user_agent: str | None) -> None:
        """Add one use and push every pending count (a failed push keeps them for the next)."""
        key = ((source or "?")[:200], (user_agent or "?")[:500])
        stamp = datetime.now(UTC).isoformat()
        async with self._lock:
            entry = self._pending.setdefault(
                key, {"source_address": key[0], "user_agent": key[1], "count": 0}
            )
            entry["count"] += 1
            entry["last_used_at"] = stamp
            uses = list(self._pending.values())
            try:
                response = await self._http.post(
                    LEGACY_PUSH_PATH, json={"uses": uses}, headers=self._headers()
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                logger.warning(
                    "Could not push old-token uses (%s); kept for the next", type(exc).__name__
                )
                return
            self._pending.clear()
            self._legacy = (time.monotonic(), response.json())

    async def legacy_block(self, accepted: bool) -> dict[str, Any] | None:
        """The ``legacy_mcp_token`` block for ``/health``: cached for 10 s, else read (2 s)."""
        cached = self._legacy
        if cached is None or time.monotonic() - cached[0] > LEGACY_FRESH_S:
            try:
                response = await self._http.get(
                    LEGACY_READ_PATH, headers=self._headers(), timeout=2.0
                )
                response.raise_for_status()
                self._legacy = cached = (time.monotonic(), response.json())
            except httpx.HTTPError:
                pass
        if cached is None:
            return None
        block = dict(cached[1])
        block["accepted"] = accepted
        return block


def _bearer(header: str) -> str | None:
    """The Bearer value, or None when there is no Bearer credential."""
    if header[:7].lower() != "bearer ":
        return None
    value = header[7:].strip()
    return value or None


class McpAuthMiddleware(BaseHTTPMiddleware):
    """The check above, on every HTTP request except ``/health`` and the PRM documents."""

    def __init__(self, app: Any, token: str, backend: BackendAuth | None) -> None:
        super().__init__(app)
        self._token = token
        self._backend = backend

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if path == "/health":
            return await call_next(request)
        origin = origins.for_host(request.headers.get("host"))
        if path in (origins.PRM_PATH, origins.PRM_ALIAS_PATH) and request.method == "GET":
            if origin is None:
                return JSONResponse({"detail": "Not an OAuth origin."}, status_code=404)
            return JSONResponse(prm_document(origin))
        source = origins.source_address(
            request.client.host if request.client else None,
            request.headers.get("x-real-ip"),
            request.headers.get("cf-connecting-ip"),
        )
        user_agent = request.headers.get("user-agent")
        provided = _bearer(request.headers.get("authorization", ""))
        if provided is None:
            return _unauthorized(no_credential(origin))
        # Bytes, not str: `hmac.compare_digest` raises TypeError on a non-ASCII str, which turned a
        # wrong token into a 500 on an unauthenticated port (miWorkbench MIS-E2E-117).
        if self._token and hmac.compare_digest(
            provided.encode("utf-8"), self._token.encode("utf-8")
        ):
            if self._backend is not None:
                await self._backend.count_legacy(source, user_agent)
            return await call_next(request)
        # Only this app's access tokens and per-client keys are worth a backend call; anything else
        # (another app's token, a refresh token, a code, a stray value) is refused here.
        if self._backend is None or not provided.startswith(CHECKED_PREFIXES):
            return _unauthorized(invalid_token(origin))
        try:
            active = await self._backend.introspect(
                provided, origin.resource if origin else None, source, user_agent
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "Token check failed: the backend did not answer (%s)", type(exc).__name__
            )
            return JSONResponse(
                {"detail": "The miDataworks backend could not check the credential; try again."},
                status_code=503,
            )
        if not active:
            return _unauthorized(invalid_token(origin))
        return await call_next(request)


def _unauthorized(challenge: str) -> Response:
    return JSONResponse(
        {"detail": "Invalid or missing bearer token"},
        status_code=401,
        headers={"WWW-Authenticate": challenge},
    )
