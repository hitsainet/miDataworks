"""The origin table, the Ingress paths and the MCP pod's wiring (ENH-015 FR-1, FR-2, FR-18; P0 §4;
operator decisions ENH015-O1 and the tunnel Host, 2026-12-01).

- **The tunnel Host, both directions:** a request arriving as ``mcp-dataworks.hitsai.net`` (the
  public name kept) and one arriving as ``k8s-mcp-dataworks.hitsai.local`` (the name the tunnel
  rewrites it to) both name ``https://mcp-dataworks.hitsai.net``, in the production MCP app's 401
  and PRM and in the backend's metadata, read from the DEPLOYED manifests' table.
- **ENH015-O1:** the plain-http LAN names are not origins: no OAuth discovery there, the static
  token still works.
- **Wiring:** the production MCP app carries ``McpAuthMiddleware`` with its backend (control: the
  middleware line removed → every 401 test red), and the OAuth Ingress routes exactly the
  contract's backend paths on exactly the origin's Hosts, never ``/internal``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from src.mcp_server import origins

ROOT = Path(__file__).resolve().parents[4]
MCP_MANIFEST = ROOT / "k8s/base/mcp.yaml"
BACKEND_MANIFEST = ROOT / "k8s/base/backend.yaml"
CONTRACT = json.loads(
    (ROOT / "docs/schemas/mistudio-mcp-client-approval-v1.json").read_text(encoding="utf-8")
)
PUBLIC = "https://mcp-dataworks.hitsai.net"
TOKEN = "legacy-token-for-tests-0123456789abcdef"
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _docs(path: Path) -> list[dict[str, Any]]:
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _env(path: Path, deployment: str, container: str) -> dict[str, Any]:
    (dep,) = [
        d for d in _docs(path) if d["kind"] == "Deployment" and d["metadata"]["name"] == deployment
    ]
    (box,) = [c for c in dep["spec"]["template"]["spec"]["containers"] if c["name"] == container]
    return {e["name"]: e for e in box.get("env", [])}


def deployed_table() -> str:
    value = _env(MCP_MANIFEST, "midataworks-mcp", "mcp-server")["MCP_OAUTH_ORIGINS"]["value"]
    assert isinstance(value, str)
    return value


def test_the_mcp_pod_and_the_backend_read_the_same_table() -> None:
    pod = _env(MCP_MANIFEST, "midataworks-mcp", "mcp-server")
    api = _env(BACKEND_MANIFEST, "midataworks-backend", "api")
    assert pod["MCP_OAUTH_ORIGINS"]["value"] == api["MCP_OAUTH_ORIGINS"]["value"]
    # The pod's token-check calls carry the backend's internal secret, from the one Secret key.
    assert pod["INTERNAL_API_SECRET"]["valueFrom"] == api["INTERNAL_API_SECRET"]["valueFrom"]


def test_the_tunnel_host_maps_to_the_public_origin_from_both_directions() -> None:
    table = origins.parse(deployed_table())
    public = origins.for_host("mcp-dataworks.hitsai.net", table)
    tunnel = origins.for_host("k8s-mcp-dataworks.hitsai.local", table)
    assert public is not None and tunnel is not None
    assert public == tunnel and public.url == PUBLIC
    assert public.resource == PUBLIC + "/mcp"
    assert public.prm_url == PUBLIC + "/.well-known/oauth-protected-resource/mcp"
    assert origins.origins(table) == [public]


@pytest.mark.parametrize(
    "host", ["mcp-dataworks.hitsai.local", "k8s-midataworks.hitsai.local", "midataworks.hitsai.net"]
)
def test_the_plain_http_lan_names_are_not_origins(host: str) -> None:
    """ENH015-O1: LAN clients use the public https name; the http LAN names keep the token."""
    assert origins.for_host(host, origins.parse(deployed_table())) is None


@pytest.mark.parametrize(
    "bad",
    [
        "http://mcp-dataworks.hitsai.local=mcp-dataworks.hitsai.local",
        "https://mcp-dataworks.hitsai.net/mcp=mcp-dataworks.hitsai.net",
        "https://mcp-dataworks.hitsai.net",
        "https://a.example=h.example;https://b.example=h.example",
    ],
)
def test_a_bad_table_is_refused(bad: str) -> None:
    with pytest.raises(origins.OriginConfigError):
        origins.parse(bad)


def test_a_plain_http_origin_refuses_the_mcp_start(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_server

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", "http://mcp-dataworks.hitsai.local=x.local")
    with pytest.raises(SystemExit, match="plain http"):
        build_server(MCPSettings(auth_token=TOKEN))


def test_a_table_without_the_internal_secret_refuses_the_mcp_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_server

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    monkeypatch.setenv("INTERNAL_API_SECRET", "")
    with pytest.raises(SystemExit, match="INTERNAL_API_SECRET"):
        build_server(MCPSettings(auth_token=TOKEN))


def test_loopback_http_origins_are_allowed_for_tests() -> None:
    table = origins.parse("http://127.0.0.1:8765=127.0.0.1:8765")
    origin = origins.for_host("127.0.0.1:8765", table)
    assert origin is not None and origin.url == "http://127.0.0.1:8765"


async def _production_app(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The app ``__main__`` serves, with the deployed table."""
    from src.mcp_server import __main__ as entry

    captured: dict[str, Any] = {}

    def fake_run(app: Any, **_kwargs: Any) -> None:
        captured["app"] = app

    monkeypatch.setenv("MCP_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    monkeypatch.setattr("uvicorn.run", fake_run)
    monkeypatch.setattr(entry.asyncio, "run", lambda coro: coro.close())
    assert entry.main([]) == 0
    return captured["app"]


@pytest.mark.parametrize("host", ["mcp-dataworks.hitsai.net", "k8s-mcp-dataworks.hitsai.local"])
async def test_the_production_mcp_app_names_the_public_origin_on_both_hosts(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    app = await _production_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client:
            anonymous = await client.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS)
            assert anonymous.status_code == 401
            prm = f"{PUBLIC}/.well-known/oauth-protected-resource/mcp"
            assert anonymous.headers["www-authenticate"] == (
                CONTRACT["www_authenticate"]["no_credential"].replace("{prm_url}", prm)
            )
            for path in (
                "/.well-known/oauth-protected-resource/mcp",
                "/.well-known/oauth-protected-resource",
            ):
                document = (await client.get(path)).json()
                assert document["resource"] == PUBLIC + "/mcp"
                assert document["authorization_servers"] == [PUBLIC]
            legacy = await client.post(
                "/mcp", json=LIST_TOOLS, headers={**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}"}
            )
            assert legacy.status_code == 200, legacy.text


@pytest.mark.parametrize("host", ["mcp-dataworks.hitsai.local", "k8s-midataworks.hitsai.local"])
async def test_a_lan_host_answers_realm_and_keeps_the_static_token(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    app = await _production_app(monkeypatch)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client:
            anonymous = await client.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS)
            assert anonymous.status_code == 401
            assert anonymous.headers["www-authenticate"] == 'Bearer realm="midataworks"'
            assert (
                await client.get("/.well-known/oauth-protected-resource/mcp")
            ).status_code == 404
            ok = await client.post(
                "/mcp", json=LIST_TOOLS, headers={**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}"}
            )
            assert ok.status_code == 200


@pytest.mark.parametrize("host", ["mcp-dataworks.hitsai.net", "k8s-mcp-dataworks.hitsai.local"])
async def test_the_backend_metadata_names_the_public_issuer_on_both_hosts(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    from src.main import fastapi_app

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client:
        body = (await client.get("/.well-known/oauth-authorization-server")).json()
    assert body["issuer"] == PUBLIC
    assert body["token_endpoint"] == PUBLIC + "/token"
    assert body["authorization_response_iss_parameter_supported"] is True


async def test_the_backend_metadata_is_not_served_on_a_lan_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.main import fastapi_app

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://mcp-dataworks.hitsai.local"
    ) as client:
        assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 404


def test_the_production_mcp_app_carries_the_auth_middleware_with_its_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wiring, read from the live app: McpAuthMiddleware, holding the BackendAuth build_server made."""
    from src.mcp_server.auth import BackendAuth, McpAuthMiddleware
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_http_app, build_server

    monkeypatch.setenv("MCP_OAUTH_ORIGINS", deployed_table())
    mcp, _ = build_server(MCPSettings(auth_token=TOKEN))
    app = build_http_app(mcp, MCPSettings(auth_token=TOKEN))
    found = [m for m in app.user_middleware if m.cls is McpAuthMiddleware]
    assert len(found) == 1
    backend = found[0].kwargs["backend"]
    assert isinstance(backend, BackendAuth) and backend is mcp.backend_auth  # type: ignore[attr-defined]


def _oauth_ingress() -> dict[str, Any]:
    (ing,) = [
        d
        for d in _docs(MCP_MANIFEST)
        if d["kind"] == "Ingress" and d["metadata"]["name"] == "midataworks-mcp-oauth-ingress"
    ]
    return ing


def test_the_oauth_paths_go_to_the_backend_on_the_origins_hosts_only() -> None:
    paths = CONTRACT["constants"]["paths"]
    served = CONTRACT["constants"]["served_by"]
    backend_paths = {paths[k] for k, v in served.items() if v == "backend"}
    rules = _oauth_ingress()["spec"]["rules"]
    table = origins.parse(deployed_table())
    assert {r["host"] for r in rules} == set(table)
    for rule in rules:
        routed = {p["path"]: p for p in rule["http"]["paths"]}
        # /authorize is a Prefix: it carries /authorize/status and /authorize/continue.
        expected = {p for p in backend_paths if not p.startswith("/authorize/")}
        assert set(routed) == expected, rule["host"]
        assert routed["/authorize"]["pathType"] == "Prefix"
        for path, entry in routed.items():
            service = entry["backend"]["service"]
            assert (service["name"], service["port"]["number"]) == ("midataworks-backend", 8000)
            assert not path.startswith("/internal")


def test_no_ingress_routes_the_token_check() -> None:
    for path in (MCP_MANIFEST, ROOT / "k8s/base/ingress.yaml"):
        for doc in _docs(path):
            if doc["kind"] != "Ingress":
                continue
            for rule in doc["spec"]["rules"]:
                for entry in rule["http"]["paths"]:
                    if entry["path"].startswith("/internal"):
                        # The UI Ingress routes /internal to a Service with no pods (ADR-008).
                        assert entry["backend"]["service"]["name"] == "midataworks-denied"
