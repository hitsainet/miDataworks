"""The MCP authorization server's HTTP routes (ENH-015; contract ``constants.paths``, P0 §4).

Served by the backend at the ROOT of each MCP host: the MCP Ingress routes exactly these paths to
the backend (``k8s/base/mcp.yaml``); everything else on the MCP host goes to the MCP pod. On the UI
hosts these paths belong to the frontend, so nothing here is reachable there.

- ``GET /.well-known/oauth-authorization-server``: RFC 8414 metadata, per origin.
- ``GET /authorize``: checks every parameter and files ONE client-connection approval (FR-6). A
  browser gets the waiting page; ``Accept: application/json`` gets ``AuthorizePendingAnswer`` (202).
- ``GET /authorize/status`` and ``/authorize/continue``: the waiting page's poll and its redirect.
- ``POST /token``, ``/register``, ``/revoke``.

The origin is read from the ``Host`` header through the origin table (``mcp_server/origins.py``),
never from ``X-Forwarded-*``. A Host outside the table answers 404: it is not an OAuth origin.
These routes are not in the OpenAPI document: the suite contract
``mistudio-mcp-client-approval-v1.json`` describes them, and the conformance cases test them.
"""

from __future__ import annotations

import html
import json
import logging
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.database import get_db
from ..core.socket_peer import socket_peer
from ..mcp_server import origins
from ..services.mcp_auth import service
from ..services.mcp_auth.service import OAuthError

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False, tags=["mcp-oauth"])

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
MAX_FORM_BYTES = 16 * 1024


def source_address(request: Request) -> str | None:
    """The client's address (``origins.source_address``: X-Real-IP behind the ingress, and
    CF-Connecting-IP only from a trusted tunnel address, ENH015-F7-CFIP)."""
    # The socket peer, not request.client: ProxyHeadersMiddleware has replaced that with
    # X-Forwarded-For, the tunnel host for every public client (src/core/socket_peer.py).
    peer = socket_peer(request)
    return origins.source_address(
        peer, request.headers.get("x-real-ip"), request.headers.get("cf-connecting-ip")
    )


def _origin(request: Request) -> origins.Origin:
    origin = origins.for_host(request.headers.get("host"))
    if origin is None:
        raise OAuthError(
            "invalid_request", "This address is not an OAuth origin of miDataworks.", status=404
        )
    return origin


def _error(exc: OAuthError) -> JSONResponse:
    headers = dict(NO_STORE)
    if exc.retry_after is not None:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(exc.body(), status_code=exc.status, headers=headers)


def metadata(origin: origins.Origin) -> dict[str, Any]:
    """Contract ``AuthorizationServerMetadata`` for one origin."""
    return {
        "issuer": origin.issuer,
        "authorization_endpoint": origin.endpoint("/authorize"),
        "token_endpoint": origin.endpoint("/token"),
        "registration_endpoint": origin.endpoint("/register"),
        "revocation_endpoint": origin.endpoint("/revoke"),
        "scopes_supported": [service.SCOPE],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": False,
    }


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server_metadata(request: Request) -> Response:
    try:
        origin = _origin(request)
    except OAuthError as exc:
        return _error(exc)
    return JSONResponse(metadata(origin))


@router.post("/register")
async def register(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        _origin(request)
        raw = await request.body()
        try:
            document = json.loads(raw) if raw else None
        except ValueError:
            document = None
        client = await service.register_client(
            db,
            document,
            source=source_address(request),
            user_agent=request.headers.get("user-agent"),
        )
    except OAuthError as exc:
        return _error(exc)
    return JSONResponse(service.registration_answer(client), status_code=201, headers=NO_STORE)


def _wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


@router.get("/authorize")
async def authorize(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        origin = _origin(request)
    except OAuthError as exc:
        return _error(exc)
    params = parse_qs(request.url.query, keep_blank_values=True)
    outcome = await service.authorize(
        db,
        params,
        origin=origin,
        source=source_address(request),
        user_agent=request.headers.get("user-agent"),
    )
    if outcome.error is not None:
        return _error(outcome.error)
    if outcome.redirect is not None:
        return RedirectResponse(outcome.redirect, status_code=302, headers=NO_STORE)
    assert outcome.approval is not None and outcome.handle is not None
    answer = {
        "handle": outcome.handle,
        "approval_id": outcome.approval.id,
        "status": "pending",
        "expires_at": outcome.approval.expires_at.isoformat(),
        "decide_in": origins.APP_ID,
    }
    if _wants_json(request):
        return JSONResponse(answer, status_code=202, headers=NO_STORE)
    return HTMLResponse(waiting_page(outcome, origin), status_code=200, headers=NO_STORE)


@router.get("/authorize/status")
async def authorize_status(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        _origin(request)
        handle = request.query_params.get("handle")
        return JSONResponse(await service.status(db, handle), headers=NO_STORE)
    except OAuthError as exc:
        return _error(exc)


@router.get("/authorize/continue")
async def authorize_continue(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        _origin(request)
        target = await service.continue_(db, request.query_params.get("handle"))
    except OAuthError as exc:
        return _error(exc)
    return RedirectResponse(target, status_code=302, headers=NO_STORE)


async def _form(request: Request) -> dict[str, list[str]]:
    """The urlencoded body as lists, so a repeated parameter is seen (and refused)."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise OAuthError("invalid_request", "The body must be application/x-www-form-urlencoded.")
    raw = await request.body()
    if len(raw) > MAX_FORM_BYTES:
        raise OAuthError("invalid_request", "The body is too large.")
    try:
        return parse_qs(raw.decode("utf-8"), keep_blank_values=True, strict_parsing=False)
    except UnicodeDecodeError as exc:
        raise OAuthError("invalid_request", "The body is not UTF-8.") from exc


@router.post("/token")
async def token(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        origin = _origin(request)
        answer = await service.token(db, await _form(request), origin=origin)
    except OAuthError as exc:
        return _error(exc)
    return JSONResponse(answer, headers=NO_STORE)


@router.post("/revoke")
async def revoke(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        _origin(request)
        await service.revoke(db, await _form(request))
    except OAuthError as exc:
        return _error(exc)
    return Response(status_code=200, headers=NO_STORE)


# --------------------------------------------------------------------------------------------
# The waiting page (FPRD Q2 (a)): the request's details and a live status; it continues by
# itself the moment the operator decides. It never shows a token or a code.
# --------------------------------------------------------------------------------------------

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Waiting for approval · miDataworks</title>
<style>
:root{{color-scheme:light dark;--bg:#f8fafc;--fg:#0f172a;--muted:#475569;--card:#fff;--line:#e2e8f0;--warn:#92400e;--warnbg:#fef3c7}}
@media (prefers-color-scheme:dark){{:root{{--bg:#020617;--fg:#f1f5f9;--muted:#94a3b8;--card:#0f172a;--line:#334155;--warn:#fcd34d;--warnbg:#451a03}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 Inter,system-ui,sans-serif}}
main{{max-width:36rem;margin:3rem auto;padding:0 16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px}}
dt{{color:var(--muted);font-size:13px}} dd{{margin:0 0 10px;word-break:break-all}}
.warn{{background:var(--warnbg);color:var(--warn);border-radius:8px;padding:8px 10px;margin:10px 0}}
#status{{font-weight:600}} a{{color:inherit}}
</style></head><body><main><div class="card">
<h1 style="font-size:20px;margin:0 0 6px">Waiting for approval</h1>
<p>{headline}</p>
<p>Open <a href="{approvals}" target="_blank" rel="noopener">miDataworks → Approvals</a> and approve or deny it. This page continues by itself.</p>
{warning}
<dl>
<dt>Client</dt><dd>{name}</dd>
<dt>Redirect address</dt><dd>{redirect}</dd>
<dt>From</dt><dd>{source}</dd>
<dt>Browser</dt><dd>{agent}</dd>
<dt>Expires</dt><dd>{expires}</dd>
</dl>
<p id="status" role="status">Waiting for the operator…</p>
</div></main>
<script>
(function(){{
  var handle={handle_json};
  var stop=false;
  function poll(){{
    if(stop)return;
    fetch("/authorize/status?handle="+encodeURIComponent(handle),{{headers:{{"Accept":"application/json"}},cache:"no-store"}})
      .then(function(r){{return r.json();}})
      .then(function(b){{
        var s=b&&b.status;
        if(s==="approved"||s==="denied"||s==="expired"){{
          stop=true;
          document.getElementById("status").textContent=s==="approved"?"Approved. Returning to your client…":(s==="denied"?"Denied.":"Expired: nobody approved it within 10 minutes.");
          window.location.replace("/authorize/continue?handle="+encodeURIComponent(handle));
          return;
        }}
        if(s==="completed"){{stop=true;document.getElementById("status").textContent="Already completed. You can close this page.";return;}}
        setTimeout(poll,2000);
      }})
      .catch(function(){{setTimeout(poll,4000);}});
  }}
  poll();
}})();
</script></body></html>"""


def waiting_page(outcome: service.AuthorizeOutcome, origin: origins.Origin) -> str:
    client = outcome.client
    authorization = outcome.authorization
    assert client is not None and authorization is not None and outcome.handle is not None
    source = authorization.source or "an unknown address"
    ui = (get_settings().public_api_url or "").rstrip("/")
    approvals = f"{ui}/#/approvals" if ui else "/#/approvals"
    loopback = service.is_loopback_redirect(authorization.redirect_uri)
    warning = (
        ""
        if loopback
        else '<p class="warn" role="note">The redirect address is not on the requesting '
        "machine. Approve only if you expect this client (for example claude.ai).</p>"
    )
    return _PAGE.format(
        headline=html.escape(f"{client.name} on {source} wants to use miDataworks's tools."),
        approvals=html.escape(approvals, quote=True),
        warning=warning,
        name=html.escape(client.name),
        redirect=html.escape(authorization.redirect_uri),
        source=html.escape(source),
        agent=html.escape(authorization.user_agent or "unknown"),
        expires=html.escape(authorization.expires_at.isoformat()),
        # json.dumps of a 43-character base64url string; "<" cannot occur in it.
        handle_json=json.dumps(outcome.handle),
    )
