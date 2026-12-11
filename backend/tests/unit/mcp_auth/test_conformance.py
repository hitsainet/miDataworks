"""The suite's 41 conformance cases (``mistudio-mcp-client-approval-cases-v1.json``), run against
miDataworks' real routes and stores through ``conformance.Harness`` (ENH-015 BR-14).

Each case runs on a clean database, the production MCP assembly (``build_server`` +
``build_http_app``) and the backend app, with the origin table of two test origins. The MCP pod's
calls to the backend go to the backend app in process, exactly as they go over the cluster network.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from tests.unit.mcp_auth import conformance as cf


@pytest.fixture
async def harness(
    clean_db: None,
    data_dir: Any,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> AsyncIterator[cf.Harness]:
    import logging

    from src.core import clock
    from src.core.database import dispose_engines
    from src.main import fastapi_app
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_http_app, build_server
    from src.services import approval_service

    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("MCP_OAUTH_ORIGINS", cf.ORIGIN_TABLE)
    monkeypatch.setenv("MCP_AUTH_TOKEN", cf.LEGACY_TOKEN)
    monkeypatch.setenv("DATAWORKS_API_URL", "http://backend.internal:8000")
    settings = MCPSettings()
    assert settings.internal_token, "INTERNAL_API_SECRET must be set for the harness"
    mcp, _client = build_server(settings)
    backend_auth = mcp.backend_auth  # type: ignore[attr-defined]
    backend_auth._http = httpx.AsyncClient(  # noqa: SLF001 - point the pod at the app in process
        transport=httpx.ASGITransport(app=fastapi_app),
        base_url="http://backend.internal:8000",
        timeout=5.0,
    )
    app = build_http_app(mcp, settings)
    h = cf.Harness(fastapi_app, app, mcp, caplog)
    monkeypatch.setattr(clock, "utc_now", h.clock)
    monkeypatch.setattr(approval_service, "utc_now", h.clock)
    yield h
    await mcp.close_backend_clients()  # type: ignore[attr-defined]
    await dispose_engines()


@pytest.mark.parametrize("case_id", cf.case_ids())
async def test_conformance_case(harness: cf.Harness, case_id: str) -> None:
    # The MCP app's lifespan (its session manager) is entered in the test's own task: anyio
    # refuses a cancel scope left in another task, which is what a fixture's teardown would do.
    app = harness.mcp_app
    async with app.router.lifespan_context(app):
        await harness.run(cf.case(case_id)["steps"])


def test_every_case_is_run() -> None:
    """41 cases at revision 1; a vendored file with fewer would make this suite see less."""
    assert len(cf.case_ids()) == 41
    assert len(set(cf.case_ids())) == 41
