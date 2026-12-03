"""ENH-015 follow-ups from the operator's 2026-12-02 answers (suite ``0xcc/decisions_2026-11-28.md``).

- ENH015-LATE-FINISH (review R-8): a continue after the request's 10 minutes is refused and mints
  no code, even when the operator approved in time.
- ENH015-REVOKED-REFUSE (R-6): a client revoked for refresh-token reuse is refused at
  ``/authorize`` (the operator case is in ``test_approval_flow.py``).
- ENH015-INVALID-GRANT: a revoked client's ``/token`` call answers ``invalid_grant`` (400), and
  ``invalid_client`` (401) is only for a missing or unknown client (contract revision 2).
- ENH015-F7-CFIP (R-7): ``CF-Connecting-IP`` names the source only when the hop is a trusted
  path: the peer in ``MCP_OAUTH_TRUSTED_PROXIES`` and X-Real-IP in ``MCP_TUNNEL_PEERS``; a forged
  header from anywhere else is ignored.
  Applies to the approval card and the per-source limits (both read ``source_address``).
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import text

from src.core.database import async_session_factory, get_sync_engine
from src.mcp_server import origins
from src.services.mcp_auth import credentials, service
from src.services.mcp_auth.service import OAuthError
from tests.unit.mcp_auth import helpers as h

TUNNEL = "192.168.244.10"
REAL = "203.0.113.7"
HOST = "mcp-dataworks.hitsai.net"


def _sql(statement: str, **params: object) -> None:
    with get_sync_engine().begin() as conn:
        conn.execute(text(statement), params)


def _authorize_params(client_id: str, state: str = "st-9") -> dict[str, list[str]]:
    return {
        "client_id": [client_id],
        "redirect_uri": [h.REDIRECT],
        "response_type": ["code"],
        "code_challenge": [credentials.s256(h.verifier())],
        "code_challenge_method": ["S256"],
        "state": [state],
    }


# ---- ENH015-LATE-FINISH ---------------------------------------------------------------------


async def test_a_continue_after_the_ten_minutes_mints_no_code_even_if_approved(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """Control: the ``approved and now() >= expires_at`` branch in ``_decided`` removed → red."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    approved = await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    assert approved.json()["status"] == "executed", approved.text
    assert h.rows("dw_mcp_authorizations")[0]["status"] == "approved"
    _sql(
        "UPDATE dw_mcp_authorizations SET expires_at = now() - interval '1 second' WHERE id = :i",
        i=filed.authorization.id,
    )
    assert await h.status(filed.handle) == "expired"
    redirect = await h.continue_(filed.handle)
    query = parse_qs(urlsplit(redirect).query)
    assert query["error"] == ["access_denied"] and "code" not in query
    assert query["state"] == ["st-1"]
    (row,) = h.rows("dw_mcp_authorizations")
    assert row["code_hash"] is None and row["status"] == "expired"


async def test_a_continue_inside_the_ten_minutes_still_mints_a_code(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """The positive side, so the late-finish branch cannot be passed by refusing everything."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    assert "code=" in await h.continue_(filed.handle)


async def test_a_continue_at_exactly_the_ten_minutes_mints_no_code(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """The boundary is inclusive (``now() >= expires_at``). Review 2026-12-02 control: the
    comparison loosened to ``now() > expires_at + 1 s`` → red (it survived before this test)."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    _sql(
        "UPDATE dw_mcp_authorizations SET expires_at = now() WHERE id = :i",
        i=filed.authorization.id,
    )
    assert await h.status(filed.handle) == "expired"
    assert "code=" not in await h.continue_(filed.handle)


async def test_a_code_issued_before_the_revoke_answers_invalid_grant(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """ENH015-INVALID-GRANT on the code grant: a client revoked after its code was minted is
    ``invalid_grant`` (400), not ``invalid_client``. Review 2026-12-02 control: the code-grant
    revoked branch raising ``invalid_client`` → red (it survived before this test)."""
    registered = await h.register()
    v = h.verifier()
    filed = await h.file(registered.id, v)
    await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    code = h.code_of(await h.continue_(filed.handle))
    _sql("UPDATE dw_mcp_clients SET revoked_at = now() WHERE id = :i", i=registered.id)
    with pytest.raises(OAuthError) as refused:
        await h.exchange(registered.id, code, v)
    assert (refused.value.error, refused.value.status) == ("invalid_grant", 400)
    assert "revoked" in refused.value.description
    assert h.rows("dw_mcp_tokens") == []


# ---- ENH015-REVOKED-REFUSE after refresh reuse, and ENH015-INVALID-GRANT ---------------------


async def _refresh(client_id: str, refresh: str) -> dict:
    async with async_session_factory()() as db:
        return await service.token(
            db,
            {"grant_type": ["refresh_token"], "client_id": [client_id], "refresh_token": [refresh]},
            origin=h.ORIGIN,
        )


async def test_a_client_revoked_for_refresh_reuse_is_refused_for_good(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    registered, pair = await h.connected(client)
    await _refresh(registered.id, pair["refresh_token"])
    with pytest.raises(OAuthError) as reused:
        await _refresh(registered.id, pair["refresh_token"])
    assert reused.value.error == "invalid_grant"
    (row,) = h.rows("dw_mcp_clients")
    assert row["revoked_reason"] == "refresh_token_reuse"
    # A revoked client at /token: invalid_grant (400), never invalid_client (contract rev 2).
    with pytest.raises(OAuthError) as after:
        await _refresh(registered.id, pair["refresh_token"])
    assert (after.value.error, after.value.status) == ("invalid_grant", 400)
    # And at /authorize: access_denied, nothing filed.
    approvals = len(h.rows("dw_approvals"))
    async with async_session_factory()() as db:
        outcome = await service.authorize(
            db,
            _authorize_params(registered.id),
            origin=h.ORIGIN,
            source="192.0.2.10",
            user_agent="ua",
        )
    assert outcome.approval is None and outcome.redirect is not None
    assert parse_qs(urlsplit(outcome.redirect).query)["error"] == ["access_denied"]
    assert len(h.rows("dw_approvals")) == approvals


async def test_an_unknown_client_at_token_is_invalid_client(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    with pytest.raises(OAuthError) as unknown:
        await _refresh("mdw_c_unknown", "mdw_rt_" + "A" * 43)
    assert (unknown.value.error, unknown.value.status) == ("invalid_client", 401)


# ---- ENH015-F7-CFIP ---------------------------------------------------------------------------


INGRESS = "10.1.0.5"
LAN = "192.168.244.222"


@pytest.fixture
def cluster_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "10.1.0.0/16")
    monkeypatch.setenv(origins.TUNNEL_PEERS_ENV, f"{TUNNEL}/32")


@pytest.mark.parametrize(
    ("peer", "real_ip", "cf", "expected"),
    [
        # (a) and (b): the ingress, reached from the tunnel: the tunnel's header names the client.
        (INGRESS, TUNNEL, REAL, REAL),
        # (a) not (b): a LAN client through the ingress forging the header: X-Real-IP.
        (INGRESS, LAN, REAL, LAN),
        # (a) and (b) with no or a malformed header: the tunnel's own address.
        (INGRESS, TUNNEL, None, TUNNEL),
        (INGRESS, TUNNEL, "not-an-ip", TUNNEL),
        # (a) with a malformed X-Real-IP: the peer.
        (INGRESS, "bogus", REAL, INGRESS),
        # Not (a): a peer outside the ingress network forging both headers: the peer.
        (LAN, TUNNEL, REAL, LAN),
        ("198.51.100.9", TUNNEL, REAL, "198.51.100.9"),
        # Not (a): the tunnel host reaching the pod directly (not via the ingress): the peer.
        (TUNNEL, None, REAL, TUNNEL),
    ],
)
def test_cf_connecting_ip_follows_the_suite_rule(
    cluster_env: None, peer: str, real_ip: str | None, cf: str | None, expected: str
) -> None:
    assert origins.source_address(peer, real_ip, cf) == expected


def test_nothing_configured_believes_no_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(origins.TRUSTED_PROXIES_ENV, raising=False)
    monkeypatch.delenv(origins.TUNNEL_PEERS_ENV, raising=False)
    assert origins.source_address(INGRESS, TUNNEL, REAL) == INGRESS


def test_the_deployed_manifests_carry_the_suite_rule_on_both_pods() -> None:
    import ipaddress

    from tests.unit.mcp_auth.test_origins_and_wiring import BACKEND_MANIFEST, MCP_MANIFEST, _env

    pod = _env(MCP_MANIFEST, "midataworks-mcp", "mcp-server")
    api = _env(BACKEND_MANIFEST, "midataworks-backend", "api")
    for name, inside in (
        (origins.TRUSTED_PROXIES_ENV, INGRESS),
        (origins.TUNNEL_PEERS_ENV, TUNNEL),
    ):
        assert pod[name] == api[name], name
        nets = origins.networks(name, pod[name]["value"])
        assert any(ipaddress.ip_address(inside) in n for n in nets), name
    # The tunnel list must not also admit the LAN: that would believe forged headers again.
    tunnel = origins.networks(origins.TUNNEL_PEERS_ENV, pod[origins.TUNNEL_PEERS_ENV]["value"])
    assert not any(ipaddress.ip_address(LAN) in n for n in tunnel)


async def _register_over_http(http: httpx.AsyncClient, headers: dict[str, str]) -> httpx.Response:
    return await http.post(
        "/register",
        json={"client_name": "Claude Code", "redirect_uris": [h.REDIRECT]},
        headers={"host": HOST, **headers},
    )


async def _authorize_over_http(http: httpx.AsyncClient, client_id: str, headers: dict[str, str]):
    return await http.get(
        "/authorize",
        params={k: v[0] for k, v in _authorize_params(client_id).items()},
        headers={"host": HOST, "accept": "application/json", **headers},
    )


async def test_the_routes_put_the_tunnel_named_client_on_the_card(
    client: httpx.AsyncClient, operator_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wiring: ``api/mcp_oauth.source_address`` passes ``cf-connecting-ip``. The ASGI test peer is
    127.0.0.1, set as the trusted ingress, so ``X-Real-IP`` is the hop.
    Control: the header dropped from ``source_address``'s call → red."""
    monkeypatch.setenv("MCP_OAUTH_ORIGINS", f"https://{HOST}={HOST}")
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "127.0.0.1/32")  # the ASGI test peer
    monkeypatch.setenv(origins.TUNNEL_PEERS_ENV, f"{TUNNEL}/32")
    # As ingress-nginx sends it: X-Forwarded-For is also the tunnel host (review 2026-12-02).
    via_tunnel = {"x-real-ip": TUNNEL, "x-forwarded-for": TUNNEL, "cf-connecting-ip": REAL}
    registered = await _register_over_http(client, via_tunnel)
    assert registered.status_code == 201, registered.text
    (row,) = h.rows("dw_mcp_clients")
    assert row["registered_from"] == REAL
    answer = await _authorize_over_http(client, registered.json()["client_id"], via_tunnel)
    assert answer.status_code == 202, answer.text
    (approval,) = h.rows("dw_approvals")
    assert approval["payload"]["source_address"] == REAL
    assert REAL in approval["summary"]
    # The waiting page (a browser's /authorize) names the same client address.
    page = await client.get(
        "/authorize",
        params={
            k: v[0] for k, v in _authorize_params(registered.json()["client_id"], "st-p").items()
        },
        headers={"host": HOST, **via_tunnel},
    )
    assert page.status_code == 200, page.text
    assert f"on {REAL} wants" in page.text and TUNNEL not in page.text


async def test_a_forged_header_from_an_untrusted_hop_is_ignored_on_the_card_and_the_limit(
    client: httpx.AsyncClient, operator_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A LAN machine sending ``CF-Connecting-IP`` gets its own address on the card, and cannot
    dodge its per-source pending limit by rotating the header."""
    monkeypatch.setenv("MCP_OAUTH_ORIGINS", f"https://{HOST}={HOST}")
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "127.0.0.1/32")  # the ASGI test peer
    monkeypatch.setenv(origins.TUNNEL_PEERS_ENV, f"{TUNNEL}/32")
    lan = LAN
    seen: list[str] = []
    for n in range(service.PENDING_APPROVALS_PER_SOURCE + 1):
        forged = {"x-real-ip": lan, "cf-connecting-ip": f"203.0.113.{n + 1}"}
        registered = await _register_over_http(client, forged)
        assert registered.status_code == 201, registered.text
        answer = await _authorize_over_http(client, registered.json()["client_id"], forged)
        seen.append(str(answer.status_code))
    approvals = h.rows("dw_approvals")
    assert {a["payload"]["source_address"] for a in approvals} == {lan}
    assert len(approvals) == service.PENDING_APPROVALS_PER_SOURCE
    assert seen[-1] == "302"  # the limit redirects temporarily_unavailable


async def test_the_mcp_pod_passes_the_tunnel_named_client_to_the_token_check_and_the_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wiring on the MCP pod (review 2026-12-02, gap 1): ``McpAuthMiddleware`` in the production
    app passes ``cf-connecting-ip`` to ``source_address``, so the introspection call and the
    legacy-token count carry the tunnel-named client. Asserts the payload and the call count.
    Control: the header dropped from ``mcp_server/auth.py``'s call → red (source is the tunnel)."""
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_http_app, build_server
    from tests.unit.mcp_auth.test_origins_and_wiring import (
        LIST_TOOLS,
        MCP_HEADERS,
        TOKEN,
        deployed_table,
    )

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "127.0.0.1/32")  # the ASGI test peer
    monkeypatch.setenv(origins.TUNNEL_PEERS_ENV, f"{TUNNEL}/32")
    mcp, _ = build_server(MCPSettings(auth_token=TOKEN))
    app = build_http_app(mcp, MCPSettings(auth_token=TOKEN))
    backend = mcp.backend_auth  # type: ignore[attr-defined]
    checked: list[tuple] = []
    counted: list[tuple] = []

    async def introspect(token, resource, source, user_agent):  # type: ignore[no-untyped-def]
        checked.append((token, resource, source, user_agent))
        return False

    async def count_legacy(source, user_agent):  # type: ignore[no-untyped-def]
        counted.append((source, user_agent))

    monkeypatch.setattr(backend, "introspect", introspect)
    monkeypatch.setattr(backend, "count_legacy", count_legacy)
    via_tunnel = {"x-real-ip": TUNNEL, "cf-connecting-ip": REAL, "user-agent": "ua-1"}
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url=f"https://{HOST}") as http:
            refused = await http.post(
                "/mcp",
                json=LIST_TOOLS,
                headers={**MCP_HEADERS, **via_tunnel, "Authorization": "Bearer mdw_at_x"},
            )
            assert refused.status_code == 401
            legacy = await http.post(
                "/mcp",
                json=LIST_TOOLS,
                headers={**MCP_HEADERS, **via_tunnel, "Authorization": f"Bearer {TOKEN}"},
            )
            assert legacy.status_code == 200, legacy.text
    assert checked == [("mdw_at_x", f"https://{HOST}/mcp", REAL, "ua-1")]
    assert counted == [(REAL, "ua-1")]


def test_a_malformed_trusted_list_is_skipped_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Review 2026-12-02: ``networks`` raised ValueError on a typo, at request time, so every MCP
    and OAuth request would answer 500. A bad entry is now skipped and logged; the good ones hold.
    Control: the ``except ValueError`` removed → red."""
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "10.1.0.0/16, 10.1.0.0/99")
    monkeypatch.setenv(origins.TUNNEL_PEERS_ENV, f"{TUNNEL}/32,not-a-net")
    assert origins.source_address(INGRESS, TUNNEL, REAL) == REAL
    monkeypatch.setenv(origins.TRUSTED_PROXIES_ENV, "garbage")
    assert origins.source_address(INGRESS, TUNNEL, REAL) == INGRESS
    assert "not an IP or CIDR" in caplog.text


def test_the_api_records_the_socket_peer_before_applying_forwarded_headers() -> None:
    """Wiring, read from the live app (review 2026-12-02): SocketPeerMiddleware is outermost and
    ProxyHeadersMiddleware (trusting every hop, as uvicorn did) sits directly inside it.
    Control: either line removed from ``create_app`` → red."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from src.core.socket_peer import SocketPeerMiddleware
    from src.main import fastapi_app

    stack = [m.cls for m in fastapi_app.user_middleware]
    assert stack[:2] == [SocketPeerMiddleware, ProxyHeadersMiddleware]
    assert fastapi_app.user_middleware[1].kwargs == {"trusted_hosts": "*"}
