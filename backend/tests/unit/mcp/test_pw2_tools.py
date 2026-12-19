"""ENH-014 PW2's tools on the LIVE registry (FR-PW2.15, .20, .39, .40, .41, .42; BR-4).

Every test goes through ``build_server`` (the registry production serves) with only the network
replaced, so a deleted registration line turns these red. Payload and call count are asserted on
the wire; the ledger's ``EXPECTED_CALLS`` rows pin the same payload for the shared caller tests.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.mcp_server.config import MCPSettings
from src.mcp_server.health_gate import HealthGate
from src.mcp_server.server import AuditToolLogger, build_server
from tests.support.mcp_harness import tool_context
from tests.support.route_answers import answer_for_call

NEW_TOOLS = {
    "dataworks_unarchive_detector_set",
    "dataworks_dismiss_job",
    "dataworks_run_selftest",
    "dataworks_delete_reproduction_link",
}
RETIRED = {"dataworks_set_hf_token", "dataworks_set_endpoint_key", "dataworks_delete_setting"}


@pytest.fixture(autouse=True)
def _open_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unavailable(self: Any, *_: str) -> None:
        return None

    monkeypatch.setattr(HealthGate, "unavailable", unavailable)


def _server() -> tuple[Any, list[httpx.Request]]:
    mcp, client = build_server(MCPSettings(auth_token="x" * 32))
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json=answer_for_call(request.method, request.url.path))

    client._http = httpx.AsyncClient(  # noqa: SLF001 - the transport is the only stand-in
        base_url="http://backend/api/v1",
        transport=httpx.MockTransport(handler),
        headers={"X-Dataworks-Agent": client.identity},
    )
    return mcp, seen


def _call(mcp: Any, name: str, arguments: dict[str, Any]) -> Any:
    return asyncio.run(
        mcp._tool_manager.call_tool(name, arguments, tool_context(mcp))
    )  # noqa: SLF001


def _names(mcp: Any) -> set[str]:
    return {t.name for t in mcp._tool_manager.list_tools()}  # noqa: SLF001


def _body(request: httpx.Request) -> Any:
    return json.loads(request.content) if request.content else None


def test_the_new_tools_are_live_and_the_retired_ones_are_gone() -> None:
    mcp, _ = _server()
    names = _names(mcp)
    assert NEW_TOOLS <= names, NEW_TOOLS - names
    assert not RETIRED & names, RETIRED & names


def test_the_hub_tools_take_no_token() -> None:
    mcp, _ = _server()
    for tool in mcp._tool_manager.list_tools():  # noqa: SLF001
        if tool.name in {"dataworks_preview_hf_dataset", "dataworks_import_hf_dataset"}:
            assert "access_token" not in tool.parameters["properties"], tool.name


def test_unarchive_posts_once() -> None:
    mcp, seen = _server()
    _call(mcp, "dataworks_unarchive_detector_set", {"set_id": "dts_1"})
    assert [(r.method, r.url.path) for r in seen] == [
        ("POST", "/api/v1/detector-sets/dts_1/unarchive")
    ]


def test_dismiss_posts_once() -> None:
    mcp, seen = _server()
    _call(mcp, "dataworks_dismiss_job", {"job_id": "job_1"})
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/api/v1/jobs/job_1/dismiss")]


def test_dismiss_failed_posts_once_with_its_filters() -> None:
    mcp, seen = _server()
    _call(mcp, "dataworks_dismiss_failed_jobs", {"kind": "diversity_report"})
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/api/v1/jobs/failed/dismiss-all")]
    assert json.loads(seen[0].content) == {"kind": "diversity_report"}


def test_selftest_sends_only_the_two_capped_fields() -> None:
    mcp, seen = _server()
    _call(mcp, "dataworks_run_selftest", {"duration_seconds": 60, "rows": 10_000})
    assert len(seen) == 1
    assert (seen[0].method, seen[0].url.path) == ("POST", "/api/v1/jobs/selftest")
    assert _body(seen[0]) == {"duration_seconds": 60, "rows": 10_000}


@pytest.mark.parametrize(
    "arguments",
    [
        {"duration_seconds": 61},
        {"rows": 10_001},
        {"check_hf_token": True},
        {"required_model_id": "m"},
    ],
)
def test_selftest_refuses_beyond_its_caps_and_sends_nothing(arguments: dict[str, Any]) -> None:
    mcp, seen = _server()
    with pytest.raises(ToolError):
        _call(mcp, "dataworks_run_selftest", arguments)
    assert seen == []


def test_deleting_a_link_without_the_acknowledgement_sends_nothing() -> None:
    mcp, seen = _server()
    with pytest.raises(ToolError) as caught:
        _call(mcp, "dataworks_delete_reproduction_link", {"link_id": "rpl_1"})
    assert "acknowledgement_required" in str(caught.value)
    with pytest.raises(ToolError):
        _call(
            mcp,
            "dataworks_delete_reproduction_link",
            {"link_id": "rpl_1", "acknowledge_permanent": False},
        )
    assert seen == []


def test_deleting_a_link_with_the_acknowledgement_sends_it_once() -> None:
    mcp, seen = _server()
    _call(
        mcp,
        "dataworks_delete_reproduction_link",
        {"link_id": "rpl_1", "acknowledge_permanent": True},
    )
    assert len(seen) == 1
    assert (seen[0].method, seen[0].url.path) == ("DELETE", "/api/v1/reproduction-links/rpl_1")
    assert seen[0].url.params.get("acknowledge_permanent") in {"true", "True"}


def test_a_token_sent_to_any_tool_is_redacted_on_the_audit_line() -> None:
    """D1b: the digest must not depend on a token value an agent sends to a tool that refuses it."""
    one = AuditToolLogger.digest("dataworks_preview_hf_dataset", {"access_token": "hf_aaa"})
    two = AuditToolLogger.digest("dataworks_preview_hf_dataset", {"access_token": "hf_bbb"})
    assert one == two
