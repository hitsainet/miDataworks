"""ENH-011 DW-2: the wiring is in the LIVE registries, not only in its modules.

- the label-run preflight registry holds the marked-data check (``check_endpoint_locality``),
  reached through ``run_checks``'s own import of the registrations module (C8 removes that line);
- ``LOCAL_ENDPOINT_HOSTS`` is a runtime key on the existing settings path, so an agent widening it
  waits for ``config_write`` (it is not operator-only, and it is not restart-only);
- the entry points the refusal names, the route's ``entry`` and the MCP tool's ``entry`` are one
  set, so a refusal's ``next.args`` can always be filed as they are.
"""

from __future__ import annotations

import typing

import pytest

from src.core.runtime_settings import NEVER_WRITABLE, RESTART_KEYS, RUNTIME_KEYS
from src.schemas.endpoint_overrides import OverrideEntry, OverrideRole
from src.services.endpoint_data_guard import ENTRIES


def test_the_preflight_registry_holds_the_check_after_run_checks_imports_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``run_checks`` imports the registrations module, which is the ONLY importer of
    ``endpoint_preflight`` (nothing else in ``src`` imports it), so the check is in the live list
    exactly when the registration line is."""
    import ast
    from pathlib import Path

    from src.services import label_run_preflight

    seen: list[str] = []
    monkeypatch.setattr(
        label_run_preflight, "PREFLIGHT_CHECKS", label_run_preflight.PREFLIGHT_CHECKS
    )
    try:
        label_run_preflight.run_checks(None)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - the real checks need a real context; only the list matters
        pass
    seen = [getattr(c, "__name__", "") for c in label_run_preflight.PREFLIGHT_CHECKS]
    assert seen.count("check_endpoint_locality") == 1, seen
    src = Path(__file__).resolve().parents[3] / "src"
    importers = [
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if "endpoint_preflight" in p.read_text(encoding="utf-8")
        and p.name not in ("endpoint_preflight.py",)
        and any(
            isinstance(n, ast.Constant)
            and n.value == "src.services.endpoint_preflight"
            or isinstance(n, ast.ImportFrom)
            and (n.module or "").endswith("endpoint_preflight")
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
        )
    ]
    assert importers == ["services/label_run_preflight_registrations.py"], importers


def test_local_endpoint_hosts_is_a_runtime_key_an_agent_must_ask_for() -> None:
    spec = RUNTIME_KEYS["local_endpoint_hosts"]
    assert spec.agent_forbidden is False  # an agent may ask; config_write makes it wait
    assert "local_endpoint_hosts" not in RESTART_KEYS
    assert "local_endpoint_hosts" not in NEVER_WRITABLE


def test_the_entry_points_agree_everywhere() -> None:
    from tests.support.mcp_harness import build_harness

    assert set(typing.get_args(OverrideEntry)) == set(ENTRIES)
    mcp, _ = build_harness()
    tools = {t.name: t for t in mcp._tool_manager.list_tools()}  # noqa: SLF001
    schema = tools["dataworks_request_endpoint_override"].parameters
    assert set(schema["properties"]["entry"]["enum"]) == set(ENTRIES)
    assert set(schema["properties"]["role"]["enum"]) == set(typing.get_args(OverrideRole))
