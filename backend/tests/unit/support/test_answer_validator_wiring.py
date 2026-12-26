"""The answer validator is wired and it fires (023 FR-023.12; FTASKS 2.3, 2.4, 2.5).

- It is registered as a plugin by the root conftest, in the LIVE session.
- Every FastAPI app is wrapped: ``src.main.fastapi_app``, a fresh ``create_app()``, a bare
  ``FastAPI()``. The files that build an app or a transport are a recorded census, so a new one is
  looked at; the class-level hook is what covers them, not the census.
- It fires: an inner pytest run in which one real route answers off its contract fails, naming the
  route, the key and the model; the same run with a conforming answer passes, and so does the
  off-contract run without the plugin (so the red is the validator's).
- Its strict form refuses an undeclared key that the published form accepts.
- There is no switch: strict is the only mode (FTASKS 8.2).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi import FastAPI

from tests.support import answer_validator

BACKEND = Path(__file__).resolve().parents[3]
TESTS = BACKEND / "tests"
PLUGIN = "tests.support.answer_validator"

#: FTASKS 2.3: every test file that builds an app or an ASGI transport, and what it builds. A
#: FastAPI app is wrapped by the class-level hook however it is built; the MCP server's own
#: Starlette apps answer MCP, not the backend's routes, so the contract does not describe them.
APP_BUILDERS: dict[str, str] = {
    "unit/mcp_auth/conformance.py": "src.main.fastapi_app and the production MCP app (ENH-015 cases)",
    "unit/mcp_auth/test_conformance.py": "src.main.fastapi_app behind the MCP pod's backend client",
    "unit/mcp_auth/test_origins_and_wiring.py": "src.main.fastapi_app (the AS metadata per Host)",
    "unit/mcp_auth/test_followups_2026_12_02.py": "the production MCP app (its auth wiring)",
    "conftest.py": "the shared `client` fixture: src.main.fastapi_app",
    "integration/test_approval_object.py": "a FastAPI() with a test router (its own routes skipped)",
    "integration/test_approvals.py": "a FastAPI() with a test router (its own routes skipped)",
    "integration/test_approval_when.py": "create_app() and src.main.fastapi_app (OpenAPI only)",
    "integration/test_mcp_upload_limit.py": "src.main.fastapi_app",
    "performance/bench_003.py": "src.main.fastapi_app",
    "performance/bench_006.py": "src.main.fastapi_app",
    "support/answer_validator.py": "the validator itself (it wraps every FastAPI app)",
    "support/mcp_live.py": "src.main.fastapi_app behind the MCP client",
    "unit/contract/test_answers_contract_coverage.py": "create_app() (OpenAPI only)",
    "unit/contract/test_contract_tools.py": "FastAPI() with test routers (OpenAPI only)",
    "unit/contract/test_answers_media_and_errors.py": "a FastAPI() with test routes (refusals)",
    "unit/contract/test_answers_gate.py": "create_app() twice (OpenAPI only)",
    "unit/contract/test_answers_serializer_bytes.py": "a FastAPI() with a test route (bytes)",
    "unit/mcp/test_auth.py": "the MCP server's Starlette app (not a backend answer)",
    "unit/mcp/test_health_route.py": "the MCP server's Starlette app (not a backend answer)",
    "unit/mcp/test_http_transport.py": "the MCP server's Starlette app (not a backend answer)",
    "unit/rules/test_operator_conformance_routes.py": "src.main.fastapi_app",
    "unit/rules/test_validator_routes.py": "src.main.fastapi_app",
    "unit/support/test_answer_validator_wiring.py": "create_app() and FastAPI() (this test)",
    "unit/test_enums_single_source.py": "src.main.fastapi_app",
    "unit/test_errors.py": "a FastAPI() with test routes (its own routes skipped)",
    "unit/test_internal_route_not_exposed.py": "src.main.fastapi_app",
    "unit/test_reachability.py": "src.main.fastapi_app (route table and OpenAPI)",
}
_BUILDS = re.compile(r"ASGITransport|TestClient\(|create_app\(|FastAPI\(")


def test_the_plugin_is_registered_by_the_root_conftest(request: pytest.FixtureRequest) -> None:
    manager = request.config.pluginmanager
    assert manager.get_plugin(PLUGIN) is answer_validator, "the validator is not a live plugin"
    conftest = next(
        plugin
        for plugin in manager.get_plugins()
        if Path(getattr(plugin, "__file__", "") or "").resolve() == TESTS / "conftest.py"
    )
    assert PLUGIN in getattr(conftest, "pytest_plugins", ())
    assert answer_validator.installed()


def test_every_fastapi_app_is_wrapped() -> None:
    from src.main import create_app, fastapi_app

    for app in (fastapi_app, create_app(), FastAPI()):
        assert isinstance(app, FastAPI), "the app object must stay a FastAPI"
        assert isinstance(app.build_middleware_stack(), answer_validator.ValidatingASGI)


def test_the_app_building_files_are_the_recorded_ones() -> None:
    found = {
        str(path.relative_to(TESTS))
        for path in TESTS.rglob("*.py")
        if _BUILDS.search(path.read_text(encoding="utf-8"))
    }
    assert found == set(APP_BUILDERS), (
        f"new: {sorted(found - set(APP_BUILDERS))}; gone: {sorted(set(APP_BUILDERS) - found)}. "
        "Record what each builds; a FastAPI app is wrapped by the plugin's hook."
    )


_VALID_JOB: dict[str, Any] = {
    "id": "j1",
    "kind": "import",
    "status": "completed",
    "progress": 1.0,
    "message": None,
    "params": {},
    "result": None,
    "error": None,
    "started_by": "operator",
    "started_by_origin": "ui",
    "required_model_id": None,
    "queue_reason": None,
    "heartbeat_at": None,
    "cancel_requested_at": None,
    "started_at": None,
    "completed_at": None,
    "dismissed_at": None,
    "created_at": "2026-11-25T00:00:00+00:00",
    "room": "dataworks/import/j1",
}

_INNER = """
import asyncio

import httpx
from fastapi.responses import JSONResponse
from fastapi.routing import iter_route_contexts

from tests.support import answer_validator


def test_one_real_route_answers():
    from src.main import create_app

    app = create_app()
    ctx = next(
        c for c in iter_route_contexts(app.routes)
        if c.path_format == "/api/v1/jobs/{{job_id}}" and "GET" in (c.methods or ())
    )
    ctx._effective_route.app = JSONResponse({body})

    async def call():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            return await http.get("/api/v1/jobs/j1")

    assert asyncio.run(call()).status_code == 200
"""


def _inner_run(
    tmp_path: Path, body: dict[str, Any], with_plugin: bool
) -> subprocess.CompletedProcess[str]:
    test = tmp_path / "test_inner.py"
    test.write_text(textwrap.dedent(_INNER.format(body=repr(body))), encoding="utf-8")
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist"]
    if with_plugin:
        args += ["-p", PLUGIN]
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    env.pop("PYTEST_XDIST_WORKER", None)
    return subprocess.run(
        [*args, str(test)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_an_answer_off_its_contract_fails_the_test_that_produced_it(tmp_path: Path) -> None:
    off = {**_VALID_JOB, "unexpected": True}
    red = _inner_run(tmp_path, off, with_plugin=True)
    assert red.returncode != 0, red.stdout[-3000:]
    assert "GET /api/v1/jobs/{job_id} answered 200 off its contract" in red.stdout, red.stdout
    assert "undeclared key 'unexpected' (model JobOut)" in red.stdout, red.stdout


def test_a_conforming_answer_passes_and_without_the_plugin_nothing_checks(tmp_path: Path) -> None:
    green = _inner_run(tmp_path, _VALID_JOB, with_plugin=True)
    assert green.returncode == 0, green.stdout[-3000:]
    unchecked = _inner_run(tmp_path, {**_VALID_JOB, "unexpected": True}, with_plugin=False)
    assert unchecked.returncode == 0, unchecked.stdout[-3000:]


def test_the_strict_form_refuses_an_undeclared_key_the_published_form_accepts() -> None:
    check = answer_validator.answer_check()
    key = "GET /api/v1/jobs/{job_id}"
    assert check.check(key, 200, _VALID_JOB) == []
    failures = check.check(key, 200, {**_VALID_JOB, "unexpected": True})
    assert [f.message for f in failures] == ["undeclared key 'unexpected' (model JobOut)"]
    published = check.contract
    schema = {"$ref": "#/responses/" + key.replace("/", "~1") + "/200", **published}
    jsonschema.Draft202012Validator(schema).validate({**_VALID_JOB, "unexpected": True})


def test_a_missing_field_a_wrong_type_and_an_undeclared_status_are_named() -> None:
    check = answer_validator.answer_check()
    key = "GET /api/v1/jobs/{job_id}"
    missing = {k: v for k, v in _VALID_JOB.items() if k != "room"}
    assert ["'room' is a required property"] == [f.message for f in check.check(key, 200, missing)]
    wrong = check.check(key, 200, {**_VALID_JOB, "progress": "all"})
    assert [f.json_path for f in wrong] == ["progress"]
    assert "status 202 is not declared" in check.check(key, 202, _VALID_JOB)[0].message
    assert "a JSON answer from a route absent" in check.check("GET /nowhere", 200, {})[0].message
    empty_204 = "DELETE /api/v1/reproduction-links/{link_id}"
    assert check.check(empty_204, 204, None) == [], "a 204's empty answer has no body to check"
    assert "a route excluded" in check.check(empty_204, 204, {"x": 1})[0].message


def test_the_check_reads_the_committed_contract() -> None:
    from src.schemas.answers_contract import CONTRACT_PATH

    committed = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert answer_validator.answer_check().contract == committed


def test_no_switch_turns_the_validator_off() -> None:
    """FR-023.6: strict is the only mode. No module attribute, environment value or marker in
    ``tests/`` or ``src/`` turns the check off: the plugin has no such attribute, and no file names
    one."""
    assert not [
        n for n in vars(answer_validator) if n.upper() in ("REPORT_ONLY", "STRICT", "ENABLED")
    ]
    pattern = re.compile(
        r"REPORT_ONLY|DW_ANSWER_(?!REPORT_DIR)\w+|answer_validator\.(?:REPORT|STRICT)"
    )
    hits = [
        str(path.relative_to(BACKEND))
        for root in (TESTS, BACKEND / "src")
        for path in root.rglob("*.py")
        if path.resolve() != Path(__file__).resolve()
        and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert hits == [], hits


def test_a_served_secret_is_named() -> None:
    """FTASKS 4.12: a planted secret in an approval row, and a planted ``secret_payload``."""
    from src.main import fastapi_app  # noqa: F401  (registers every gate; R3-5: alone, none is)

    leaked = {"id": "a1", "action": "secret_write", "payload": {"body": {"value": "hunter2"}}}
    names = {
        f.json_path for f in answer_validator.secret_leaks("GET /api/v1/approvals", 200, leaked)
    }
    assert names == {"payload.body.value"}
    clean = {
        "id": "a1",
        "action": "secret_write",
        "payload": {"body": {"value": "hmac-sha256:" + "0" * 64}},
    }
    assert answer_validator.secret_leaks("GET /api/v1/approvals", 200, clean) == []
    planted = {"items": [{"secret_payload": "c2VjcmV0"}]}
    assert answer_validator.secret_leaks("GET /x", 200, planted)[0].message == (
        "an answer carries secret_payload"
    )


def test_every_gate_with_secret_fields_is_seen() -> None:
    from src.main import fastapi_app  # noqa: F401  (registers every gate)

    paths = answer_validator._secret_paths()
    assert {"secret_write"} <= set(paths)
    assert all(paths.values())


# -- round 1 (F2 to F4): each of the validator's other checks is wired to a red --------------------

_INNER_ANY = """
import asyncio

import httpx
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.routing import iter_route_contexts


def test_one_real_route_answers():
    from src.main import create_app

    app = create_app()
    ctx = next(
        c for c in iter_route_contexts(app.routes)
        if c.path_format == {template!r} and "GET" in (c.methods or ())
    )
    ctx._effective_route.app = {response}

    async def call():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            return await http.get({path!r})

    asyncio.run(call())
"""


def _inner_any(
    tmp_path: Path, template: str, path: str, response: str
) -> subprocess.CompletedProcess[str]:
    test = tmp_path / "test_inner_any.py"
    test.write_text(
        textwrap.dedent(_INNER_ANY.format(template=template, path=path, response=response)),
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    env.pop("PYTEST_XDIST_WORKER", None)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:xdist",
            "-p",
            PLUGIN,
            str(test),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_a_refusal_off_the_error_envelope_fails_its_test(tmp_path: Path) -> None:
    run = _inner_any(
        tmp_path,
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/j1",
        'JSONResponse({"detail": "x"}, status_code=409)',
    )
    assert run.returncode != 0, run.stdout[-2000:]
    assert (
        "answered 409 off its contract" in run.stdout and "error envelope" in run.stdout
    ), run.stdout


def test_a_non_json_answer_from_a_json_route_fails_its_test(tmp_path: Path) -> None:
    run = _inner_any(tmp_path, "/api/v1/jobs/{job_id}", "/api/v1/jobs/j1", 'PlainTextResponse("x")')
    assert run.returncode != 0, run.stdout[-2000:]
    assert "a text/plain answer from a JSON route" in run.stdout, run.stdout


def test_a_served_secret_fails_its_test(tmp_path: Path) -> None:
    row = {"action": "secret_write", "payload": {"body": {"value": "hunter2"}}}
    run = _inner_any(
        tmp_path,
        "/api/v1/approvals/{approval_id}",
        "/api/v1/approvals/a1",
        f"JSONResponse({row!r})",
    )
    assert run.returncode != 0, run.stdout[-2000:]
    assert (
        "payload.body.value" in run.stdout and "a secret field is served" in run.stdout
    ), run.stdout


def test_a_204_is_held_to_its_declaration() -> None:
    check = answer_validator.answer_check()
    assert check.check_no_body("DELETE /api/v1/reproduction-links/{link_id}") == []
    assert check.check_no_body("DELETE /api/v1/settings/{key}") == []
    assert check.check_no_body("GET /api/v1/jobs/{job_id}")


def test_an_undeclared_204_fails_its_test(tmp_path: Path) -> None:
    """Round 3 (R3-2): the 204 check through the middleware, not only ``check_no_body``."""
    run = _inner_any(
        tmp_path,
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/j1",
        "PlainTextResponse(None, status_code=204)",
    )
    assert run.returncode != 0, run.stdout[-2000:]
    assert "status 204 (no body) is not declared" in run.stdout, run.stdout[-3000:]


def test_only_the_in_cluster_emit_route_is_outside_the_contract() -> None:
    """Train D1 review (T1): the validator leaves out routes the app keeps out of its OpenAPI
    document, and that is exactly the in-cluster emit route; its 204 reaches no check, while a
    schema'd route's undeclared 204 still fails (R3-2, above)."""
    answer_validator.endpoint_keys()
    assert answer_validator._STATE["hidden"] == {
        "src.api.internal.internal_emit",
        # ENH-015: the MCP pod's token check and old-token counts, in cluster like the emit route.
        "src.api.internal.mcp_auth_introspect",
        "src.api.internal.mcp_auth_legacy",
        "src.api.internal.mcp_auth_legacy_uses",
        # ENH-015: the authorization server on the MCP hosts. Its answers are the suite contract's
        # (mistudio-mcp-client-approval-v1.json), checked case by case by test_conformance.py.
        "src.api.mcp_oauth.authorization_server_metadata",
        "src.api.mcp_oauth.authorize",
        "src.api.mcp_oauth.authorize_continue",
        "src.api.mcp_oauth.authorize_status",
        "src.api.mcp_oauth.register",
        "src.api.mcp_oauth.revoke",
        "src.api.mcp_oauth.token",
    }

    class _Route:
        path_format = "/internal/ws/emit"

    from src.api import internal

    route = _Route()
    route.endpoint = internal.internal_emit  # type: ignore[attr-defined]
    assert answer_validator.route_key("POST", route) is None
