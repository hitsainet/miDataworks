"""MCP output schemas, generated from the answer contract (023 FR-023.14 to .18; 022 FR-022.21 to .24).

- The committed ``output_schemas.json`` is what the generator writes from the contract; every live
  tool has a schema and ``untyped`` is empty (BR-DS07).
- Each tool's schema is ``anyOf`` [its route's answers as the contract publishes them, the pending
  approval, ``unavailable``]; the answer branches are the contract entry's, after the transform.
- A pending body, an ``unavailable`` body and any legacy ``next`` (a string, an object or a list)
  validate against every schema, and no branch declares ``next``.
- A real answer (``tests/support/route_answers.py``), structured as the tool would, validates; the
  same answer without one required field does not.
- Every tool is a plain route call (AST) or has a hand schema (FR-023.16).
- No generated ``title`` and no ``description`` (ENH014-PW2-D3D4-CEIL) is left in a tool schema,
  and ``tools/list`` stays under its ceiling (ENH016-TOOLS-CEILING, 1 GB; was DT10's).
- Through the production build, a schema'd tool answers ``structuredContent`` with its text block
  unchanged; a non-dict value is ``{"result": value}``.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import pytest
from mcp.server.mcpserver.utilities.func_metadata import _convert_to_content
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

from scripts.generate_output_schemas import SCHEMAS_PATH, document_text
from src.mcp_server.config import MCPSettings
from src.mcp_server.health_gate import HealthGate
from src.mcp_server.server import as_one_block, build_server, load_output_schemas, shaped
from tests.support.route_answers import HAND_ROUTES, tool_answer, tool_routes

# OFFLINE `$ref` RESOLUTION. Answers reference published schemas by their absolute `$id`
# (https://raw.githubusercontent.com/hitsainet/miDataworks/main/docs/schemas/...). Without a
# registry jsonschema FETCHED them over the network, so CI went red on a GitHub 503
# ("Backend.max_conn reached", 2026-12-26) and every run tested main's published copy, not
# this tree's. Every `$id` resolves to this checkout's docs/schemas; anything else refuses.
_SCHEMA_DIR = Path(__file__).resolve().parents[4] / "docs" / "schemas"


def _no_network(uri: str) -> Resource:
    raise NoSuchResource(ref=uri)


REGISTRY: Registry = Registry(retrieve=_no_network).with_resources(
    (doc["$id"], DRAFT202012.create_resource(doc))
    for doc in (json.loads(path.read_text()) for path in sorted(_SCHEMA_DIR.glob("*.json")))
    if "$id" in doc and "$schema" in doc  # the *-cases files carry an $id but are not schemas
)


def _validator(schema: dict) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(schema, registry=REGISTRY)


PENDING = {
    "approval_id": "apr_000000000000000000000001",
    "status": "pending",
    "action": "hub_push",
    "request_digest": "sha256:0",
    "expires_at": "2026-11-17T00:00:00+00:00",
    "hint": "Waiting for the operator to approve this in miDataworks.",
    "approval": {
        "id": "apr_000000000000000000000001",
        "status": "pending",
        "decide_in": "midataworks",
        "then": "server_runs",
        "summary": "x",
    },
}
UNAVAILABLE = {"unavailable": "backend", "reason": "backend down: test"}
STEP = {"tool": "dataworks_list_jobs", "args": {}, "why": "see"}


@pytest.fixture(autouse=True)
def _gate_open(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unavailable(self: Any, *_: str) -> None:
        return None

    monkeypatch.setattr(HealthGate, "unavailable", unavailable)


def test_the_committed_schemas_are_the_generated_ones() -> None:
    assert SCHEMAS_PATH.read_text(encoding="utf-8") == document_text(), (
        "output_schemas.json is stale or edited by hand: "
        "cd backend && python -m scripts.generate_output_schemas --write"
    )


def test_the_coverage_is_recorded() -> None:
    document = json.loads(SCHEMAS_PATH.read_text(encoding="utf-8"))
    assert len(document["tools"]) >= 120, len(document["tools"])
    for name, entry in document["untyped"].items():
        assert entry["reason"], name
    assert not set(document["tools"]) & set(document["untyped"])


def test_a_non_dict_value_is_structured_as_result() -> None:
    done = shaped("done", structured=True)
    assert done.structured_content == {"result": "done"}
    nothing = shaped(None, structured=True)
    assert nothing.structured_content == {"result": None}
    assert nothing.content[0].text == "null"
    rows = shaped([{"a": 1}], structured=True)
    assert rows.structured_content == {"result": [{"a": 1}]}
    assert rows.content[0].text == as_one_block([{"a": 1}])
    assert shaped([], structured=False) == "[]"


def server(answer: Any) -> Any:
    mcp, client = build_server(MCPSettings(auth_token="x" * 32))
    client._http = httpx.AsyncClient(  # noqa: SLF001
        base_url="http://backend/api/v1",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=answer)),
    )
    return mcp


def test_a_schemad_tool_answers_structured_content_with_its_text_unchanged() -> None:
    body = {**tool_answer("dataworks_get_version"), "next": "dataworks_get_build_manifest"}
    mcp = server(body)
    assert load_output_schemas().get("dataworks_get_version")
    result = asyncio.run(mcp.call_tool("dataworks_get_version", {"version_id": "ver_1"}))
    assert result.structured_content == body
    assert [c.text for c in result.content] == [c.text for c in _convert_to_content(body)]


def test_the_server_publishes_the_schemas() -> None:
    mcp, _ = build_server(MCPSettings(auth_token="x" * 32))
    listed = {t.name: t for t in asyncio.run(mcp.list_tools())}
    schemas = load_output_schemas()
    assert {n for n, t in listed.items() if t.output_schema} == set(schemas) & set(listed)
    assert listed["dataworks_get_version"].output_schema == schemas["dataworks_get_version"]


def test_a_list_tool_answers_one_block_and_a_structured_result() -> None:
    page = tool_answer("dataworks_list_rubrics")
    rubrics = page["items"] if isinstance(page, dict) else page
    mcp = server(rubrics)
    result = asyncio.run(mcp.call_tool("dataworks_list_rubrics", {}))
    assert result.structured_content == {"result": rubrics}
    assert result.content[0].text == as_one_block(rubrics)


def test_the_conformance_fixture_is_wired() -> None:
    from tests.unit.mcp import conftest

    before = len(conftest.VALIDATED)
    mcp = server(tool_answer("dataworks_get_version"))
    asyncio.run(mcp.call_tool("dataworks_get_version", {"version_id": "ver_1"}))
    assert len(conftest.VALIDATED) == before + 1


def test_the_audit_still_sees_a_pending_answer() -> None:
    """The audit wraps the shaped function; a structured pending answer still reads pending."""
    import logging

    from src.mcp_server.server import wrap_tool_with_audit

    mcp = server(PENDING)
    wrap_tool_with_audit(mcp)
    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Grab()
    logger = logging.getLogger("src.mcp_server.server")
    logger.addHandler(handler)
    old = logger.level
    logger.setLevel(logging.INFO)
    try:
        args = {"version_id": "ver_1", "build_id": "bld_1", "repo_id": "owner/set"}
        assert "dataworks_publish_version" in load_output_schemas()
        asyncio.run(mcp.call_tool("dataworks_publish_version", args))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    audit = [r for r in records if "mcp_tool_call" in r]
    assert audit and "status=pending" in audit[0], audit


def test_a_stale_schema_file_refuses_the_start() -> None:
    """Review R2 finding 8: a schema naming a tool no module declares is a stale file."""
    from src.mcp_server.server import attach_output_schemas

    mcp, _ = build_server(MCPSettings(auth_token="x" * 32))
    with pytest.raises(SystemExit, match="dataworks_no_such_tool"):
        attach_output_schemas(mcp, {"dataworks_no_such_tool": {"type": "object"}})


@pytest.mark.parametrize(
    ("tool", "answer", "status"),
    [
        (
            "dataworks_get_version",
            {"unavailable": "backend", "reason": "down"},
            "status=unavailable",
        ),
        (
            # The preview's own list, in its real shape (``preview_service.py``: part, reason).
            "dataworks_preview_hf_dataset",
            {
                **tool_answer("dataworks_preview_hf_dataset"),
                "unavailable": [{"part": "size", "reason": "the viewer did not answer"}],
            },
            "status=ok",
        ),
    ],
)
def test_the_audit_reads_unavailable_through_a_shaped_result(
    tool: str, answer: Any, status: str
) -> None:
    """Review R2 findings 3 and 7: the unavailable shape names a dependency; a body's own
    ``unavailable`` list (the HF preview's missing facts) is not it."""
    import logging

    from src.mcp_server.server import wrap_tool_with_audit

    mcp = server(answer)
    wrap_tool_with_audit(mcp)
    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Grab()
    logger = logging.getLogger("src.mcp_server.server")
    logger.addHandler(handler)
    old = logger.level
    logger.setLevel(logging.INFO)
    try:
        from tests.support.mcp_ledger import EXPECTED_CALLS

        asyncio.run(mcp.call_tool(tool, EXPECTED_CALLS[tool][2]))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    audit = [r for r in records if "mcp_tool_call" in r]
    assert audit and status in audit[0], audit


def test_every_live_tool_has_a_schema_and_none_is_untyped() -> None:
    document = json.loads(SCHEMAS_PATH.read_text(encoding="utf-8"))
    mcp, _ = build_server(MCPSettings(auth_token="x" * 32))
    live = {t.name for t in asyncio.run(mcp.list_tools())}
    assert document["untyped"] == {}
    assert set(document["tools"]) == live


SCHEMAS = load_output_schemas()
CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[4] / "docs" / "schemas" / "midataworks-answers-v1.json"
    ).read_text(encoding="utf-8")
)
PENDING_REF = {"$ref": "#/$defs/ApprovalPending"}
UNAVAILABLE_REF = {"$ref": "#/$defs/Unavailable"}


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_every_schema_takes_the_shared_answers_and_never_constrains_next(name: str) -> None:
    schema = SCHEMAS[name]
    assert schema["anyOf"][-2:] == [PENDING_REF, UNAVAILABLE_REF]
    for branch in schema["anyOf"][:-2]:
        resolved = _deref(branch, schema["$defs"])
        assert "next" not in (resolved.get("properties") or {}), f"{name} constrains next"
    for body in (
        PENDING,
        UNAVAILABLE,
        {**PENDING, "next": "dataworks_list_jobs", "next_steps": [STEP]},
        {**PENDING, "next": STEP, "next_steps": [STEP]},
        {**PENDING, "next": [STEP], "next_steps": [STEP]},
    ):
        _validator(schema).validate(body)


def _deref(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    while isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/$defs/"):
        node = defs[node["$ref"].rsplit("/", 1)[-1]]
    return node


def _structured(value: Any) -> Any:
    return value if isinstance(value, dict) else {"result": value}


ANSWERED = sorted(t for t in SCHEMAS if tool_answer(t) is not None)


def _published_required(name: str, body: dict[str, Any]) -> list[str]:
    """What the CONTRACT says the answer always sends, for the published answer ``body`` matches:
    read from the contract, not from the tool schema under test (a transform that dropped
    ``required`` would otherwise leave nothing to check)."""
    key = HAND_ROUTES.get(name) or tool_routes()[name]
    entry = CONTRACT["responses"].get(key, {})
    for status, schema in sorted(entry.items()):
        if not status[:1].isdigit():
            continue
        validator = _validator({**schema, "$defs": CONTRACT["$defs"]})
        target = body["result"] if set(body) == {"result"} else body
        if validator.is_valid(target):
            resolved = _deref(schema, CONTRACT["$defs"])
            members = resolved.get("oneOf") or resolved.get("anyOf") or [schema]
            # Required by EVERY member the answer matches: an answer that fits two members (the
            # whole version read and its ``fields`` trim, train D1) stays valid without a field
            # only one of them requires.
            matched = [
                set(own.get("required", []))
                for own in (_deref(member, CONTRACT["$defs"]) for member in members)
                if isinstance(target, dict)
                and _validator({**own, "$defs": CONTRACT["$defs"]}).is_valid(target)
            ]
            if matched:
                return sorted(set.intersection(*matched) & set(target) - {"next"})
    return []


@pytest.mark.parametrize("name", ANSWERED)
def test_a_real_answer_validates_and_one_without_a_required_field_does_not(name: str) -> None:
    schema, body = SCHEMAS[name], _structured(tool_answer(name))
    _validator(schema).validate(body)
    required = _published_required(name, body)
    if not required:
        pytest.skip("a list answer, or the published answer requires nothing it carries")
    smaller = {k: v for k, v in body.items() if k != required[0]}
    assert not _validator(schema).is_valid(smaller), (name, required[0])


def test_most_real_answers_have_a_required_field_to_drop() -> None:
    dropped = [n for n in ANSWERED if _published_required(n, _structured(tool_answer(n)))]
    assert len(dropped) >= 150, len(dropped)


def test_most_tools_are_checked_with_a_real_answer() -> None:
    assert len(ANSWERED) >= 200, len(ANSWERED)


@pytest.mark.parametrize("name", sorted(t for t in SCHEMAS if t in tool_routes()))
def test_the_answer_branches_are_the_contract_entrys(name: str) -> None:
    """Every answer branch is one of the route's own published answers (the gate's pending branch
    left to the shared one), after the transform: a list structured under ``result``, ``next``
    dropped from a branch's own properties, no ``title``, a document reference an object."""
    from scripts.generate_output_schemas import strip_titles

    key = HAND_ROUTES.get(name) or tool_routes()[name]
    entry = CONTRACT["responses"].get(key)
    if entry is None:
        pytest.skip("an excluded route: its tool answers the file as an object")
    published: list[Any] = []
    for status, body in sorted(entry.items()):
        if not status[:1].isdigit() or body == PENDING_REF:
            continue
        resolved = _deref(body, CONTRACT["$defs"])
        if PENDING_REF in resolved.get("oneOf", []):
            published += [m for m in resolved["oneOf"] if m != PENDING_REF]
        elif "anyOf" in body and set(body) <= {"anyOf", "title", "description"}:
            published += body["anyOf"]
        else:
            published.append(body)
    if "https://" in json.dumps(published):
        pytest.skip("a document reference is an object naming the document in a tool schema")
    expected: list[Any] = []
    for p in published:
        if strip_titles(p) not in expected:
            expected.append(strip_titles(p))
    if entry.get("x-no-body"):
        from scripts.generate_output_schemas import NO_BODY

        expected.append(NO_BODY)
    schema = SCHEMAS[name]
    branches = schema["anyOf"][:-2]
    assert len(branches) == len(expected), (name, branches, expected)
    for branch, want in zip(branches, expected, strict=True):
        if branch.get("properties", {}).keys() == {"result"} and branch.get("required") == [
            "result"
        ]:
            branch = branch["properties"]["result"]
        if branch != want:  # ``next`` dropped: the branch is the definition, inlined
            from scripts.generate_output_schemas import _documents_as_objects

            own = _documents_as_objects(strip_titles(_deref(want, CONTRACT["$defs"])), CONTRACT)
            own["properties"].pop("next")
            own["required"] = [r for r in own.get("required", []) if r != "next"] or own.pop(
                "required", None
            )
            assert branch == {k: v for k, v in own.items() if v is not None}, name


def _tool_functions() -> dict[str, ast.AsyncFunctionDef]:
    out: dict[str, ast.AsyncFunctionDef] = {}
    for path in sorted(
        (Path(__file__).resolve().parents[3] / "src" / "mcp_server" / "tools").glob("*.py")
    ):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.AsyncFunctionDef) and any(
                isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "tool"
                for d in node.decorator_list
            ):
                out[node.name] = node
    return out


def _is_plain_call(fn: ast.AsyncFunctionDef) -> bool:
    """``... return await gated_call(ctx.gate, ..., lambda: client.<method>(...))``: the tool hands
    back exactly one route's answer."""
    returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
    if len(returns) != 1 or not isinstance(returns[0].value, ast.Await):
        return False
    call = returns[0].value.value
    if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") == "gated_call"):
        return False
    last = call.args[-1] if call.args else None
    return (
        isinstance(last, ast.Lambda)
        and isinstance(last.body, ast.Call)
        and isinstance(last.body.func, ast.Attribute)
        and getattr(last.body.func.value, "id", "") == "client"
    )


def test_every_tool_is_a_plain_call_or_has_a_hand_schema() -> None:
    from scripts.generate_output_schemas import load_hand

    hand = set(load_hand())
    functions = _tool_functions()
    not_plain = {name for name, fn in functions.items() if not _is_plain_call(fn)}
    assert not_plain == hand, (sorted(not_plain - hand), sorted(hand - not_plain))
    assert len(functions) == len(SCHEMAS)


def _titles(node: Any, path: str = "", keyword: str = "title") -> list[str]:
    """Every schema position carrying ``keyword`` as an annotation (a property or definition NAMED
    ``keyword`` is not one)."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == keyword and isinstance(value, str):
                found.append(path)
            elif key in ("properties", "$defs", "patternProperties") and isinstance(value, dict):
                for name, sub in value.items():
                    found += _titles(sub, f"{path}.{key}.{name}", keyword)
            else:
                found += _titles(value, f"{path}.{key}", keyword)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            found += _titles(item, f"{path}[{i}]", keyword)
    return found


def test_no_generated_title_is_left_in_a_tool_schema() -> None:
    left = {name: _titles(schema)[:3] for name, schema in SCHEMAS.items() if _titles(schema)}
    assert not left, dict(list(left.items())[:5])


def test_no_description_is_left_in_a_tool_schema_and_the_contract_keeps_them() -> None:
    """ENH014-PW2-D3D4-CEIL (operator, 2026-11-30; miForge FR-021.22, miWorkbench FR-3a.0): tool
    output schemas carry no ``description``, so ``tools/list`` has headroom under DT10. The
    answer contract keeps every one; a property NAMED ``description`` is kept."""
    from scripts.generate_output_schemas import strip_titles

    left = {
        name: _titles(schema, keyword="description")[:3]
        for name, schema in SCHEMAS.items()
        if _titles(schema, keyword="description")
    }
    assert not left, dict(list(left.items())[:5])
    # The walk can see: the contract the schemas come from has descriptions to find.
    assert len(_titles(CONTRACT["$defs"], keyword="description")) > 100
    # The strip itself drops the keyword at every schema position and keeps the property name.
    node = {
        "type": "object",
        "description": "gone",
        "properties": {"description": {"type": "string", "description": "gone"}},
        "anyOf": [{"type": "string", "description": "gone"}],
        "items": {"description": "gone"},
    }
    assert strip_titles(node) == {
        "type": "object",
        "properties": {"description": {"type": "string"}},
        "anyOf": [{"type": "string"}],
        "items": {},
    }
    named = [s for s in SCHEMAS.values() if '"description": {' in json.dumps(s)]
    assert named, "a property named description must survive the strip"


#: ENH016-TOOLS-CEILING (operator, 2026-12-09): 1 GB; was DT10's 1,500,000. ("I don't want to be
#: wasteful, but i want full capability.") History: DT10 (operator, 2026-11-26), an absolute
#: 1,500,000 bytes, the title strip applied (replaced DT9's 1,099,925; P5 measured 1,425,957). Train
#: PW2 measured 1,493,419 at 233 tools, then 1,288,796 with every ``description`` left out of the
#: output schemas (ENH014-PW2-D3D4-CEIL, 2026-11-30).
TOOLS_LIST_CEILING = 1_000_000_000


def _tools_list_bytes() -> int:
    from mcp_types import ListToolsResult

    mcp, _ = build_server(MCPSettings(auth_token="x" * 32))
    listed = ListToolsResult(tools=asyncio.run(mcp.list_tools()))
    return len(
        json.dumps(listed.model_dump(mode="json", by_alias=True, exclude_none=True)).encode()
    )


def _keys(node: Any, key: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(node, dict):
        if key in node:
            found.append(node[key])
        for value in node.values():
            found += _keys(value, key)
    elif isinstance(node, list):
        for item in node:
            found += _keys(item, key)
    return found


def test_a_tool_schema_keeps_the_sets_and_leaves_the_declaration_out() -> None:
    """Train CL: ``x-code-set`` names the registry entry the contract classifier reads; it validates
    nothing, so the tool schemas leave it out (tools/list's ceiling). The set itself stays."""
    from src.schemas import contract_tools

    assert not [n for n, schema in SCHEMAS.items() if _keys(schema, contract_tools.CODE_SET)]
    patterns = {p for schema in SCHEMAS.values() for p in _keys(schema, "pattern")}
    assert r"^apr_[0-9a-f]{24}$" in patterns


def test_tools_list_stays_under_the_ceiling() -> None:
    size = _tools_list_bytes()
    assert (
        size <= TOOLS_LIST_CEILING
    ), f"tools/list is {size:,} bytes, over ENH016-TOOLS-CEILING's {TOOLS_LIST_CEILING:,}"
