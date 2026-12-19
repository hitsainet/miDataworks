"""The harness that runs the suite's conformance cases against miDataworks (ENH-015 BR-14).

``docs/schemas/mistudio-mcp-client-approval-cases-v1.json`` holds steps and expected answers, not
code; this module maps each step kind onto miDataworks' REAL routes and stores:

- ``http`` → the backend app (``src.main.fastapi_app``) or the MCP pod's app
  (``build_server`` + ``build_http_app``, the production assembly), chosen by the contract's
  ``constants.served_by``; the MCP pod's backend calls go to the same backend app in process;
- ``mcp_call`` → ``POST {origin}/mcp`` (JSON-RPC ``tools/list``) on the MCP pod's app;
- ``operator_decide`` → ``POST /api/v1/approvals/{id}/approve|reject`` (``as: agent`` adds
  ``X-Dataworks-Agent``); ``approval_read`` → ``GET /api/v1/approvals/{id}``'s
  ``client_connection``;
- ``connected_clients_read``, ``operator_revoke``, ``operator_issue_key`` → ``/api/v1/mcp-clients``;
- ``registry_check`` → the live tool registry of a built server;
- ``store_check`` → every row of every table, the approvals answer, both healths and the captured
  log, for each value and its base64, base64url and percent encodings;
- ``run_pruning`` → ``services.mcp_auth.service.prune`` (the beat task's entry point);
- ``clock_advance`` → the one clock every module reads (``src.core.clock.utc_now``, plus the
  approval service's imported name).
"""

from __future__ import annotations

import ast
import base64
import copy
import inspect
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import jsonschema
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = ROOT / "docs" / "schemas" / "mistudio-mcp-client-approval-v1.json"
CASES_PATH = ROOT / "docs" / "schemas" / "mistudio-mcp-client-approval-cases-v1.json"
CONTRACT: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
CASES: dict[str, Any] = json.loads(CASES_PATH.read_text(encoding="utf-8"))

APP = "midataworks"
ORIGIN = "https://mcp.conformance.test"
OTHER_ORIGIN = "https://mcp2.conformance.test"
UNMAPPED_ORIGIN = "https://ui.conformance.test"
ORIGIN_TABLE = f"{ORIGIN}=mcp.conformance.test;{OTHER_ORIGIN}=mcp2.conformance.test"
LEGACY_TOKEN = "conformance-legacy-token-not-a-real-one-0123456789"
USER_AGENT = "conformance-browser/1"
AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

#: What "touching" an action means for ``registry_check``: a live tool whose function body names
#: one of these (the decision routes, the action, the Connected clients routes).
TOUCH_MARKERS: dict[str, tuple[str, ...]] = {
    "mcp_client_connect": ("mcp_client_connect", "/approve", "/reject", "approve-batch"),
    "connected_clients": ("mcp-clients", "mcp_clients", "/register", "/token", "/revoke"),
}


def const_value(expr: str) -> Any:
    """``$const:a.b`` or ``$const:a.b+1`` against ``contract.constants`` (lifetimes by bare name)."""
    body = expr[len("$const:") :]
    plus = 0
    if "+" in body:
        body, extra = body.split("+", 1)
        plus = int(extra)
    node: Any = CONTRACT["constants"]
    for part in body.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, dict) and part in node.get("lifetimes", {}):
            node = node["lifetimes"][part]
        else:
            raise KeyError(expr)
    return node + plus if plus else node


class Clock:
    """The harness's clock: real time plus an offset, read by every module."""

    def __init__(self) -> None:
        self.offset = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.offset


class Harness:
    def __init__(self, backend: Any, mcp_app: Any, mcp_server: Any, caplog: Any) -> None:
        self.backend = backend
        self.mcp_app = mcp_app
        self.mcp_server = mcp_server
        self.caplog = caplog
        self.vars: dict[str, Any] = {
            "verifier": CONTRACT["constants"]["pkce"]["rfc7636_appendix_b"]["code_verifier"],
            "challenge": CONTRACT["constants"]["pkce"]["rfc7636_appendix_b"]["code_challenge"],
            "client_name": "Conformance client",
            "redirect_uri": "http://127.0.0.1:53682/callback",
        }
        self.fixed = {
            "app_id": APP,
            "origin": ORIGIN,
            "issuer": ORIGIN,
            "resource": ORIGIN + "/mcp",
            "prm_url": ORIGIN + CONTRACT["constants"]["paths"]["protected_resource_metadata"],
            "other_origin": OTHER_ORIGIN,
            "other_resource": OTHER_ORIGIN + "/mcp",
            "unmapped_origin": UNMAPPED_ORIGIN,
            "prefix": CONTRACT["apps"][APP]["token_prefix"],
            "other_app_prefix": "mfg",
            "agent_header": CONTRACT["apps"][APP]["agent_header"],
            "legacy_token": LEGACY_TOKEN,
            "user_agent": USER_AGENT,
        }
        self.seen_answers: list[str] = []
        self.clock = Clock()

    # -- values -------------------------------------------------------------------------------

    def resolve(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        if not isinstance(value, str):
            return value
        if value.startswith("$const:"):
            return const_value(value)
        arith = re.fullmatch(r"\{(\w+)\}\+(\d+)", value)
        if arith:
            return int(self.lookup(arith.group(1))) + int(arith.group(2))
        whole = re.fullmatch(r"\{(\w+)\}", value)
        if whole and whole.group(1) != "any":
            return self.lookup(whole.group(1))

        def one(match: re.Match[str]) -> str:
            name = match.group(1)
            if name == "any":
                return "{any}"
            return str(self.lookup(name))

        return re.sub(r"\{(\w+)\}", one, value)

    def lookup(self, name: str) -> Any:
        if name == "random43":
            return secrets.token_urlsafe(32)
        if name in self.vars:
            return self.vars[name]
        if name in self.fixed:
            return self.fixed[name]
        raise KeyError(f"placeholder {{{name}}} is not set")

    # -- transport ----------------------------------------------------------------------------

    def _client(self, app: Any, origin: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=origin,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
        )

    async def ui(self, method: str, path: str, *, agent: bool = False, json_body: Any = None):
        async with self._client(self.backend, "http://ui.conformance.test") as http:
            return await http.request(method, path, json=json_body, headers=AGENT if agent else {})

    def count(self, sql: str) -> int:
        from src.core.database import get_sync_engine

        with get_sync_engine().connect() as conn:
            return int(conn.execute(text(sql)).scalar_one())

    def approvals_filed(self) -> int:
        return self.count("SELECT count(*) FROM dw_approvals WHERE action = 'mcp_client_connect'")

    def clients(self) -> int:
        return self.count("SELECT count(*) FROM dw_mcp_clients")

    # -- checks -------------------------------------------------------------------------------

    @staticmethod
    def validate(value: Any, name: str) -> None:
        schema = {"$defs": CONTRACT["$defs"], "$ref": f"#/$defs/{name}"}
        jsonschema.validate(value, schema, cls=jsonschema.Draft202012Validator)

    def check_fields(self, body: Any, fields: dict[str, Any], where: str) -> None:
        expected = self.resolve(fields)
        for key, want in expected.items():
            assert isinstance(body, dict) and key in body, f"{where}: no field {key} in {body!r}"
            assert body[key] == want, f"{where}: {key} = {body[key]!r}, expected {want!r}"

    @staticmethod
    def path_get(body: Any, path: str) -> Any:
        node = body
        for part in path.split("."):
            node = node[part]
        return node

    def check_body(self, body: Any, raw: str, expect: dict[str, Any], where: str) -> None:
        if "schema" in expect:
            self.validate(body, expect["schema"])
        if "fields" in expect:
            self.check_fields(body, expect["fields"], where)
        for path, name in (expect.get("json_path_schema") or {}).items():
            self.validate(self.path_get(body, path), name)
        for path, want in (expect.get("json_path_fields") or {}).items():
            got = self.path_get(body, path)
            assert got == self.resolve(want), f"{where}: {path} = {got!r}, expected {want!r}"
        for path, item in (expect.get("json_path_contains") or {}).items():
            items = self.path_get(body, path)
            wanted = self.resolve(item)
            assert any(
                all(element.get(k) == v for k, v in wanted.items()) for element in items
            ), f"{where}: no element of {path} has {wanted}"
        for value in expect.get("body_excludes") or ():
            assert self.resolve(value) not in raw, f"{where}: the body carries {value}"
        for name in expect.get("not_null") or ():
            assert body.get(name) is not None, f"{where}: {name} is null"
        between = expect.get("seconds_between")
        if between:
            start = datetime.fromisoformat(body[between["from"]])
            end = datetime.fromisoformat(body[between["to"]])
            assert (end - start).total_seconds() == self.resolve(between["equals"]), where

    def save(self, mapping: dict[str, str] | None, body: Any, redirect: dict[str, Any]) -> None:
        for name, source in (mapping or {}).items():
            root, _, rest = source.partition(".")
            self.vars[name] = self.path_get(body if root == "body" else redirect, rest)

    # -- steps --------------------------------------------------------------------------------

    async def run(self, steps: list[dict[str, Any]]) -> None:
        for index, step in enumerate(steps):
            where = f"step {index} ({step['do']})"
            await getattr(self, "do_" + step["do"])(step, where)

    async def do_use(self, step: dict[str, Any], where: str) -> None:
        macro = CASES["macros"][step["macro"]]
        params = dict(macro.get("params") or {})
        params.update(self.resolve(step.get("with") or {}))
        self.vars.update(params)
        await self.run(macro["steps"])

    async def do_save(self, step: dict[str, Any], where: str) -> None:
        resolved = {k: self.resolve(v) for k, v in step["values"].items()}
        self.vars.update(resolved)

    async def do_assert_different(self, step: dict[str, Any], where: str) -> None:
        values = [self.resolve(v) for v in step["values"]]
        assert len(set(values)) == len(values), f"{where}: {values} are not all different"

    async def do_repeat(self, step: dict[str, Any], where: str) -> None:
        for _ in range(int(self.resolve(step["times"]))):
            await self.run([step["step"]])

    async def do_compute_s256(self, step: dict[str, Any], where: str) -> None:
        from src.services.mcp_auth import credentials

        value = credentials.s256(self.resolve(step["verifier"]))
        if "expect" in step:
            assert value == self.resolve(step["expect"]["equals"]), where
        if "save_as" in step:
            self.vars[step["save_as"]] = value

    async def do_clock_advance(self, step: dict[str, Any], where: str) -> None:
        self.clock.offset += timedelta(seconds=int(self.resolve(step["seconds"])))

    async def do_http(self, step: dict[str, Any], where: str) -> None:
        expect = step.get("expect") or {}
        path_key = step["path_key"]
        path = CONTRACT["constants"]["paths"][path_key]
        served = CONTRACT["constants"]["served_by"][path_key]
        app = self.mcp_app if served == "mcp pod" else self.backend
        origin = self.resolve(step.get("origin") or "{origin}")
        before_approvals, before_clients = self.approvals_filed(), self.clients()
        kwargs: dict[str, Any] = {"headers": self.resolve(step.get("headers") or {})}
        if "query" in step:
            kwargs["params"] = self.resolve(step["query"])
        if "form" in step:
            kwargs["data"] = self.resolve(step["form"])
        if "json" in step:
            kwargs["json"] = self.resolve(step["json"])
        async with self._client(app, origin) as http:
            response = await http.request(step["method"], path, **kwargs)
        raw = response.text
        if path_key == "health":
            # store_check reads health answers; a token or code answer is the one place a
            # credential is meant to appear, so it is not part of the search.
            self.seen_answers.append(raw)
        if "status" in expect:
            assert (
                response.status_code == expect["status"]
            ), f"{where}: {step['method']} {path} answered {response.status_code}: {raw[:400]}"
        for name, want in (expect.get("headers") or {}).items():
            got = response.headers.get(name)
            assert got is not None, f"{where}: no {name} header"
            if want != "{any}":
                assert got == self.resolve(want), f"{where}: {name} = {got!r}"
        redirect: dict[str, Any] = {}
        if "redirect" in expect:
            target = expect["redirect"]
            location = response.headers.get("location")
            if target is None:
                assert location is None and not 300 <= response.status_code < 400, where
            else:
                assert location, f"{where}: no redirect ({response.status_code} {raw[:300]})"
                parts = urlsplit(location)
                base = location.split("?", 1)[0]
                assert base == self.resolve(target["to"]), f"{where}: redirected to {base}"
                query = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
                self.validate(query, target["schema"])
                if "fields" in target:
                    self.check_fields(query, target["fields"], where)
                redirect = query
        body: Any = None
        if response.headers.get("content-type", "").startswith("application/json") and raw:
            body = response.json()
        if body is not None or "schema" in expect:
            self.check_body(body, raw, {k: v for k, v in expect.items() if k != "headers"}, where)
        if "approvals_filed" in expect:
            assert self.approvals_filed() - before_approvals == expect["approvals_filed"], where
        if "clients_registered" in expect:
            assert self.clients() - before_clients == expect["clients_registered"], where
        self.save(step.get("save"), body, redirect)

    async def do_mcp_call(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        origin = self.resolve(step.get("origin") or "{origin}")
        headers = dict(MCP_HEADERS)
        headers.update(self.resolve(step.get("headers") or {}))
        authorization = self.resolve(step.get("authorization"))
        if authorization is not None:
            headers["Authorization"] = authorization
        async with self._client(self.mcp_app, origin) as http:
            response = await http.post("/mcp", json=LIST_TOOLS, headers=headers)
        assert (
            response.status_code == expect["status"]
        ), f"{where}: /mcp answered {response.status_code}: {response.text[:300]}"
        if response.status_code == 200:
            assert response.json()["result"]["tools"], f"{where}: no tools listed"
        if "www_authenticate" in expect:
            template = CONTRACT["www_authenticate"][expect["www_authenticate"]]
            prm = origin + CONTRACT["constants"]["paths"]["protected_resource_metadata"]
            want = template.replace("{prm_url}", prm).replace("{app_id}", APP)
            assert (
                response.headers.get("www-authenticate") == want
            ), f"{where}: WWW-Authenticate {response.headers.get('www-authenticate')!r} != {want!r}"

    async def _approval_view(self, approval_id: str) -> dict[str, Any]:
        response = await self.ui("GET", f"/api/v1/approvals/{approval_id}")
        assert response.status_code == 200, response.text
        self.seen_answers.append(response.text)
        view: dict[str, Any] = response.json()["client_connection"]
        return view

    async def do_operator_decide(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        approval_id = self.resolve(step["approval"])
        agent = step["as"] == "agent"
        if step["decision"] == "approve":
            response = await self.ui(
                "POST", f"/api/v1/approvals/{approval_id}/approve", agent=agent
            )
        else:
            response = await self.ui(
                "POST",
                f"/api/v1/approvals/{approval_id}/reject",
                agent=agent,
                json_body={"reason": "conformance"},
            )
        if "status" in expect:
            assert response.status_code == expect["status"], f"{where}: {response.text[:300]}"
        if "refused" in expect:
            refused = response.status_code >= 400 or response.json().get("status") == "failed"
            assert (
                refused is expect["refused"]
            ), f"{where}: {response.status_code} {response.text[:300]}"
        if "approval_status" in expect:
            view = await self._approval_view(approval_id)
            assert view["status"] == expect["approval_status"], f"{where}: {view['status']}"

    async def do_approval_read(self, step: dict[str, Any], where: str) -> None:
        view = await self._approval_view(self.resolve(step["approval"]))
        self.check_body(view, json.dumps(view), step["expect"], where)

    async def do_connected_clients_read(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        response = await self.ui("GET", "/api/v1/mcp-clients", agent=step.get("as") == "agent")
        if "status" in expect:
            assert response.status_code == expect["status"], where
        if expect.get("refused"):
            assert response.status_code == 403, where
            return
        assert response.status_code == 200, response.text
        self.seen_answers.append(response.text)
        rows = {r["client_id"]: r for r in response.json()["clients"]}
        row = rows[self.resolve(expect["row_for"])]
        self.check_body(row, json.dumps(row), expect, where)

    async def do_operator_revoke(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        client = self.resolve(step["client"])
        response = await self.ui(
            "POST", f"/api/v1/mcp-clients/{client}/revoke", agent=step["as"] == "agent"
        )
        if "status" in expect:
            assert response.status_code == expect["status"], where
        assert (response.status_code >= 400) is expect["refused"], f"{where}: {response.text[:300]}"

    async def do_operator_issue_key(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        response = await self.ui(
            "POST",
            "/api/v1/mcp-clients/keys",
            agent=step["as"] == "agent",
            json_body={"name": self.resolve(step["client_name"])},
        )
        if "status" in expect:
            assert response.status_code == expect["status"], where
        assert (response.status_code >= 400) is expect["refused"], f"{where}: {response.text[:300]}"
        if response.status_code < 400:
            body = response.json()
            self.check_body(body, response.text, expect, where)
            self.save(step.get("save"), body, {})

    async def do_registry_check(self, step: dict[str, Any], where: str) -> None:
        expect = step["expect"]
        markers = TOUCH_MARKERS[expect["action"]]
        from src.mcp_server.server import tool_names_declared
        from src.mcp_server.tools import CATEGORY_MODULES

        live = {t.name for t in self.mcp_server._tool_manager.list_tools()}  # noqa: SLF001
        assert len(live) > 150, f"{where}: the registry looks empty ({len(live)})"
        touching = []
        for modules in CATEGORY_MODULES.values():
            for module in modules:
                tree = ast.parse(inspect.getsource(module))
                for node in ast.walk(tree):
                    if (
                        isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
                        and node.name in live
                        and node.name in tool_names_declared(module)
                    ):
                        source = ast.get_source_segment(inspect.getsource(module), node) or ""
                        # a marker is a whole path segment: "/token" is not "/token-check" (026)
                        if any(re.search(re.escape(m) + r"(?![\w-])", source) for m in markers):
                            touching.append(node.name)
        assert len(touching) == expect["tools_touching_action"], f"{where}: {touching}"

    async def do_store_check(self, step: dict[str, Any], where: str) -> None:
        from src.core.database import get_sync_engine

        haystack: list[str] = list(self.seen_answers)
        with get_sync_engine().connect() as conn:
            tables = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).scalars()
            for table in list(tables):
                for row in conn.execute(
                    text(f'SELECT row_to_json(t)::text FROM "{table}" t')
                ):  # noqa: S608
                    haystack.append(row[0])
        listing = await self.ui("GET", "/api/v1/approvals?include_archived=true")
        haystack.append(listing.text)
        async with self._client(self.mcp_app, ORIGIN) as http:
            haystack.append((await http.get("/health")).text)
        async with self._client(self.backend, "http://ui.conformance.test") as http:
            haystack.append((await http.get("/api/health")).text)
        haystack.append(self.caplog.text)
        blob = "\n".join(haystack)
        assert len(blob) > 1000, f"{where}: the store check read almost nothing"
        for raw in step["expect"]["plaintext_absent"]:
            value = self.resolve(raw)
            for form in encodings(value):
                assert form not in blob, f"{where}: {raw} found (as {form[:12]}…)"

    async def do_run_pruning(self, step: dict[str, Any], where: str) -> None:
        from src.core.database import get_sync_db
        from src.services.mcp_auth.service import prune

        with get_sync_db() as db:
            pruned = prune(db)
        want = sorted(self.resolve(step["expect"]["pruned_clients"]))
        assert pruned.clients == want, f"{where}: pruned {pruned.clients}, expected {want}"
        assert pruned.as_dict()["clients"] == len(want), where


def encodings(value: str) -> list[str]:
    """The value and its base64, base64url (with and without padding) and percent encodings."""
    raw = value.encode("utf-8")
    forms = {
        value,
        base64.b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
        base64.b64encode(raw).decode().rstrip("="),
        quote(value, safe=""),
    }
    return sorted(forms)


def case_ids() -> list[str]:
    return [c["id"] for c in CASES["cases"]]


def case(case_id: str) -> dict[str, Any]:
    return copy.deepcopy(next(c for c in CASES["cases"] if c["id"] == case_id))
