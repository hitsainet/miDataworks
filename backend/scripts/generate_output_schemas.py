"""Generate ``backend/src/mcp_server/output_schemas.json`` from the answer contract (023 FR-023.15).

Each live tool's schema is ONE transform of the contract (``docs/schemas/midataworks-answers-v1.json``,
built in the same run): ``anyOf`` [the answer of the route the tool's documented call reaches (the
route ledger, ``tests/support/mcp_ledger.py``), the gate's pending approval, the MCP server's
``unavailable``], with only the definitions it reaches (DT7), and the generated ``title`` keys (DT9)
and every ``description`` (ENH014-PW2-D3D4-CEIL, as miForge FR-021.22) dropped. ``required`` lists
what a route always sends; extra keys are allowed; the legacy ``next`` is never constrained (022
A30); a list answer is structured ``{"result": [...]}``. A tool whose answer is not one route's
carries a hand schema (``src/mcp_server/hand_schemas.json``). A published document reference
becomes an object naming the document in a ``$comment`` (an MCP client resolves no remote
reference).

The MCP pod reads the JSON file and imports nothing from the backend (ADR-016).

023 (IC-2): the same command writes and checks the published answer contract,
``docs/schemas/midataworks-answers-v1.json`` (``src/schemas/answers_contract.py``), first.

Regenerate, or check (exits 1 on a difference in either file)::

    cd backend && python -m scripts.generate_output_schemas --write
    cd backend && python -m scripts.generate_output_schemas --check
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

from src.schemas import contract_tools as tools

SCHEMAS_PATH = Path(__file__).resolve().parents[1] / "src" / "mcp_server" / "output_schemas.json"
HAND_PATH = SCHEMAS_PATH.parent / "hand_schemas.json"
REF = "#/components/schemas/"
DEFS = tools.DEFS_REF
PENDING = {"$ref": DEFS + "ApprovalPending"}
#: A route answering no body (a 204): the MCP client hands back ``{}`` (``mcp_server/client.py``).
NO_BODY = {"type": "object", "maxProperties": 0}
UNAVAILABLE = {"$ref": DEFS + "Unavailable"}
#: Keys whose value is a map of names to schemas (not a schema of its own).
_SCHEMA_MAPS = ("properties", "$defs", "patternProperties", "dependentSchemas")
#: Keys whose value is a schema or a list of schemas.
_SCHEMA_KEYS = ("items", "additionalProperties", "not", "if", "then", "else", "contains")
_SCHEMA_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")


#: Annotations a tool schema leaves out: the generated ``title`` (DT9), every ``description``
#: (operator, 2026-11-30, ENH014-PW2-D3D4-CEIL: ``tools/list`` needs headroom under DT10's
#: 1,500,000 bytes; miForge did the same in FR-021.22), and the answer contract's ``x-code-set``
#: declaration (train CL), which names the registry entry that proves a set for the contract
#: classifier and validates nothing. The contract keeps every one of them; the tool descriptions
#: and ``dataworks_howto`` carry the guidance. The set itself (``enum``, ``const``, ``pattern``)
#: stays: that is what an agent reads.
_LEFT_OUT = ("title", "description", tools.CODE_SET)


def strip_titles(node: Any) -> Any:
    """A copy of a JSON Schema without the annotations ``_LEFT_OUT`` names (DT9; train CL;
    ENH014-PW2-D3D4-CEIL). Walks schemas only, so a PROPERTY named ``title`` or ``description`` is
    kept."""
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _LEFT_OUT and isinstance(value, str):
            continue
        if key in _SCHEMA_MAPS and isinstance(value, dict):
            out[key] = {name: strip_titles(sub) for name, sub in value.items()}
        elif key in _SCHEMA_KEYS and isinstance(value, dict):
            out[key] = strip_titles(value)
        elif key in _SCHEMA_LISTS and isinstance(value, list):
            out[key] = [strip_titles(sub) for sub in value]
        else:
            out[key] = copy.deepcopy(value)
    return out


def _unavailable_schema() -> dict[str, Any]:
    """The MCP server's ``unavailable`` answer, in the contract's form (``answers_common``)."""
    from pydantic.json_schema import models_json_schema

    from src.schemas.answers_common import Unavailable

    _, schema = models_json_schema([(Unavailable, "serialization")], ref_template=REF + "{model}")
    body = tools.rewrite_refs(schema["$defs"]["Unavailable"])
    tools.always_sent_required(body)
    return tools.open_objects(body)


def _documents_as_objects(node: Any, contract: dict[str, Any]) -> Any:
    """A tool schema is read by an MCP client that resolves no remote reference: a reference to a
    published document becomes an object naming it."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("https://"):
            row = contract["external"][ref]
            out = {k: v for k, v in node.items() if k != "$ref"}
            # ``$comment``, not ``description`` (which tool schemas leave out): the object still
            # names the document it stands for.
            out.setdefault("$comment", f"the published document {row['file']}")
            return {"type": "object", **out}
        return {k: _documents_as_objects(v, contract) for k, v in node.items()}
    if isinstance(node, list):
        return [_documents_as_objects(v, contract) for v in node]
    return node


def _own_members(schema: dict[str, Any], defs: dict[str, Any]) -> list[dict[str, Any]]:
    """The route's own answers in one status's schema: the gate's pending branch is dropped (the
    tool schema carries it once)."""
    if schema == PENDING:
        return []
    resolved = tools.deref(schema, defs)
    if "oneOf" in resolved and PENDING in resolved["oneOf"]:
        return [m for m in resolved["oneOf"] if m != PENDING]
    if "anyOf" in schema and set(schema) <= {"anyOf", "title", "description"}:
        # a union annotation (a list or a page): one branch each
        return [m for member in schema["anyOf"] for m in _own_members(member, defs)]
    return [schema]


def _as_tool_answer(member: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """One answer branch as the tool hands it over: a list is structured ``{"result": [...]}``
    (022 A30), and the legacy ``next`` is never constrained (it is dropped from the branch's own
    properties; nothing closes the object, so it stays allowed)."""
    resolved = tools.deref(member, defs)
    if resolved.get("type") == "array":
        return {"type": "object", "properties": {"result": member}, "required": ["result"]}
    props = resolved.get("properties") if isinstance(resolved, dict) else None
    if isinstance(props, dict) and "next" in props:
        inlined = copy.deepcopy(resolved)
        del inlined["properties"]["next"]
        if "required" in inlined:
            inlined["required"] = [n for n in inlined["required"] if n != "next"]
            if not inlined["required"]:
                del inlined["required"]
        return inlined
    return member


def _expand(node: Any, contract: dict[str, Any]) -> Any:
    """In a hand schema, ``{"$contract": "<METHOD> <path> <status>"}`` is that contract entry."""
    if isinstance(node, dict):
        if set(node) == {"$contract"}:
            method, path, status = node["$contract"].split(" ")
            return copy.deepcopy(contract["responses"][f"{method} {path}"][status])
        return {k: _expand(v, contract) for k, v in node.items()}
    if isinstance(node, list):
        return [_expand(v, contract) for v in node]
    return node


def _route_answer(key: str, contract: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The answer branches of a route's contract entry, or None when it is excluded."""
    entry = contract["responses"].get(key)
    if entry is None:
        return None
    defs = contract["$defs"]
    members: list[dict[str, Any]] = []
    for status in sorted(s for s in entry if s[:1].isdigit()):
        for member in _own_members(entry[status], defs):
            if member not in members:
                members.append(member)
    if entry.get("x-no-body"):
        members.append(NO_BODY)
    return members


def output_transform(
    contract: dict[str, Any],
    calls: dict[str, str | None],
    hand: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """``output_schemas.json`` from the answer contract (023 FR-023.15, DW4, DT7): for each tool,
    ``anyOf`` [its answer branches, the pending approval, ``unavailable``], with only the
    definitions it reaches and no generated ``title``. ``calls`` maps each tool to the contract
    key its documented call reaches (None: it calls nothing); ``hand`` holds the tools whose answer
    is not one route's (``src/mcp_server/hand_schemas.json``)."""
    defs = {**contract["$defs"], "Unavailable": _unavailable_schema()}
    out: dict[str, Any] = {}
    untyped: dict[str, Any] = {}
    for tool in sorted(calls):
        key = calls[tool]
        if tool in hand:
            answer = _expand(hand[tool]["answer"], contract)
            listed = answer["anyOf"] if set(answer) == {"anyOf"} else [answer]
            members = [m for item in listed for m in _own_members(item, defs)]
        elif key is None:
            untyped[tool] = {"route": None, "reason": "calls nothing and has no hand schema"}
            continue
        else:
            found = _route_answer(key, contract)
            if found is None and contract["excluded"][key]["media_type"] is None:
                found = [NO_BODY]
            elif found is None:
                row = contract["excluded"][key]
                found = [
                    {
                        "type": "object",
                        "$comment": f"{row['reason']} ({row['media_type']}), as JSON",
                    }
                ]
            members = found
        branches = [_as_tool_answer(m, defs) for m in members]
        # MCP requires an object at the root of an output schema; every branch is one (a list is
        # structured under ``result``).
        schema: dict[str, Any] = {"type": "object", "anyOf": [*branches, PENDING, UNAVAILABLE]}
        schema = _documents_as_objects(schema, contract)
        reached = tools.reachable_defs([schema], defs)
        reached = {n: _documents_as_objects(d, contract) for n, d in reached.items()}
        schema["$defs"] = reached
        out[tool] = strip_titles(schema)
    return {"version": 2, "tools": out, "untyped": untyped}


def tool_calls() -> dict[str, str | None]:
    """Each live tool's contract key: the route its ledger call reaches (None: it calls nothing)."""
    import asyncio

    from scripts.generate_mcp_call_map import template_for
    from src.main import fastapi_app
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_server
    from tests.support.mcp_ledger import CALLER_ASSERTION_EXEMPT, EXPECTED_CALLS

    paths = fastapi_app.openapi()["paths"]
    mcp, _ = build_server(MCPSettings(auth_token="schema-generation"))  # noqa: S106
    calls: dict[str, str | None] = {}
    for tool in sorted(t.name for t in asyncio.run(mcp.list_tools())):
        if tool in CALLER_ASSERTION_EXEMPT:
            calls[tool] = None
            continue
        method, path, _, _ = EXPECTED_CALLS[tool]
        calls[tool] = f"{method} {template_for(method, path, paths, tool)}"
    return calls


def load_hand() -> dict[str, dict[str, Any]]:
    loaded: dict[str, dict[str, Any]] = json.loads(HAND_PATH.read_text(encoding="utf-8"))["tools"]
    return loaded


def generate() -> dict[str, Any]:
    from src.schemas import answers_contract

    return output_transform(answers_contract.answers_contract(), tool_calls(), load_hand())


def document_text() -> str:
    return json.dumps(generate(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    """``--write`` writes both generated files from one build: the answer contract
    (``docs/schemas/midataworks-answers-v1.json``, through its writer, which refuses a breaking
    change) and ``output_schemas.json``. ``--check`` exits 1 on any difference in either (023 IC-2).
    """
    from scripts.generate_mcp_call_map import _test_environment

    _test_environment()
    from src.schemas import answers_contract

    if argv[1:] == ["--write"]:
        try:
            answers_contract.write()
        except answers_contract.BreakingAnswerChange as refused:
            print(str(refused), file=sys.stderr)
            return 1
        SCHEMAS_PATH.write_text(document_text(), encoding="utf-8")
        return 0
    if argv[1:] == ["--check"]:
        path = answers_contract.CONTRACT_PATH
        committed = path.read_text(encoding="utf-8") if path.exists() else ""
        failures = answers_contract.stale(committed, answers_contract.answers_contract())
        current = SCHEMAS_PATH.read_text(encoding="utf-8") if SCHEMAS_PATH.exists() else ""
        if current != document_text():
            failures.append(f"{SCHEMAS_PATH} is stale or was edited by hand: run with --write")
        for line in failures:
            print(line, file=sys.stderr)
        return 1 if failures else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
