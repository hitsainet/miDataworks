"""The answer validator (023 FR-023.12; DW5, DT5): every 2xx JSON answer any test produces is checked
against the committed answer contract, ``docs/schemas/midataworks-answers-v1.json``, in its STRICT form.

**How it is attached.** ``tests/conftest.py`` registers this module as a plugin
(``pytest_plugins``). Its ``pytest_configure`` replaces ``fastapi.FastAPI.build_middleware_stack``
so that every FastAPI app's stack is wrapped, outermost, by :class:`ValidatingASGI`. That covers
``src.main.fastapi_app`` (and ``src.main.app``, the Socket.IO wrapper around the same object), every
app ``create_app()`` builds, and any app a test builds from the real routers, with no edit to the
files that build them, and without importing ``src.main`` early. FastAPI builds the stack on an app's
first request, after ``pytest_configure``. The app objects stay ``FastAPI`` instances, so a test
that reads ``.routes``, ``.openapi()`` or ``.dependency_overrides`` sees no difference.
(FTID §8.1 sketched a wrapper object replacing ``fastapi_app``; the class-level hook is the same
middleware without changing the object's type, and is recorded in the FTASKS change log.)

**What a check does,** for an answer whose status is 2xx and whose media type is
``application/json``, from a route whose endpoint lives in ``src.`` (a test's own route is skipped):

1. the contract key is ``<METHOD> <route.path_format>`` read from ``scope["route"]``, else the key the
   endpoint serves in the real app (a router mounted elsewhere); a ``src`` route the contract does
   not hold FAILS;
2. the entry for the answer's status; an undeclared status FAILS, and so does a JSON answer from an
   ``excluded`` route;
3. the body is validated against the entry's strict form (``contract_tools.strict_form``): an object
   with named properties refuses a key it does not declare; a map accepts any key. The published
   file stays permissive (D3).

The middleware forwards every message as it comes and only copies the body, so it changes no
answer. A failure is recorded and the test that produced it fails (``pytest_runtest_makereport``),
naming the route, the status, the key path and the model.

**Strict, always (FR-023.6, FTASKS 8.2).** There is no switch: every failure fails its test. With
``DW_ANSWER_REPORT_DIR`` set, each worker ALSO writes its violations, the keys each route sent and
the inferred answer shapes to ``answers-<worker>.jsonl`` there, a diagnostic that changes no outcome.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

REPORT_DIR_VARIABLE = "DW_ANSWER_REPORT_DIR"
JSON = "application/json"
_INSTALLED = "__dw_answer_validator__"


class AnswerContractError(AssertionError):
    """An answer its contract entry does not describe."""

    def __init__(self, route: str, status: int | str, json_path: str, message: str) -> None:
        self.route, self.status, self.json_path, self.message = (
            route,
            str(status),
            json_path,
            message,
        )
        where = json_path or "(body)"
        super().__init__(f"{route} answered {status} off its contract at {where}: {message}")


#: Failures not yet charged to a test (cleared and read by the report hooks).
FAILURES: list[AnswerContractError] = []
#: Every failure of the session, and the top-level keys each (route, status) sent (the report directory).
SESSION: dict[str, Any] = {"failures": [], "keys": {}, "answers": {}}


def _pointer(*parts: str) -> str:
    return "/" + "/".join(quote(p.replace("~", "~0").replace("/", "~1"), safe="~") for p in parts)


class AnswerCheck:
    """The committed contract, compiled lazily: one validator per (route, status), strict form."""

    def __init__(self, contract: dict[str, Any], schemas_dir: Path) -> None:
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012

        from src.schemas.contract_tools import strict_form

        self.contract = contract
        resources = [
            (
                contract["$id"],
                Resource.from_contents(strict_form(contract), default_specification=DRAFT202012),
            )
        ]
        for sid, row in (contract.get("external") or {}).items():
            doc = json.loads((schemas_dir.parents[1] / row["file"]).read_text(encoding="utf-8"))
            resources.append((sid, Resource.from_contents(doc, default_specification=DRAFT202012)))
        self.registry = Registry().with_resources(resources)
        self._validators: dict[Any, Any] = {}

    def knows(self, key: str) -> bool:
        return key in self.contract["responses"] or key in self.contract["excluded"]

    def check_media(self, key: str, status: int, media: str) -> list[AnswerContractError]:
        """A 2xx answer that is not JSON: its route must be ``excluded`` with that media type."""
        row = self.contract["excluded"].get(key)
        if row is None:
            return [AnswerContractError(key, status, "", f"a {media} answer from a JSON route")]
        if row.get("x-media-by-extension"):
            return []
        declared = set(row.get("x-media-types") or [row["media_type"]])
        if media not in declared:
            return [
                AnswerContractError(key, status, "", f"served {media}, declared {sorted(declared)}")
            ]
        return []

    def check_no_body(self, key: str) -> list[AnswerContractError]:
        """A ``204``: the route is ``excluded`` as "no body", or lists ``204`` under ``x-no-body``."""
        row = self.contract["excluded"].get(key)
        if row is not None and row["media_type"] is None:
            return []
        if "204" in (self.contract["responses"].get(key) or {}).get("x-no-body", ()):
            return []
        return [AnswerContractError(key, 204, "", "status 204 (no body) is not declared")]

    def check_error(self, key: str, status: int, body: Any) -> list[AnswerContractError]:
        """A refusal (4xx or 5xx JSON): the one error envelope, ``errors.app`` (FR-023.11)."""
        if "error" not in self._validators:
            from jsonschema import Draft202012Validator

            uri = self.contract["$id"] + "#" + _pointer("errors", "app")
            self._validators["error"] = Draft202012Validator({"$ref": uri}, registry=self.registry)
        return [
            AnswerContractError(key, status, _json_path(e), "error envelope: " + _message(e))
            for e in _leaves(self._validators["error"].iter_errors(body))
        ]

    def validator(self, key: str, status: str) -> Any:
        if (key, status) not in self._validators:
            from jsonschema import Draft202012Validator

            uri = self.contract["$id"] + "#" + _pointer("responses", key, status)
            self._validators[(key, status)] = Draft202012Validator(
                {"$ref": uri}, registry=self.registry
            )
        return self._validators[(key, status)]

    def check(self, key: str, status: int, body: Any) -> list[AnswerContractError]:
        """Every way one parsed JSON body of ``key`` with ``status`` is off the contract."""
        entry = self.contract["responses"].get(key)
        excluded = self.contract["excluded"].get(key)
        if entry is None and body is None and excluded and excluded["media_type"] is None:
            return []  # a "no body" route (a 204) whose empty answer carries a JSON media type
        if (
            entry is None
            and excluded
            and excluded["media_type"] == JSON
            and str(excluded["reason"]).startswith("attachment:")
        ):
            return []  # stored JSON bytes served as a file (FTDD §5): not described here
        if entry is None and excluded and excluded.get("x-media-by-extension"):
            return []  # a file whose media type is its extension's, JSON among them
        if entry is None:
            where = "excluded" if key in self.contract["excluded"] else "absent"
            return [AnswerContractError(key, status, "", f"a JSON answer from a route {where}")]
        if str(status) in entry.get("x-no-body", ()):
            if body is None:
                return []
            return [AnswerContractError(key, status, "", f"status {status} answers no body")]
        if str(status) not in entry:
            declared = sorted(k for k in entry if k[:1].isdigit())
            return [
                AnswerContractError(
                    key, status, "", f"status {status} is not declared (declared: {declared})"
                )
            ]
        return [
            AnswerContractError(key, status, _json_path(e), _message(e))
            for e in _leaves(self.validator(key, str(status)).iter_errors(body))
        ]


def _leaves(errors: Any) -> list[Any]:
    """The errors worth naming: inside a union (``anyOf``), the deepest branch errors."""
    out: list[Any] = []
    for error in errors:
        inner = _leaves(error.context or [])
        if not inner:
            out.append(error)
            continue
        relevant = [
            leaf
            for leaf in inner
            if not (leaf.validator == "type" and leaf.validator_value == "null")
        ]
        out.append(max(relevant or inner, key=lambda e: len(list(e.absolute_path))))
    return out


def _json_path(error: Any) -> str:
    out = ""
    for part in error.absolute_path:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _message(error: Any) -> str:
    if error.validator == "additionalProperties" and isinstance(error.instance, dict):
        declared = set((error.schema or {}).get("properties", {}))
        extra = sorted(set(error.instance) - declared)
        model = (error.schema or {}).get("title", "?")
        return f"undeclared key {', '.join(map(repr, extra))} (model {model})"
    return str(error.message)


_STATE: dict[str, Any] = {}


def answer_check() -> AnswerCheck:
    """The session's check, built on first use from the committed contract."""
    if "check" not in _STATE:
        from src.schemas.answers_contract import CONTRACT_PATH, SCHEMAS_DIR

        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        _STATE["check"] = AnswerCheck(contract, SCHEMAS_DIR)
    check: AnswerCheck = _STATE["check"]
    return check


def endpoint_name(endpoint: Callable[..., Any]) -> str:
    return f"{endpoint.__module__}.{endpoint.__qualname__}"


def endpoint_keys() -> dict[str, dict[str, str]]:
    """``module.qualname`` of each real endpoint -> {METHOD: contract key}, from ``create_app()``."""
    if "endpoints" not in _STATE:
        from fastapi.routing import APIRoute, iter_route_contexts

        from src.main import fastapi_app

        out: dict[str, dict[str, str]] = {}
        hidden: set[str] = set()
        for ctx in iter_route_contexts(fastapi_app.routes):
            if isinstance(ctx.original_route, APIRoute) and not ctx.include_in_schema:
                hidden.add(endpoint_name(ctx.endpoint))
            if not isinstance(ctx.original_route, APIRoute) or not ctx.include_in_schema:
                continue
            for method in ctx.methods or ():
                out.setdefault(endpoint_name(ctx.endpoint), {})[
                    method
                ] = f"{method} {ctx.path_format}"
        _STATE["endpoints"] = out
        _STATE["hidden"] = hidden
    found: dict[str, dict[str, str]] = _STATE["endpoints"]
    return found


def route_key(method: str, route: Any) -> str | None:
    """The contract key of a matched ``src`` route, or None for a test's own route."""
    endpoint = getattr(route, "endpoint", None)
    if endpoint is None or not (getattr(endpoint, "__module__", "") or "").startswith("src."):
        return None
    key = f"{method} {getattr(route, 'path_format', '')}"
    if answer_check().knows(key):
        return key
    # Train D1 review (T1, 2026-11-28): a route the app leaves out of its OpenAPI document
    # (``include_in_schema=False``: the in-cluster ``/internal/ws/emit``) is outside the served API,
    # so outside the answer contract the contract is generated from. Without this, R3-2's 204 check
    # charged its 204 and ``test_internal_route_not_exposed.py`` failed in shard 3.
    endpoint_keys()
    if endpoint_name(endpoint) in _STATE["hidden"]:
        return None
    mapped = endpoint_keys().get(endpoint_name(endpoint), {}).get(method)
    return mapped or f"{key} ({endpoint_name(endpoint)})"


def _observe(shape: dict[str, Any], value: Any) -> None:
    """Merge one JSON value into an inferred shape (only with the report directory set): the JSON types seen, for
    objects each key's count and shape, for arrays the items' shape."""
    kind = (
        "null"
        if value is None
        else (
            "boolean"
            if isinstance(value, bool)
            else (
                "integer"
                if isinstance(value, int)
                else (
                    "number"
                    if isinstance(value, float)
                    else (
                        "string"
                        if isinstance(value, str)
                        else "array" if isinstance(value, list) else "object"
                    )
                )
            )
        )
    )
    shape.setdefault("types", {})
    shape["types"][kind] = shape["types"].get(kind, 0) + 1
    if kind == "object":
        props = shape.setdefault("props", {})
        if len(props) > 200:  # a map keyed by data: stop listing keys
            shape["map"] = True
            return
        for name, sub in value.items():
            _observe(props.setdefault(name, {}), sub)
    elif kind == "array":
        for item in value[:50]:
            _observe(shape.setdefault("items", {}), item)
    elif kind == "string" and len(shape.setdefault("strings", [])) < 8:
        if value not in shape["strings"] and len(value) <= 60:
            shape["strings"].append(value)


def record(key: str, status: int, body: Any) -> None:
    """Check one answer and record what it sent and what is off the contract."""
    seen = SESSION["keys"].setdefault(f"{key} {status}", set())
    if isinstance(body, dict):
        seen.update(body)
    if os.environ.get(REPORT_DIR_VARIABLE):
        _observe(SESSION.setdefault("shapes", {}).setdefault(f"{key} {status}", {}), body)
    SESSION["answers"][f"{key} {status}"] = SESSION["answers"].get(f"{key} {status}", 0) + 1
    for failure in [*answer_check().check(key, status, body), *secret_leaks(key, status, body)]:
        FAILURES.append(failure)
        SESSION["failures"].append(failure)


def _charge(failures: list[AnswerContractError]) -> None:
    for failure in failures:
        FAILURES.append(failure)
        SESSION["failures"].append(failure)


def _secret_paths() -> dict[str, set[tuple[str, ...]]]:
    """FTASKS 4.12: each approval action -> the dotted request paths its gates keep secret."""
    from src.core.agent_origin import EXECUTORS

    out: dict[str, set[tuple[str, ...]]] = {}
    for executor in EXECUTORS.values():
        for path in executor.secret_fields:
            out.setdefault(executor.action, set()).add(tuple(path.split(".")))
    return out


#: What the approval service stores at a secret path instead of the value
#: (``services/approval_service.py`` ``_hmac``).
_HMAC = re.compile(r"hmac-sha256:[0-9a-f]{64}")


def secret_leaks(key: str, status: int, body: Any) -> list[AnswerContractError]:
    """No answer carries ``secret_payload``, and no approval row's ``payload`` holds a value at a
    path its action's gate keeps secret (``agent_origin`` ``secret_fields``; FTASKS 4.12). The
    payload is a declared map, so the strict form alone cannot see this. The approval service keeps
    an HMAC of the value at that path, which is what an answer may show."""
    found: list[AnswerContractError] = []
    secrets = _secret_paths()
    for node in _dicts(body):
        if "secret_payload" in node:
            found.append(AnswerContractError(key, status, "", "an answer carries secret_payload"))
        action, payload = node.get("action"), node.get("payload")
        if not isinstance(action, str) or not isinstance(payload, dict):
            continue
        for path in secrets.get(action, ()):
            value: Any = payload
            for part in path:
                value = value.get(part) if isinstance(value, dict) else None
            if value is not None and not _HMAC.fullmatch(str(value)):
                where = ".".join(path)
                found.append(
                    AnswerContractError(key, status, f"payload.{where}", "a secret field is served")
                )
    return found


def _dicts(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _dicts(item)


class ValidatingASGI:
    """Wraps an ASGI app; checks each 2xx JSON answer once the body is complete, each refusal against
    the error envelope, and each non-JSON 2xx against ``excluded``. Every message is forwarded
    unchanged and at once; only JSON body bytes are copied."""

    def __init__(self, app: Any) -> None:
        self.app = app

    def __getattr__(self, name: str) -> Any:
        return getattr(self.app, name)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        state: dict[str, Any] = {"status": 0, "json": False, "media": "", "body": bytearray()}

        async def watched(message: Any) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                headers = {k.lower(): v for k, v in message.get("headers") or ()}
                media = headers.get(b"content-type", b"").split(b";")[0].strip()
                state["json"] = media == JSON.encode()
                state["media"] = media.decode("latin-1")
                if not state["json"]:
                    self._check_media(scope, state)
            elif message["type"] == "http.response.body" and state["json"]:
                state["body"] += message.get("body", b"")
                if not message.get("more_body", False):
                    self._check(scope, state)
            await send(message)

        await self.app(scope, receive, watched)

    @staticmethod
    def _check(scope: Any, state: dict[str, Any]) -> None:
        status = state["status"]
        key = route_key(scope.get("method", ""), scope.get("route"))
        if key is None:
            return
        body = json.loads(bytes(state["body"])) if state["body"] else None
        if 200 <= status < 300:
            record(key, status, body)
        elif status >= 400 and body is not None:
            _charge(answer_check().check_error(key, status, body))

    @staticmethod
    def _check_media(scope: Any, state: dict[str, Any]) -> None:
        status = state["status"]
        if not 200 <= status < 300:
            return
        key = route_key(scope.get("method", ""), scope.get("route"))
        if key is None:
            return
        if status == 204:  # no body: the route must say it answers none (round-1 nit)
            _charge(answer_check().check_no_body(key))
        else:
            _charge(answer_check().check_media(key, status, state["media"]))


ORIGINAL_BUILD: Callable[..., Any] | None = None


def install() -> None:
    """Wrap every FastAPI app's middleware stack in :class:`ValidatingASGI` (idempotent)."""
    global ORIGINAL_BUILD
    from fastapi import FastAPI

    if getattr(FastAPI.build_middleware_stack, _INSTALLED, False):
        return
    original = FastAPI.build_middleware_stack
    ORIGINAL_BUILD = original

    def build_middleware_stack(self: Any) -> Any:
        return ValidatingASGI(original(self))

    setattr(build_middleware_stack, _INSTALLED, True)
    FastAPI.build_middleware_stack = build_middleware_stack  # type: ignore[method-assign]


def installed() -> bool:
    from fastapi import FastAPI

    return bool(getattr(FastAPI.build_middleware_stack, _INSTALLED, False))


# -- pytest hooks ---------------------------------------------------------------------------------


def pytest_configure(config: pytest.Config) -> None:
    install()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    FAILURES.clear()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    outcome = yield
    if call.when not in ("call", "teardown") or not FAILURES:
        return
    failures = list(FAILURES)
    FAILURES.clear()
    for failure in failures:
        SESSION.setdefault("by_test", []).append((item.nodeid, str(failure)))
    report = outcome.get_result()
    if report.passed:
        lines = "\n".join(f"  {f}" for f in failures)
        report.outcome = "failed"
        report.longrepr = f"{len(failures)} answer(s) off the contract (FR-023.12):\n{lines}"


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    directory = os.environ.get(REPORT_DIR_VARIABLE)
    if not directory or not (SESSION["keys"] or SESSION.get("by_test")):
        return
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    path = Path(directory) / f"answers-{worker}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as out:
        for nodeid, text in SESSION.get("by_test", []):
            out.write(json.dumps({"kind": "violation", "test": nodeid, "text": text}) + "\n")
        for where, keys in sorted(SESSION["keys"].items()):
            count = SESSION["answers"].get(where, 0)
            row = {"kind": "keys", "route": where, "keys": sorted(keys), "answers": count}
            out.write(json.dumps(row) + "\n")
        for where, shape in sorted(SESSION.get("shapes", {}).items()):
            out.write(json.dumps({"kind": "shape", "route": where, "shape": shape}) + "\n")
