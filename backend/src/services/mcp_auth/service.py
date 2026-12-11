"""The authorization server's state (ENH-015 FR-4 to FR-18; contract ``mistudio.mcp-client-approval/v1``).

Each function takes the session and commits what it changed. HTTP shapes live in
``api/mcp_oauth.py``; this module is given the request's origin, source address and user agent.

Lifetimes and limits are the contract's ``constants`` (D4, D10; FPRD FR-5, FR-9; P0 §6). Every
timestamp comes from ``clock.utc_now()`` read through the module, so one patch moves time for the
whole flow (the conformance harness's ``clock_advance``).
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ...core import clock
from ...core.ids import new_id
from ...mcp_server.origins import APP_ID, Origin, resource_matches
from ...models.approval import Approval
from ...models.mcp_client import McpAuthorization, McpClient, McpLegacyTokenUse, McpToken
from . import credentials

logger = logging.getLogger(__name__)

ACTION = "mcp_client_connect"
SCOPE = "full"

ACCESS_TTL = timedelta(seconds=3600)
REFRESH_IDLE = timedelta(seconds=7_776_000)
CODE_TTL = timedelta(seconds=60)
APPROVAL_TTL = timedelta(seconds=600)
DENY_COOLDOWN = timedelta(seconds=600)
UNUSED_REGISTRATION = timedelta(seconds=86_400)
LAST_USED_EVERY = timedelta(seconds=60)
LEGACY_IN_USE = timedelta(seconds=2_592_000)
#: Expired codes, authorizations and tokens are kept this long for the record, then pruned.
KEEP_EXPIRED = timedelta(days=7)

REGISTRATIONS_PER_SOURCE_PER_HOUR = 20
PENDING_APPROVALS_PER_SOURCE = 5
NAME_MAX = 200
REDIRECT_MAX = 10
REDIRECT_LEN_MAX = 2000
FALLBACK_NAME = "Unnamed client"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")
_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PROCESS_STARTED = clock.utc_now()


class OAuthError(Exception):
    """An OAuth error answer: ``error``, ``error_description`` and the HTTP status."""

    def __init__(
        self, error: str, description: str, status: int = 400, retry_after: int | None = None
    ) -> None:
        super().__init__(f"{error}: {description}")
        self.error = error
        self.description = description
        self.status = status
        self.retry_after = retry_after

    def body(self) -> dict[str, str]:
        return {"error": self.error, "error_description": self.description}


def now() -> datetime:
    return clock.utc_now()


# --------------------------------------------------------------------------------------------
# Redirect addresses (contract redirect_uri_rules)
# --------------------------------------------------------------------------------------------


def _netloc_host(uri: str) -> str:
    """The host as written (``[::1]`` keeps its brackets), lower case."""
    netloc = urlsplit(uri).netloc.rsplit("@", 1)[-1].lower()
    if netloc.startswith("["):
        return netloc[: netloc.index("]") + 1]
    return netloc.split(":", 1)[0]


def is_loopback_redirect(uri: str) -> bool:
    parts = urlsplit(uri)
    return parts.scheme == "http" and _netloc_host(uri) in LOOPBACK_HOSTS


def redirect_allowed(uri: Any) -> bool:
    """Loopback over http, or any https address; never a fragment, user information, a wildcard
    or another scheme."""
    if not isinstance(uri, str) or not uri or len(uri) > REDIRECT_LEN_MAX:
        return False
    if any(ch <= " " or ch == "\x7f" for ch in uri):
        # urlsplit silently drops tab and newline (WHATWG), so "http://local\thost/" would be
        # read as loopback while the stored and shown address differs from the one matched.
        return False
    try:
        parts = urlsplit(uri)
        _ = parts.port  # a malformed port raises
    except ValueError:
        return False
    if parts.fragment or "#" in uri or "@" in parts.netloc or "*" in uri or not parts.hostname:
        return False
    if parts.scheme == "https":
        return True
    return is_loopback_redirect(uri)


def redirect_matches(presented: str, registered: Iterable[str]) -> bool:
    """Exact match, except that a loopback host matches on any port (RFC 8252 §7.3); the three
    loopback hosts are distinct, and scheme, path and query are compared as strings."""
    if not isinstance(presented, str) or not redirect_allowed(presented):
        return False
    for uri in registered:
        if presented == uri:
            return True
        if is_loopback_redirect(presented) and is_loopback_redirect(uri):
            a, b = urlsplit(presented), urlsplit(uri)
            if (
                _netloc_host(presented) == _netloc_host(uri)
                and a.path == b.path
                and a.query == b.query
            ):
                return True
    return False


# --------------------------------------------------------------------------------------------
# Registration (FR-4, FR-5)
# --------------------------------------------------------------------------------------------


async def register_client(
    db: AsyncSession, document: Any, *, source: str | None, user_agent: str | None
) -> McpClient:
    """Register a public client (DCR). It grants nothing: the client can only start an
    authorization. Any requested ``token_endpoint_auth_method`` is registered as ``none``."""
    if not isinstance(document, dict):
        raise OAuthError("invalid_client_metadata", "The body must be a JSON object.")
    uris = document.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > REDIRECT_MAX:
        raise OAuthError("invalid_redirect_uri", "redirect_uris must list 1 to 10 addresses.")
    for uri in uris:
        if not redirect_allowed(uri):
            raise OAuthError(
                "invalid_redirect_uri",
                "Each redirect address must be a loopback address over http (127.0.0.1, "
                "localhost or [::1], any port) or an https address, with no fragment, user "
                "information or wildcard.",
            )
    grants = document.get("grant_types", ["authorization_code", "refresh_token"])
    if (
        not isinstance(grants, list)
        or "authorization_code" not in grants
        or not set(grants) <= {"authorization_code", "refresh_token"}
    ):
        raise OAuthError(
            "invalid_client_metadata",
            "grant_types must include authorization_code and may add only refresh_token.",
        )
    responses = document.get("response_types", ["code"])
    if not isinstance(responses, list) or set(responses) != {"code"}:
        raise OAuthError("invalid_client_metadata", "response_types may hold only code.")
    scope = document.get("scope")
    if scope is not None and (not isinstance(scope, str) or _scope_problem(scope)):
        raise OAuthError("invalid_client_metadata", "scope may only be full.")
    when = now()
    if source is not None:
        recent = (
            await db.execute(
                select(func.count())
                .select_from(McpClient)
                .where(
                    McpClient.registered_from == source,
                    McpClient.registered_at > when - timedelta(hours=1),
                )
            )
        ).scalar_one()
        if recent >= REGISTRATIONS_PER_SOURCE_PER_HOUR:
            raise OAuthError(
                "temporarily_unavailable",
                "Too many client registrations from this address; try again within the hour.",
                status=429,
                retry_after=3600,
            )
    name = document.get("client_name")
    name = name.strip()[:NAME_MAX] if isinstance(name, str) and name.strip() else FALLBACK_NAME
    kept = {
        k: document[k]
        for k in ("client_uri", "software_id", "software_version", "application_type")
        if isinstance(document.get(k), str)
    }
    client = McpClient(
        id=credentials.new_client_id(),
        name=name,
        kind="oauth",
        redirect_uris=[str(u) for u in uris],
        metadata_doc=kept,
        registered_at=when,
        registered_from=source,
        registered_user_agent=(user_agent or "")[:500] or None,
    )
    db.add(client)
    await db.commit()
    logger.info("MCP client %s registered from %s", client.id, source)
    return client


def registration_answer(client: McpClient) -> dict[str, Any]:
    """Contract ``RegistrationAnswer`` (status 201): no secret, ever."""
    return {
        "client_id": client.id,
        "client_id_issued_at": int(client.registered_at.timestamp()),
        "client_name": client.name,
        "redirect_uris": list(client.redirect_uris),
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": SCOPE,
    }


async def get_client(db: AsyncSession, client_id: Any) -> McpClient | None:
    if not isinstance(client_id, str) or not client_id or len(client_id) > 40:
        return None
    return await db.get(McpClient, client_id)


def _scope_problem(scope: str) -> bool:
    """True when ``scope`` names anything but ``full`` (``offline_access`` is ignored)."""
    return any(s not in (SCOPE, "offline_access") for s in scope.split())


# --------------------------------------------------------------------------------------------
# Authorization (FR-6 to FR-9)
# --------------------------------------------------------------------------------------------


@dataclass
class AuthorizeOutcome:
    """One of: ``error`` (400, not redirected), ``redirect`` (302), or ``filed`` (pending)."""

    error: OAuthError | None = None
    redirect: str | None = None
    authorization: McpAuthorization | None = None
    approval: Approval | None = None
    handle: str | None = None
    client: McpClient | None = None


def redirect_with(uri: str, params: Mapping[str, str | None]) -> str:
    query = urlencode({k: v for k, v in params.items() if v is not None})
    return uri + ("&" if "?" in uri else "?") + query


def _error_redirect(
    uri: str, error: str, description: str, origin: Origin, state: str | None
) -> AuthorizeOutcome:
    return AuthorizeOutcome(
        redirect=redirect_with(
            uri,
            {
                "error": error,
                "error_description": description,
                "state": state,
                "iss": origin.issuer,
            },
        )
    )


async def in_cooldown(db: AsyncSession, client_id: str) -> bool:
    """FR-9: a client denied in the last 10 minutes is refused at ``/authorize``."""
    since = now() - DENY_COOLDOWN
    row = (
        await db.execute(
            select(Approval.id)
            .join(McpAuthorization, McpAuthorization.approval_id == Approval.id)
            .where(
                McpAuthorization.client_id == client_id,
                Approval.action == ACTION,
                Approval.status == "rejected",
                Approval.decided_at >= since,
            )
            .limit(1)
        )
    ).first()
    return row is not None


async def pending_from(db: AsyncSession, source: str) -> int:
    """Client-connection approvals still waiting that were filed from ``source``."""
    return int(
        (
            await db.execute(
                select(func.count())
                .select_from(Approval)
                .where(
                    Approval.action == ACTION,
                    Approval.status == "pending",
                    Approval.expires_at > now(),
                    Approval.payload["source_address"].astext == source,
                )
            )
        ).scalar_one()
    )


def approval_summary(client: McpClient, source: str | None, loopback: bool) -> str:
    where = source or "an unknown address"
    text = f"{client.name} on {where} wants to use miDataworks's tools."
    if not loopback:
        text += (
            " Its redirect address is not on the requesting machine: approve only if you "
            "expect this client (for example claude.ai)."
        )
    return text


async def authorize(
    db: AsyncSession,
    params: Mapping[str, list[str]],
    *,
    origin: Origin,
    source: str | None,
    user_agent: str | None,
) -> AuthorizeOutcome:
    """``GET /authorize`` (FR-6): check every parameter, then file ONE client-connection request.

    Until ``client_id`` and ``redirect_uri`` are proven nothing is redirected (``400``); after,
    every refusal redirects with ``error``, ``state`` (when sent) and ``iss``."""

    def one(name: str) -> str | None:
        values = params.get(name) or []
        return values[0] if len(values) == 1 else None

    def repeated(name: str) -> bool:
        return len(params.get(name) or []) > 1

    if repeated("client_id") or repeated("redirect_uri"):
        return AuthorizeOutcome(error=OAuthError("invalid_request", "A parameter is repeated."))
    client = await get_client(db, one("client_id"))
    if client is None:
        return AuthorizeOutcome(error=OAuthError("invalid_request", "Unknown client_id."))
    redirect_uri = one("redirect_uri")
    if redirect_uri is None or not redirect_matches(redirect_uri, client.redirect_uris):
        return AuthorizeOutcome(
            error=OAuthError(
                "invalid_request", "redirect_uri is missing or is not one this client registered."
            )
        )
    state = one("state")
    if any(len(v) > 1 for v in params.values()):
        return _error_redirect(
            redirect_uri, "invalid_request", "A parameter is repeated.", origin, state
        )
    if one("response_type") != "code":
        return _error_redirect(
            redirect_uri, "unsupported_response_type", "response_type must be code.", origin, state
        )
    challenge = one("code_challenge")
    if challenge is None or not _CHALLENGE.fullmatch(challenge):
        return _error_redirect(
            redirect_uri,
            "invalid_request",
            "code_challenge must be 43 base64url characters (PKCE S256).",
            origin,
            state,
        )
    if one("code_challenge_method") != "S256":
        return _error_redirect(
            redirect_uri, "invalid_request", "code_challenge_method must be S256.", origin, state
        )
    if state is None or not 1 <= len(state) <= 500:
        return _error_redirect(redirect_uri, "invalid_request", "state is required.", origin, None)
    scope = one("scope")
    if scope is not None and _scope_problem(scope):
        return _error_redirect(
            redirect_uri, "invalid_scope", "The only scope is full.", origin, state
        )
    resource = one("resource")
    if resource is not None and not resource_matches(resource, origin):
        return _error_redirect(
            redirect_uri,
            "invalid_target",
            "resource is not this server's MCP address.",
            origin,
            state,
        )
    if client.revoked_at is not None:
        # ENH015-REVOKED-REFUSE (operator 2026-12-02): revocation is final for a client_id,
        # including one revoked after refresh-token reuse. The client registers again.
        return _error_redirect(
            redirect_uri,
            "access_denied",
            "This client was revoked; register it again to connect.",
            origin,
            state,
        )
    if await in_cooldown(db, client.id):
        return _error_redirect(
            redirect_uri,
            "access_denied",
            "The operator denied this client in the last 10 minutes; try again later.",
            origin,
            state,
        )
    if source is not None and await pending_from(db, source) >= PENDING_APPROVALS_PER_SOURCE:
        return _error_redirect(
            redirect_uri,
            "temporarily_unavailable",
            "Too many connection requests are waiting from this address.",
            origin,
            state,
        )
    return await _file(
        db,
        client,
        redirect_uri=redirect_uri,
        challenge=challenge,
        state=state,
        origin=origin,
        source=source,
        user_agent=user_agent,
    )


async def _file(
    db: AsyncSession,
    client: McpClient,
    *,
    redirect_uri: str,
    challenge: str,
    state: str,
    origin: Origin,
    source: str | None,
    user_agent: str | None,
) -> AuthorizeOutcome:
    """File ONE request in the approvals queue (FR-6) and its authorization row. The approval's
    payload carries D10's fields and nothing secret (no challenge, no state)."""
    from ..approval_service import ApprovalService
    from .approval import EXECUTOR_KEY

    when = now()
    handle = credentials.new_handle()
    agent = (user_agent or "")[:500]
    authorization = McpAuthorization(
        id=new_id("mcpa"),
        client_id=client.id,
        redirect_uri=redirect_uri,
        code_challenge=challenge,
        state=state,
        resource=origin.resource,
        issuer=origin.issuer,
        scope=SCOPE,
        source=source,
        user_agent=agent or None,
        handle_hash=credentials.digest(handle),
        status="pending",
        created_at=when,
        expires_at=when + APPROVAL_TTL,
    )
    db.add(authorization)
    await db.flush()
    loopback = is_loopback_redirect(redirect_uri)
    payload = {
        "authorization_id": authorization.id,
        "client_id": client.id,
        "client_name": client.name,
        "redirect_uri": redirect_uri,
        "redirect_is_loopback": loopback,
        "warnings": [] if loopback else ["non_loopback_redirect"],
        "source_address": source or "",
        "user_agent": agent,
        "scope": SCOPE,
        "resource": origin.resource,
        "issuer": origin.issuer,
    }
    approval = await ApprovalService.create_pending(
        db,
        action=ACTION,
        executor_key=EXECUTOR_KEY,
        payload=payload,
        secret_fields=(),
        requested_by=f"client:{client.id}",
        summary=approval_summary(client, source, loopback),
        ttl=APPROVAL_TTL,
    )
    authorization.approval_id = approval.id
    authorization.expires_at = approval.expires_at
    await db.commit()
    logger.info(
        "MCP client %s asked to connect (authorization %s, approval %s)",
        client.id,
        authorization.id,
        approval.id,
    )
    return AuthorizeOutcome(
        authorization=authorization, approval=approval, handle=handle, client=client
    )


async def _by_handle(
    db: AsyncSession, handle: str | None, *, lock: bool = False
) -> McpAuthorization:
    if not isinstance(handle, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", handle):
        raise OAuthError("invalid_request", "Unknown handle.")
    query = select(McpAuthorization).where(
        McpAuthorization.handle_hash == credentials.digest(handle)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        raise OAuthError("invalid_request", "Unknown handle.")
    return row


async def _decided(db: AsyncSession, row: McpAuthorization) -> str:
    """``pending``, ``approved``, ``denied``, ``expired`` or ``completed`` for one authorization."""
    if row.status in ("issued", "exchanged"):
        return "completed"
    if row.status == "approved" and now() >= row.expires_at:
        # ENH015-LATE-FINISH: approved in time but continued after the request's 10 minutes.
        return "expired"
    if row.status in ("approved", "denied", "expired"):
        return row.status
    approval = await db.get(Approval, row.approval_id) if row.approval_id else None
    if approval is not None:
        await db.refresh(approval)
        if approval.status == "rejected":
            return "denied"
        if approval.status in ("expired", "failed"):
            return "expired"
    if now() >= row.expires_at:
        return "expired"
    return "pending"


async def status(db: AsyncSession, handle: str | None) -> dict[str, Any]:
    """Contract ``AuthorizeStatusAnswer`` (the waiting page's poll)."""
    row = await _by_handle(db, handle)
    return {
        "status": await _decided(db, row),
        "expires_at": row.expires_at.isoformat(),
        "decide_in": APP_ID,
    }


async def continue_(db: AsyncSession, handle: str | None) -> str:
    """``/authorize/continue``: the redirect once decided. Approved: the one-time code is minted
    HERE, once; a second continue answers ``invalid_request`` and mints nothing (FR-9)."""
    row = await _by_handle(db, handle, lock=True)
    decided = await _decided(db, row)
    base = {"state": row.state, "iss": row.issuer}
    if decided == "completed":
        raise OAuthError("invalid_request", "This request was already completed.")
    if decided == "pending":
        raise OAuthError("invalid_request", "The operator has not decided yet.")
    if decided in ("denied", "expired"):
        row.status = decided
        await db.commit()
        description = (
            "The operator denied this connection."
            if decided == "denied"
            else "Nobody approved this connection within 10 minutes."
        )
        return redirect_with(
            row.redirect_uri, {"error": "access_denied", "error_description": description, **base}
        )
    code = credentials.mint(credentials.CODE)
    row.code_hash = credentials.digest(code)
    row.code_expires_at = now() + CODE_TTL
    row.status = "issued"
    await db.commit()
    return redirect_with(row.redirect_uri, {"code": code, **base})


# --------------------------------------------------------------------------------------------
# Tokens (FR-10 to FR-13)
# --------------------------------------------------------------------------------------------


def token_answer(access: str, refresh: str) -> dict[str, Any]:
    """Contract ``TokenAnswer``."""
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
        "refresh_token": refresh,
        "scope": SCOPE,
    }


async def _issue_pair(
    db: AsyncSession, client: McpClient, *, grant_id: str, resource: str, rotated_from: str | None
) -> tuple[dict[str, Any], McpToken]:
    when = now()
    access = credentials.mint(credentials.ACCESS)
    refresh = credentials.mint(credentials.REFRESH)
    refresh_row = McpToken(
        id=new_id("mcpt"),
        client_id=client.id,
        kind="refresh",
        token_hash=credentials.digest(refresh),
        grant_id=grant_id,
        resource=resource,
        scope=SCOPE,
        issued_at=when,
        expires_at=when + REFRESH_IDLE,
        rotated_from=rotated_from,
    )
    db.add(
        McpToken(
            id=new_id("mcpt"),
            client_id=client.id,
            kind="access",
            token_hash=credentials.digest(access),
            grant_id=grant_id,
            resource=resource,
            scope=SCOPE,
            issued_at=when,
            expires_at=when + ACCESS_TTL,
        )
    )
    db.add(refresh_row)
    return token_answer(access, refresh), refresh_row


async def _revoke_where(db: AsyncSession, reason: str, *conditions: Any) -> int:
    result = await db.execute(
        update(McpToken)
        .where(McpToken.revoked_at.is_(None), *conditions)
        .values(revoked_at=now(), revoked_reason=reason)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def _revoke_client(db: AsyncSession, client: McpClient, reason: str, who: str) -> int:
    """End every token of one client and mark it revoked with ``reason``."""
    count = await _revoke_where(db, reason, McpToken.client_id == client.id)
    client.revoked_at = now()
    client.revoked_by = who
    client.revoked_reason = reason
    return count


def _form_value(form: Mapping[str, list[str]], name: str, *, required: bool) -> str | None:
    values = form.get(name) or []
    if len(values) > 1:
        raise OAuthError("invalid_request", f"{name} is repeated.")
    if not values or values[0] == "":
        if required:
            raise OAuthError("invalid_request", f"{name} is required.")
        return None
    return values[0]


async def _token_client(db: AsyncSession, form: Mapping[str, list[str]]) -> McpClient:
    """The client of a ``/token`` request. Missing or unknown is ``invalid_client`` (401). A
    REVOKED client is answered ``invalid_grant`` by the grant checks below (contract revision 2,
    ``errors.token``; ENH015-INVALID-GRANT, RFC 6749 §5.2: these public clients authenticate
    nothing, so a revoked one is a grant failure, not a client-authentication failure)."""
    client = await get_client(db, _form_value(form, "client_id", required=False))
    if client is None:
        raise OAuthError("invalid_client", "Unknown client.", status=401)
    return client


async def token(
    db: AsyncSession, form: Mapping[str, list[str]], *, origin: Origin
) -> dict[str, Any]:
    """``POST /token``: ``authorization_code`` (FR-10) or ``refresh_token`` (FR-11)."""
    grant = _form_value(form, "grant_type", required=True)
    if grant not in ("authorization_code", "refresh_token"):
        raise OAuthError(
            "unsupported_grant_type", "grant_type must be authorization_code or refresh_token."
        )
    client = await _token_client(db, form)
    if grant == "authorization_code":
        return await _exchange_code(db, client, form, origin=origin)
    return await _refresh(db, client, form, origin=origin)


async def _exchange_code(
    db: AsyncSession, client: McpClient, form: Mapping[str, list[str]], *, origin: Origin
) -> dict[str, Any]:
    code = _form_value(form, "code", required=True) or ""
    redirect_uri = _form_value(form, "redirect_uri", required=True)
    verifier = _form_value(form, "code_verifier", required=True)
    resource = _form_value(form, "resource", required=False)
    if not credentials.verifier_ok(verifier):
        raise OAuthError(
            "invalid_request", "code_verifier must be 43 to 128 unreserved characters."
        )
    if resource is not None and not resource_matches(resource, origin):
        raise OAuthError("invalid_target", "resource is not this server's MCP address.")
    row = (
        await db.execute(
            select(McpAuthorization)
            .where(McpAuthorization.code_hash == credentials.digest(code))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.client_id != client.id:
        raise OAuthError("invalid_grant", "The code is not valid for this client.")
    if client.revoked_at is not None and row.status != "exchanged":
        raise OAuthError("invalid_grant", "This client was revoked; connect it again.")
    if row.status == "exchanged" or row.code_used_at is not None:
        # OAuth 2.1 §4.1.3: a reused code revokes what it issued; the client is ended too.
        count = await _revoke_where(db, "authorization_code_reuse", McpToken.grant_id == row.id)
        await _revoke_client(db, client, "authorization_code_reuse", "system")
        await db.commit()
        logger.warning("MCP client %s reused a code; %d tokens revoked", client.id, count)
        raise OAuthError("invalid_grant", "The code was already used.")
    if row.status != "issued" or row.code_expires_at is None or now() >= row.code_expires_at:
        raise OAuthError("invalid_grant", "The code expired.")
    if row.issuer != origin.issuer:
        raise OAuthError("invalid_grant", "The code was issued for another address.")
    if redirect_uri != row.redirect_uri:
        raise OAuthError("invalid_grant", "redirect_uri does not match the authorization.")
    if not credentials.same(credentials.s256(verifier or ""), row.code_challenge):
        raise OAuthError("invalid_grant", "The PKCE code_verifier does not match.")
    row.code_used_at = now()
    row.status = "exchanged"
    answer, _ = await _issue_pair(
        db, client, grant_id=row.id, resource=row.resource, rotated_from=None
    )
    await db.commit()
    logger.info("MCP client %s exchanged authorization %s", client.id, row.id)
    return answer


async def _refresh(
    db: AsyncSession, client: McpClient, form: Mapping[str, list[str]], *, origin: Origin
) -> dict[str, Any]:
    presented = _form_value(form, "refresh_token", required=True) or ""
    scope = _form_value(form, "scope", required=False)
    resource = _form_value(form, "resource", required=False)
    if scope is not None and _scope_problem(scope):
        raise OAuthError("invalid_scope", "The only scope is full.")
    if resource is not None and not resource_matches(resource, origin):
        raise OAuthError("invalid_target", "resource is not this server's MCP address.")
    row = (
        await db.execute(
            select(McpToken)
            .where(McpToken.token_hash == credentials.digest(presented))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.kind != "refresh" or row.client_id != client.id:
        raise OAuthError("invalid_grant", "The refresh token is not valid for this client.")
    if client.revoked_at is not None:
        raise OAuthError("invalid_grant", "This client was revoked; connect it again.")
    if row.replaced_by is not None:
        # Reuse of a rotated refresh token: someone else holds a copy. End the client.
        count = await _revoke_client(db, client, "refresh_token_reuse", "system")
        await db.commit()
        logger.warning("MCP client %s reused a rotated refresh token; %d revoked", client.id, count)
        raise OAuthError("invalid_grant", "The refresh token was already used; connect again.")
    if row.revoked_at is not None:
        raise OAuthError("invalid_grant", "The refresh token was revoked.")
    if row.expires_at is None or now() >= row.expires_at:
        raise OAuthError("invalid_grant", "The refresh token expired; connect again.")
    if row.resource != origin.resource:
        raise OAuthError("invalid_grant", "The refresh token was issued for another address.")
    answer, new_row = await _issue_pair(
        db, client, grant_id=row.grant_id or row.id, resource=row.resource, rotated_from=row.id
    )
    await db.flush()
    row.replaced_by = new_row.id
    row.revoked_at = now()
    row.revoked_reason = "rotated"
    await db.commit()
    return answer


async def revoke(db: AsyncSession, form: Mapping[str, list[str]]) -> None:
    """``POST /revoke`` (RFC 7009): an unknown or another client's token changes nothing and
    answers the same 200; revoking either token of a grant ends the whole grant (FR-13)."""
    presented = _form_value(form, "token", required=True) or ""
    client_id = _form_value(form, "client_id", required=True)
    client = await get_client(db, client_id)
    if client is None:
        raise OAuthError("invalid_client", "Unknown client.", status=401)
    row = (
        await db.execute(
            select(McpToken).where(McpToken.token_hash == credentials.digest(presented))
        )
    ).scalar_one_or_none()
    if row is None or row.client_id != client.id:
        return
    if row.grant_id is not None:
        await _revoke_where(db, "revoked_by_client", McpToken.grant_id == row.grant_id)
    else:
        await _revoke_where(db, "revoked_by_client", McpToken.id == row.id)
    await db.commit()


async def introspect(
    db: AsyncSession,
    presented: str,
    *,
    resource: str | None,
    source: str | None,
    user_agent: str | None,
) -> dict[str, Any]:
    """Contract ``IntrospectionAnswer`` for the MCP pod: an access token bound to ``resource``, or
    a per-client key (any origin). One indexed lookup; ``last_used_at`` is written at most once a
    minute per token (FPRD §8). Never cached by the pod, so a revoke ends the next call."""
    inactive = {"active": False}
    kind = credentials.kind_of(presented or "")
    if kind not in (credentials.ACCESS, credentials.KEY) or len(presented) > 200:
        return inactive
    hashed = credentials.digest(presented)
    row = (
        await db.execute(select(McpToken).where(McpToken.token_hash == hashed))
    ).scalar_one_or_none()
    when = now()
    if row is None or not credentials.same(row.token_hash, hashed):
        return inactive
    if row.revoked_at is not None or (row.expires_at is not None and when >= row.expires_at):
        return inactive
    if row.kind == "access":
        if resource is None or row.resource != resource:
            return inactive
    elif row.kind != "key":
        return inactive
    client = await db.get(McpClient, row.client_id)
    if client is None or client.revoked_at is not None:
        return inactive
    if row.last_used_at is None or when - row.last_used_at >= LAST_USED_EVERY:
        row.last_used_at = when
        row.last_source = source
        client.last_used_at = when
        client.last_source = source
        client.last_user_agent = (user_agent or "")[:500] or None
        await db.commit()
    answer: dict[str, Any] = {
        "active": True,
        "client_id": client.id,
        "kind": "access_token" if row.kind == "access" else "client_key",
        "resource": row.resource,
        "scope": SCOPE,
    }
    if row.expires_at is not None:
        answer["exp"] = int(row.expires_at.timestamp())
    return answer


# --------------------------------------------------------------------------------------------
# Connected clients (FR-14 to FR-16)
# --------------------------------------------------------------------------------------------


def client_row(client: McpClient) -> dict[str, Any]:
    """Contract ``ConnectedClientRow``."""

    def iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    return {
        "client_id": client.id,
        "client_name": client.name,
        "kind": client.kind,
        "redirect_uris": list(client.redirect_uris or []),
        "resource": client.resource,
        "approved_by": client.approved_by or "",
        "approved_at": iso(client.approved_at) or "",
        "last_used_at": iso(client.last_used_at),
        "last_source_address": client.last_source,
        "last_user_agent": client.last_user_agent,
        "status": "revoked" if client.revoked_at else "active",
        "revoked_at": iso(client.revoked_at),
        "revoked_by": client.revoked_by,
        "revoked_reason": client.revoked_reason,
    }


async def list_clients(db: AsyncSession, *, include_revoked: bool = True) -> list[McpClient]:
    """Every approved client and per-client key, the newest approval first."""
    query = select(McpClient).where(McpClient.approved_at.is_not(None))
    if not include_revoked:
        query = query.where(McpClient.revoked_at.is_(None))
    query = query.order_by(McpClient.approved_at.desc(), McpClient.id.desc())
    return list((await db.execute(query)).scalars())


async def revoke_client(db: AsyncSession, client_id: str, who: str) -> McpClient:
    """FR-15: end every token of one client at once; its next MCP call answers 401."""
    from ...core.errors import ConflictError, NotFoundError

    client = await db.get(McpClient, client_id)
    if client is None or client.approved_at is None:
        raise NotFoundError(f"No connected client {client_id}.", code="mcp_client_not_found")
    if client.revoked_at is not None:
        raise ConflictError(
            f"Client {client_id} is already revoked.", code="mcp_client_already_revoked"
        )
    count = await _revoke_client(db, client, "operator", who)
    await db.commit()
    logger.info("MCP client %s revoked by %s (%d tokens)", client.id, who, count)
    return client


async def issue_key(db: AsyncSession, name: str, who: str) -> tuple[McpClient, str]:
    """FR-16: a per-client key for a client that cannot run the flow. Returned ONCE; only its
    hash is stored. Not bound to one origin (contract ``ConnectedClientRow.resource``)."""
    when = now()
    client = McpClient(
        id=credentials.new_client_id(),
        name=name.strip()[:NAME_MAX] or FALLBACK_NAME,
        kind="key",
        redirect_uris=[],
        metadata_doc={},
        registered_at=when,
        approved_by=who,
        approved_at=when,
        resource=None,
    )
    key = credentials.mint(credentials.KEY)
    db.add(client)
    await db.flush()
    db.add(
        McpToken(
            id=new_id("mcpt"),
            client_id=client.id,
            kind="key",
            token_hash=credentials.digest(key),
            grant_id=None,
            resource=None,
            scope=SCOPE,
            issued_at=when,
            expires_at=None,
        )
    )
    await db.commit()
    logger.info("MCP per-client key issued for %s by %s", client.id, who)
    return client, key


def key_answer(client: McpClient, key: str) -> dict[str, Any]:
    """Contract ``ClientKeyIssueAnswer``: the one answer that shows the key."""
    return {
        "client_id": client.id,
        "client_name": client.name,
        "kind": "key",
        "key": key,
        "shown_once": True,
    }


# --------------------------------------------------------------------------------------------
# The approval as the Approvals page reads it (contract ClientConnectionApproval)
# --------------------------------------------------------------------------------------------

_APPROVAL_STATUS = {
    "pending": "pending",
    "executing": "approved",
    "executed": "approved",
    "rejected": "denied",
    "expired": "expired",
    "failed": "expired",
}


def connection_view(row: Approval) -> dict[str, Any] | None:
    """The client-connection request in the contract's shape, or None for another action. A
    pending row past its expiry reads ``expired``. Never a token, code, challenge or state."""
    if row.action != ACTION:
        return None
    payload = row.payload or {}
    state = _APPROVAL_STATUS.get(row.status, row.status)
    if state == "pending" and row.expires_at <= now():
        state = "expired"

    def iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    return {
        "approval_id": row.id,
        "action": ACTION,
        "status": state,
        "client_id": payload.get("client_id"),
        "client_name": payload.get("client_name"),
        "redirect_uri": payload.get("redirect_uri"),
        "redirect_is_loopback": bool(payload.get("redirect_is_loopback")),
        "warnings": list(payload.get("warnings") or []),
        "source_address": payload.get("source_address") or "",
        "user_agent": payload.get("user_agent") or "",
        "scope": payload.get("scope") or SCOPE,
        "resource": payload.get("resource"),
        "issuer": payload.get("issuer"),
        "requested_at": iso(row.created_at),
        "expires_at": iso(row.expires_at),
        "decided_by": row.decided_by,
        "decided_at": iso(row.decided_at),
    }


# --------------------------------------------------------------------------------------------
# The old static token (FR-18)
# --------------------------------------------------------------------------------------------


async def record_legacy_uses(db: AsyncSession, uses: Iterable[dict[str, Any]]) -> int:
    """Add counts of old-token use per source and user agent (pushed by the MCP pod)."""
    n = 0
    for use in uses:
        count = int(use.get("count") or 0)
        if count <= 0:
            continue
        last = use.get("last_used_at")
        when = datetime.fromisoformat(last) if isinstance(last, str) else now()
        statement = insert(McpLegacyTokenUse).values(
            source=str(use.get("source_address") or "?")[:200],
            user_agent=str(use.get("user_agent") or "?")[:500],
            count=count,
            first_used_at=when,
            last_used_at=when,
        )
        statement = statement.on_conflict_do_update(
            index_elements=["source", "user_agent"],
            set_={
                "count": McpLegacyTokenUse.count + statement.excluded.count,
                "last_used_at": func.greatest(
                    McpLegacyTokenUse.last_used_at, statement.excluded.last_used_at
                ),
            },
        )
        await db.execute(statement)
        n += 1
    await db.commit()
    return n


async def legacy_block(db: AsyncSession) -> dict[str, Any]:
    """Contract ``LegacyMcpTokenHealth``. ``accepted`` is the MCP pod's to set (it holds the token);
    here it is True while the static token exists anywhere (until P4)."""
    rows = list(
        (
            await db.execute(
                select(McpLegacyTokenUse).order_by(McpLegacyTokenUse.last_used_at.desc())
            )
        ).scalars()
    )
    last = rows[0].last_used_at if rows else None
    first = min((r.first_used_at for r in rows), default=None)
    window = os.environ.get("MCP_LEGACY_WINDOW_ENDS_ON", "").strip() or None
    if window is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", window):
        window = None
    return {
        "accepted": True,
        "in_use": bool(last and now() - last <= LEGACY_IN_USE),
        "count": int(sum(int(r.count) for r in rows)),
        "counting_since": (first or _PROCESS_STARTED).isoformat(),
        "last_used_at": last.isoformat() if last else None,
        "window_ends_on": window,
        "sources": [
            {
                "source_address": r.source,
                "user_agent": r.user_agent,
                "count": int(r.count),
                "first_used_at": r.first_used_at.isoformat(),
                "last_used_at": r.last_used_at.isoformat(),
            }
            for r in rows[:50]
        ],
    }


# --------------------------------------------------------------------------------------------
# Retention (FR-5, FPRD §5)
# --------------------------------------------------------------------------------------------


@dataclass
class Pruned:
    clients: list[str] = field(default_factory=list)
    authorizations: int = 0
    tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "clients": len(self.clients),
            "client_ids": self.clients,
            "authorizations": self.authorizations,
            "tokens": self.tokens,
        }


def prune(db: Session) -> Pruned:
    """Delete registrations never approved within 24 hours, and expired codes and tokens kept past
    :data:`KEEP_EXPIRED`. Revoked and approved clients are KEPT for the record."""
    when = now()
    deleted = db.execute(
        delete(McpClient)
        .where(
            McpClient.kind == "oauth",
            McpClient.approved_at.is_(None),
            McpClient.registered_at < when - UNUSED_REGISTRATION,
        )
        .returning(McpClient.id)
    )
    clients = sorted(str(r[0]) for r in deleted)
    authorizations = db.execute(
        delete(McpAuthorization).where(McpAuthorization.expires_at < when - KEEP_EXPIRED)
    )
    tokens = db.execute(
        delete(McpToken).where(
            McpToken.expires_at.is_not(None), McpToken.expires_at < when - KEEP_EXPIRED
        )
    )
    db.commit()
    return Pruned(
        clients,
        int(authorizations.rowcount or 0),  # type: ignore[attr-defined]
        int(tokens.rowcount or 0),  # type: ignore[attr-defined]
    )
