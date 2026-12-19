"""``dataworks_howto`` and the tool descriptions (FR-010.12, .20, .21; FTASKS 9.5)."""

from __future__ import annotations

import pytest

from src.mcp_server.context import GATED_TOOLS
from src.mcp_server.tools.core import HOWTO
from tests.support.mcp_harness import build_harness, call_tool
from tests.support.mcp_ledger import EXPECTED_CALLS


def _tools() -> dict[str, object]:
    mcp, _ = build_harness()
    return {t.name: t for t in mcp._tool_manager.list_tools()}  # noqa: SLF001


@pytest.mark.parametrize("topic", sorted(HOWTO))
def test_every_topic_resolves(topic: str) -> None:
    mcp, client = build_harness()
    result = call_tool(mcp, "dataworks_howto", {"topic": topic})
    assert "text" in str(result) and client.calls == []


def test_howto_names_only_real_tools() -> None:
    import re

    names = set(_tools())
    mentioned = {m for text in HOWTO.values() for m in re.findall(r"dataworks_[a-z_]+", text)}
    assert mentioned <= names, sorted(mentioned - names)


def test_every_tool_and_parameter_has_a_description() -> None:
    for name, tool in _tools().items():
        assert (tool.description or "").strip(), f"{name} has no description"
        for param, schema in tool.parameters.get("properties", {}).items():
            assert schema.get("description"), f"{name}.{param} has no description"


def test_every_gated_tool_says_it_waits_for_the_operator() -> None:
    tools = _tools()
    for name in GATED_TOOLS:
        text = tools[name].description or ""
        params = " ".join(
            str(s.get("description", "")) for s in tools[name].parameters["properties"].values()
        )
        assert "approval" in (text + params).lower(), name


def test_no_tool_changes_the_allowlist_and_level_tools_only_ask() -> None:
    """P-09: agents read the allowlist and never change it. As amended 2026-11-07 (ENH-006 G30),
    an agent may ASK for a warning-level change: every tool reaching a level write is gated
    ``warning_level_write`` and named as a request."""
    import re

    # Word-anchored: feature 004's read tool dataworks_get_dataSET_WARNING_level is a read.
    write = re.compile(r"(^|_)(allowlist_add|revoke|set_warning|set_shortcut|clear_warning)")
    for name in _tools():
        assert not write.search(name), name
    level_writes = {
        name
        for name, method_path in EXPECTED_CALLS.items()
        if method_path[0] in ("PUT", "DELETE") and method_path[1].endswith("shortcut-level")
    }
    assert level_writes == {
        "dataworks_request_warning_level",
        "dataworks_request_warning_level_clear",
        "dataworks_request_global_warning_level",
    }
    for name in level_writes:
        assert GATED_TOOLS[name] == "warning_level_write", name


def test_the_family_alias_tools_only_ask() -> None:
    """TD-027-1: every tool reaching a model-family alias write is gated ``family_alias_write``
    (the contract's gated column and the pending answer read this map)."""
    alias_writes = {
        name
        for name, method_path in EXPECTED_CALLS.items()
        if method_path[0] in ("PUT", "DELETE") and "/settings/model-families" in method_path[1]
    }
    assert alias_writes == {
        "dataworks_request_model_family_alias",
        "dataworks_request_model_family_alias_clear",
    }
    for name in alias_writes:
        assert GATED_TOOLS[name] == "family_alias_write", name


def test_the_howto_names_every_approval_action_and_counts_them() -> None:
    """ENH-008 A7: the howto once said "Nine actions" over a registry of ten. Its list is pinned
    equal to the live registry of what an AGENT's call may wait for, and the count in its text is
    that list's length. ENH-015: a server-filed action (``mcp_client_connect``, filed by the
    authorize page) is in the registry but never an agent's wait, so it is not in the howto."""
    from src.core.agent_origin import AGENT_GATED_ACTIONS, APPROVAL_ACTIONS, SERVER_FILED_ACTIONS
    from src.mcp_server.tools.core import HOWTO_APPROVAL_ACTIONS, _count_word

    assert SERVER_FILED_ACTIONS == {"mcp_client_connect"}
    assert set(AGENT_GATED_ACTIONS) == set(APPROVAL_ACTIONS) - SERVER_FILED_ACTIONS
    names = [name for name, _ in HOWTO_APPROVAL_ACTIONS]
    assert len(names) == len(set(names))
    assert set(names) == set(AGENT_GATED_ACTIONS)
    text = HOWTO["approvals"]
    assert text.startswith(f"{_count_word(len(AGENT_GATED_ACTIONS))} actions wait"), text
    for name in AGENT_GATED_ACTIONS:
        assert name in text, name
    assert "mcp_client_connect" not in text
    assert "Fourteen actions" in text  # TD-027-1 added family_alias_write
