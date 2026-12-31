"""The ``corrections`` howto topic (027 FR-027.27; FTDD 027 section 7): reachable through the LIVE
tool, naming both new tools and the corrected methods, and every tool it names is registered.

Negative control: drop ``"corrections"`` from the tool's ``topic`` literal (or from ``HOWTO``) and
``test_the_live_tool_serves_the_topic`` goes red.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from src.mcp_server.config import DEFAULT_CATEGORIES, MCPSettings
from src.mcp_server.server import build_server
from tests.support.mcp_harness import call_tool


def _server() -> Any:
    mcp, _ = build_server(MCPSettings(tool_categories=DEFAULT_CATEGORIES, auth_token="x" * 32))
    return mcp


def _call(mcp: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Through the live server's own argument validation (the topic literal included)."""
    result = call_tool(mcp, name, args)
    assert not result.is_error, result
    data: dict[str, Any] = json.loads("".join(block.text for block in result.content))
    return data


def test_the_live_tool_serves_the_topic() -> None:
    mcp = _server()
    listing = _call(mcp, "dataworks_howto", {})
    assert "corrections" in listing["topics"]
    text = _call(mcp, "dataworks_howto", {"topic": "corrections"})["text"]
    for tool in ("dataworks_list_math_fix_reruns", "dataworks_get_thresholds"):
        assert tool in text, tool
    # the corrected methods an agent meets in answers (FR-027.27)
    for term in (
        "ranking gate",
        "calibration_gate",
        "paired_rater",
        "too_few_rows",
        "plurality",
        "winning_share",
        "no_majority",
        "dawid_skene",
        "aggregation_method_refused",
        "Krippendorff",
        "model family",
        "exact",
        "recall_at_threshold",
        "dedup_minhash@1.1.0",
        "boilerplate",
        "n_min below 8",
    ):
        assert term in text, term


def test_every_tool_the_topic_names_is_registered() -> None:
    mcp = _server()
    live = {t.name for t in asyncio.run(mcp.list_tools())}
    text = _call(mcp, "dataworks_howto", {"topic": "corrections"})["text"]
    named = set(re.findall(r"dataworks_[a-z_]+", text))
    assert named, "the topic names no tool"
    assert named <= live, sorted(named - live)
