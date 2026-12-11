"""The permanent UI/MCP parity guard (ENH-014 PW0, BRD D15; miDataworks' share).

Every served write route needs BOTH sides: a mounted UI call (the generated index
``frontend/parity/ui-call-index.json``) and a tool on the DEPLOYED MCP registry. A side that is
missing fails, unless a code-backed exemption (``tests/support/parity/exemptions.py``) or a row of
the shrinking baseline (``tests/support/parity/baseline.py``) holds it. PATCH and PUT routes are
checked field by field. The computation is ``tests/support/parity/compute.py``.

Failures are kept apart (FR-9), each line naming the route, side, field, call site or tool, and
the fixes (FR-24):

1. **GAP**: a missing side with no exemption and no baseline row.
2. **CONTRADICTION**: an exemption or baseline row for a side that is present.
3. **STALE**: a record for a route, field or side that does not exist.

Exemptions are believed only after their backing is driven (FR-12 to FR-15). The baseline is held
three ways (FR-16) and its emptiness is asserted from the start as a strict expected failure
(FR-18). Re-seal steps: ``tests/support/parity/baseline.py``.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.support import siblings
from tests.support.parity import baseline as bl
from tests.support.parity import compute
from tests.support.parity.drives import COVERED_DRIVES
from tests.support.parity.exemptions import EXEMPTIONS
from tests.support.parity.records import (
    BaselineRow,
    Covered,
    Decision,
    Exemption,
    Internal,
    OperatorOnly,
    baseline_problems,
    exemption_problems,
)
from tests.support.source_tree import REPO, mirror_snapshot, stripped_by_mirror

#: The sealed origin of the baseline (Q-C1 (a)). Written ONLY by backend/scripts/parity_baseline.py
#: --write, together with tests/support/parity/baseline_origin.json, in one visible diff.
ORIGIN_SHA256 = "37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570"
ORIGIN_ROWS = 0

PADR = "0xcc/adrs/000_PADR|miDataworks.md"
AGENT = {"X-Dataworks-Agent": "agent:parity-guard"}
#: The table that logs every agent request (refused ones too); the one row an agent's refusal adds.
REQUEST_LOG = "dw_agent_requests"
#: Known-true values the inputs must show before any comparison (FR-20).
KNOWN_ROUTE = ("POST", "/api/v1/datasets")
KNOWN_TOOL = "dataworks_create_dataset"
KNOWN_CLIENT = "datasetsApi.create"


@pytest.fixture(scope="module")
def parity() -> compute.Parity:
    return compute.live()


def lines(parity: compute.Parity, kind: str) -> list[str]:
    return [f.line() for f in parity.findings if f.kind == kind]


def assert_can_see(p: compute.Parity) -> None:
    """FR-20 (memory ``source-scrape-guards-fail-open``): an input that reads empty is a failure,
    never a pass."""
    assert len(p.writes) > 100 and KNOWN_ROUTE in p.writes, (
        f"CANNOT SEE the route table: {len(p.writes)} write routes, {KNOWN_ROUTE} "
        f"{'present' if KNOWN_ROUTE in p.writes else 'absent'}"
    )
    assert KNOWN_TOOL in p.registered and KNOWN_TOOL in p.mcp.tools.get(KNOWN_ROUTE, ()), (
        f"CANNOT SEE the MCP registry: {len(p.registered)} tools; {KNOWN_TOOL} does not reach "
        f"{KNOWN_ROUTE}"
    )
    clients = {e["client"] for e in p.ui.calls.get(KNOWN_ROUTE, [])}
    assert KNOWN_CLIENT in clients, (
        f"CANNOT SEE the UI call index: {sum(map(len, p.ui.calls.values()))} calls; no mounted "
        f"{KNOWN_CLIENT} reaches {KNOWN_ROUTE}"
    )


# ---- FR-20: the guard can see ----------------------------------------------------------------


class TestTheGuardCanSee:
    def test_every_input_shows_a_known_value(self, parity) -> None:
        assert_can_see(parity)

    def test_an_empty_index_cannot_see(self, parity) -> None:
        p = compute.compute(
            list(EXEMPTIONS),
            bl.rows(),
            served=parity.served,
            index={"calls": []},
            registered=parity.registered,
            mcp=parity.mcp,
        )
        with pytest.raises(AssertionError, match="CANNOT SEE the UI call index"):
            assert_can_see(p)

    def test_an_empty_registry_cannot_see(self, parity) -> None:
        p = compute.compute(
            list(EXEMPTIONS),
            bl.rows(),
            served=parity.served,
            index=compute.load_index(),
            registered=set(),
        )
        with pytest.raises(AssertionError, match="CANNOT SEE the MCP registry"):
            assert_can_see(p)

    def test_an_empty_route_table_cannot_see(self) -> None:
        p = compute.compute(
            list(EXEMPTIONS), bl.rows(), served={}, index=compute.load_index(), registered=set()
        )
        with pytest.raises(AssertionError, match="CANNOT SEE the route table"):
            assert_can_see(p)


# ---- FR-1: the route table ---------------------------------------------------------------------


def contract_mismatch(writes: set[tuple[str, str]], contract: set[tuple[str, str]]) -> list[str]:
    return [f"served, not in the answers contract: {r}" for r in sorted(writes - contract)] + [
        f"in the answers contract, not served: {r}" for r in sorted(contract - writes)
    ]


class TestTheRouteTable:
    def test_the_live_write_routes_equal_the_answers_contract(self, parity) -> None:
        problems = contract_mismatch(set(parity.writes), compute.answers_write_keys())
        assert not problems, problems

    def test_a_route_dropped_from_a_copy_of_the_contract_is_named(self, parity, tmp_path) -> None:
        contract = json.loads(compute.ANSWERS_PATH.read_text())
        dropped = "POST /api/v1/datasets"
        assert dropped in contract["responses"]
        del contract["responses"][dropped]
        copy = tmp_path / "answers.json"
        copy.write_text(json.dumps(contract))
        problems = contract_mismatch(set(parity.writes), compute.answers_write_keys(copy))
        assert problems == ["served, not in the answers contract: ('POST', '/api/v1/datasets')"]

    def test_a_write_route_with_neither_side_is_two_gaps(self, parity) -> None:
        served = dict(parity.served)
        served[("POST", "/api/v1/parity-dummy")] = {
            "_template": "/api/v1/parity-dummy",
            "_openapi": {},
        }
        p = compute.compute(
            list(EXEMPTIONS),
            bl.rows(),
            served=served,
            index=compute.load_index(),
            registered=parity.registered,
            mcp=parity.mcp,
        )
        gaps = [f for f in p.findings if f.kind == "gap" and f.path == "/api/v1/parity-dummy"]
        assert sorted(f.side for f in gaps) == ["mcp", "ui"]


# ---- FR-9, FR-10, FR-24: the two-side rule ---------------------------------------------------


class TestTheTwoSideRule:
    def test_every_write_route_has_both_sides_or_a_record(self, parity) -> None:
        gaps = lines(parity, "gap")
        assert not gaps, "UI/MCP PARITY GAPS:\n" + "\n".join(gaps)

    def test_no_record_holds_a_side_that_is_present(self, parity) -> None:
        found = lines(parity, "contradiction")
        assert not found, "CONTRADICTIONS (a closed gap keeps its record):\n" + "\n".join(found)

    def test_no_record_names_a_route_field_or_side_that_does_not_exist(self, parity) -> None:
        found = lines(parity, "stale") + lines(parity, "duplicate")
        assert not found, "STALE OR DUPLICATE RECORDS:\n" + "\n".join(found)

    def test_every_patch_and_put_body_is_readable(self, parity) -> None:
        found = lines(parity, "unresolved")
        assert not found, "\n".join(found)

    def test_fields_are_checked_on_patch_and_put_routes(self, parity) -> None:
        route = ("PATCH", "/api/v1/detector-sets/{}")
        assert {"roles", "behaviour_key"} <= parity.ui.fields[route]
        assert {"description", "roles", "borrows_from_set_id"} <= parity.mcp.fields[route]
        checked = {k for k in parity.missing | parity.present if k[:2] == route and k[2]}
        assert len(checked) >= 2 * 8, checked

    @pytest.mark.parametrize(
        ("kind", "needle"),
        [
            ("gap", "add the missing side"),
            ("contradiction", "remove its exemption or baseline row"),
            ("stale", "remove the record"),
            ("duplicate", "keep one record"),
            ("unresolved", "npm run parity:index"),
        ],
    )
    def test_each_failure_names_route_side_field_and_its_fix(self, kind, needle) -> None:
        text = compute.Finding(kind, "PATCH", "/api/v1/x/{}", "name", "ui", "at src/a.ts:3").line()
        assert text.startswith(f"[{kind.upper()}] PATCH /api/v1/x/{{}} field 'name' side=ui")
        assert "src/a.ts:3" in text and needle in text


# ---- FR-6, FR-8: the UI side ------------------------------------------------------------------


class TestTheUiSide:
    def test_the_index_is_the_generators(self) -> None:
        index = compute.load_index()
        assert index["format"] == compute.INDEX_FORMAT
        assert index["generator"] == "frontend/scripts/parity/ui-call-index.mjs"
        assert index["entry"] == "src/main.tsx"

    def test_every_call_site_is_resolved(self) -> None:
        unresolved = compute.load_index()["unresolved"]
        assert not unresolved, (
            "UNRESOLVED UI CALL SITES (reshape each so the generator can read its method and "
            f"path, then run npm run parity:index): {unresolved}"
        )

    def test_every_ui_call_reaches_a_served_route(self, parity) -> None:
        bad = [
            f"{e['method']} {e['path']} at {e['site']} ({e['client']})" for e in parity.ui.unmatched
        ]
        assert not bad, "UI CALLS TO NO SERVED ROUTE (method or path wrong, FR-8): " + "; ".join(
            bad
        )

    def test_a_method_flip_is_a_call_to_no_route(self, parity) -> None:
        index = compute.load_index()
        flipped = [dict(e) for e in index["calls"]]
        target = next(
            e for e in flipped if (e["method"], e["path"]) == ("PATCH", "/api/v1/datasets/{}")
        )
        target["method"] = "PUT"
        side = compute.ui_side({"calls": flipped}, parity.served)
        assert [(e["method"], e["site"]) for e in side.unmatched] == [("PUT", target["site"])]

    def test_no_socket_emit_carries_a_write(self) -> None:
        events = {s["event"] for s in compute.load_index()["sockets"]}
        assert events <= {"subscribe", "unsubscribe"}, events


# ---- FR-2, FR-4, FR-5: the MCP side -----------------------------------------------------------


class TestTheMcpSide:
    def test_the_registry_is_the_deployed_one(self, parity) -> None:
        from src.mcp_server.config import DEFAULT_CATEGORIES

        manifest = compute.manifest_categories()
        assert manifest, "k8s/base/mcp.yaml sets no MCP_TOOL_CATEGORIES; CANNOT SEE the deployment"
        deployed = compute.deployed_categories()
        assert deployed == set(DEFAULT_CATEGORIES.split(",")) & manifest
        assert parity.registered == compute.deployed_registry(deployed)

    def test_every_recorded_call_is_the_documented_one(self, parity) -> None:
        assert not parity.mcp.problems, parity.mcp.problems

    def test_a_category_off_in_the_manifest_does_not_count(self, parity, tmp_path) -> None:
        text = compute.MANIFEST_PATH.read_text()
        assert ",settings" in text
        copy = tmp_path / "mcp.yaml"
        copy.write_text(text.replace(",settings", ""))
        deployed = compute.deployed_categories(copy)
        assert "settings" not in deployed and "datasets" in deployed
        p = compute.compute(
            list(EXEMPTIONS),
            bl.rows(),
            served=parity.served,
            index=compute.load_index(),
            registered=compute.deployed_registry(deployed),
        )
        lost = {(f.method, f.path) for f in p.findings if f.kind == "gap" and f.side == "mcp"}
        assert ("POST", "/api/v1/jobs/{}/cancel") not in lost  # core stays on
        assert ("PUT", "/api/v1/settings/shortcut-level") in lost or (
            "PUT",
            "/api/v1/endpoint-roles/{}",
        ) in lost, lost

    def test_miassist_never_counts(self, parity) -> None:
        # D15b: nothing the guard reads is a miAssist checkout, and coverage comes only from this
        # app's registry: a route reached only by a name outside it is a gap.
        for path in (compute.INDEX_PATH, compute.ANSWERS_PATH, compute.MANIFEST_PATH):
            assert "miassist" not in str(path).lower()
        served = {("POST", "/api/v1/datasets"): parity.served[("POST", "/api/v1/datasets")]}
        p = compute.compute(
            [],
            [],
            served=served,
            index={"calls": []},
            registered=set(parity.registered),
            expected_calls={"miassist_dataset_build": ("POST", "/datasets", {}, {"json_body": {}})},
            extra_calls={},
        )
        assert ("POST", "/api/v1/datasets", None, "mcp") in p.missing


# ---- FR-11, FR-17: the records ------------------------------------------------------------------


_GOOD = Exemption(
    "POST",
    "/api/v1/purge",
    None,
    "mcp",
    "OPERATOR_ONLY",
    OperatorOnly("agent_forbidden", "/api/v1/purge"),
    "operator-only delete",
    "sweep miDataworks 95",
)


class TestTheRecords:
    def test_every_exemption_is_complete(self) -> None:
        problems = [p for e in EXEMPTIONS for p in exemption_problems(e)]
        assert not problems, problems

    def test_every_baseline_row_is_complete_and_reconciled(self) -> None:
        problems = [p for r in bl.rows() for p in baseline_problems(r)]
        assert not problems, problems

    @pytest.mark.parametrize(
        ("change", "needle"),
        [
            ({"kind": None}, "kind None"),
            ({"kind": "ADMIN"}, "kind 'ADMIN'"),
            ({"backing": None}, "needs a OperatorOnly backing"),
            ({"backing": Decision("PD-1")}, "needs a OperatorOnly backing"),
            ({"source": ""}, "source must be"),
            ({"reason": ""}, "reason is missing"),
            ({"side": "both"}, "side 'both'"),
            ({"field": "name"}, "only PATCH and PUT"),
        ],
    )
    def test_an_incomplete_exemption_is_refused(self, change, needle) -> None:
        bad = Exemption(**{**_GOOD.__dict__, **change})
        assert any(needle in p for p in exemption_problems(bad)), exemption_problems(bad)

    def test_a_reason_only_exemption_is_refused(self) -> None:
        bad = Exemption(
            "POST", "/api/v1/purge", None, "mcp", None, None, "operator housekeeping", ""
        )
        assert len(exemption_problems(bad)) >= 3

    def test_a_baseline_row_without_a_reconciled_source_is_refused(self) -> None:
        row = BaselineRow("POST", "/api/v1/x", None, "ui", "PW2", "tracked debt")
        assert any("source must be" in p for p in baseline_problems(row))
        row = BaselineRow("POST", "/api/v1/x", None, "ui", "PW9", "sweep miDataworks 1")
        assert any("wave 'PW9'" in p for p in baseline_problems(row))


# ---- FR-12: OPERATOR_ONLY is driven -----------------------------------------------------------


def _resolve(target: str) -> tuple[Any, str, Any]:
    module_name, _, attr_path = target.partition(":")
    owner: Any = importlib.import_module(module_name)
    *parents, name = attr_path.split(".")
    for part in parents:
        owner = getattr(owner, part)
    return owner, name, inspect.getattr_static(owner, name)


class _Reached(Exception):
    pass


def install_recorder(monkeypatch, target: str) -> list[inspect.BoundArguments]:
    """Replace ``module:attr`` with an async recorder that stops the request there."""
    owner, name, raw = _resolve(target)
    func = raw.__func__ if isinstance(raw, (staticmethod, classmethod)) else raw
    signature = inspect.signature(func)
    calls: list[inspect.BoundArguments] = []

    async def recorder(*args: Any, **kwargs: Any) -> Any:
        calls.append(signature.bind(*args, **kwargs))
        raise _Reached(target)

    replacement: Any = recorder
    if isinstance(raw, staticmethod):
        replacement = staticmethod(recorder)
    elif isinstance(raw, classmethod):
        replacement = classmethod(recorder)
    monkeypatch.setattr(owner, name, replacement)
    return calls


def _row_counts() -> dict[str, int]:
    from sqlalchemy import text

    from src.core.database import Base, get_sync_engine

    with get_sync_engine().connect() as conn:
        return {
            t.name: conn.execute(text(f'SELECT count(*) FROM "{t.name}"')).scalar_one()
            for t in Base.metadata.sorted_tables
        }


_OPERATOR_ONLY = [e for e in EXEMPTIONS if e.kind == "OPERATOR_ONLY"]


class TestOperatorOnlyIsDriven:
    @pytest.mark.parametrize("record", _OPERATOR_ONLY, ids=lambda e: f"{e.method} {e.path}")
    async def test_the_route_refuses_an_agent_before_its_service(
        self, record: Exemption, client, monkeypatch, parity
    ) -> None:
        backing: OperatorOnly = record.backing
        assert compute.match_route(
            record.method, backing.concrete_path.split("?")[0], parity.served
        ) == (
            record.method,
            record.path,
        ), "the backing's concrete path does not reach the exempt route"
        calls = install_recorder(monkeypatch, backing.service)
        before = _row_counts()
        kwargs: dict[str, Any] = {"headers": AGENT}
        if backing.body is not None:
            kwargs["json"] = backing.body
        response = await client.request(record.method, backing.concrete_path, **kwargs)
        assert response.status_code == backing.status, (record.path, response.text)
        assert response.json()["error"]["code"] == backing.code, response.text
        assert calls == [], f"{backing.service} ran for an agent"
        after = _row_counts()
        # The agent-request log records every agent request, refused ones included (that is the
        # audit trail); nothing else may change.
        assert after.pop(REQUEST_LOG) == before.pop(REQUEST_LOG) + 1, "the refusal was not logged"
        assert after == before, "an agent's refused request changed a row"

    def test_every_operator_only_record_names_a_service(self) -> None:
        for record in _OPERATOR_ONLY:
            _resolve(record.backing.service)  # raises when the function moved


# ---- FR-13: INTERNAL proves its caller --------------------------------------------------------


def _ast_calls(path: Path, function: str) -> list[tuple[str, str]]:
    """``(METHOD, normalised path)`` of every HTTP call in ``Class.method`` (or ``function``) of a
    Python file, by AST: a call whose first two arguments are a method literal and a path literal
    or f-string under ``/api/``."""
    tree = ast.parse(path.read_text())
    cls, _, name = function.rpartition(".")
    scope: Any = tree
    if cls:
        scope = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls)
    fn = next(
        n
        for n in ast.walk(scope)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    out: list[tuple[str, str]] = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call) or len(node.args) < 2:
            continue
        method, target = node.args[0], node.args[1]
        if not (isinstance(method, ast.Constant) and isinstance(method.value, str)):
            continue
        if isinstance(target, ast.Constant) and isinstance(target.value, str):
            text = target.value
        elif isinstance(target, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in target.values)
        else:
            continue
        if method.value.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE") and text.startswith(
            "/api/"
        ):
            out.append((method.value.upper(), compute.normalise(text.split("?")[0])))
    return out


_INTERNAL = [e for e in EXEMPTIONS if e.kind == "INTERNAL"]


class TestInternalCallers:
    @pytest.mark.parametrize("record", _INTERNAL, ids=lambda e: f"{e.method} {e.path} {e.side}")
    def test_the_named_caller_makes_the_call(self, record: Exemption, parity) -> None:
        backing: Internal = record.backing
        repo, path, function = backing.caller.split(":")
        route = (record.method, record.path)
        if backing.proof == "ui-index":
            assert repo == "miDataworks" and path.startswith("frontend/")
            mounted = [
                e
                for e in parity.ui.calls.get(route, [])
                if e["client"] == function
                and e["site"].startswith(path.removeprefix("frontend/") + ":")
            ]
            assert len(mounted) == 1, (
                f"{function} ({path}) has {len(mounted)} MOUNTED call(s) to {route} in the UI call "
                "index; the INTERNAL caller must make exactly one"
            )
            return
        assert backing.proof == "ast", backing.proof
        root = REPO if repo == "miDataworks" else siblings.sibling_repo(repo)
        source = root / path
        if not source.is_file():
            siblings.absent(
                f"{repo} is not checked out at {root}; the INTERNAL caller {backing.caller} is unchecked"
            )
        calls = [c for c in _ast_calls(source, function) if c == route]
        assert len(calls) == 1, f"{backing.caller} makes {len(calls)} call(s) to {route}, not one"


# ---- FR-14: COVERED proves its twin -----------------------------------------------------------


def _arg(bound: inspect.BoundArguments, dotted: str) -> Any:
    head, *rest = dotted.split(".")
    value = bound.arguments[head]
    for part in rest:
        value = getattr(value, part)
    return value


_COVERED = [e for e in EXEMPTIONS if e.kind == "COVERED"]


class TestCoveredTwins:
    @pytest.mark.parametrize("record", _COVERED, ids=lambda e: f"{e.method} {e.path} {e.side}")
    async def test_both_routes_reach_one_service_with_equal_arguments(
        self, record: Exemption, client, operator_name, monkeypatch, parity
    ) -> None:
        backing: Covered = record.backing
        twin = (backing.twin_method, backing.twin_path)
        assert twin in parity.writes, f"the twin {twin} is not served"
        twin_has = parity.ui.calls if record.side == "ui" else parity.mcp.tools
        assert twin in twin_has, f"the twin {twin} lacks the {record.side} side it lends"
        exempt_request, twin_request = await COVERED_DRIVES[backing.drive](client, monkeypatch)
        calls = install_recorder(monkeypatch, backing.service)
        for label, send in (("exempt route", exempt_request), ("twin", twin_request)):
            before = len(calls)
            response = await send()
            assert len(calls) == before + 1, (
                f"the {label} reached {backing.service} {len(calls) - before} times "
                f"(answered {response.status_code}: {response.text[:300]})"
            )
        first, second = calls
        for name in backing.same:
            assert _arg(first, name) == _arg(second, name), (
                name,
                _arg(first, name),
                _arg(second, name),
            )


# ---- FR-15: DECISION resolves -------------------------------------------------------------------


def _decision_rows(text: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"^\|\s*(PD-\d+)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)\|\s*$", line)
        if match:
            rows[match.group(1)] = match.group(3)
    return rows


def padr_text() -> str:
    path = REPO / PADR
    if not path.exists():
        assert not siblings.required(), (
            f"{PADR} is missing and MIDATAWORKS_REQUIRE_CROSS_REPO_CHECKS=1: the DECISION "
            "backings cannot be checked"
        )
        assert stripped_by_mirror(PADR) and mirror_snapshot(
            REPO
        ), f"{PADR} is missing from a tree that is not the mirror snapshot; this is a failure"
        pytest.skip(
            f"SOURCE-ONLY: {PADR} is stripped from the public mirror; DECISION backings run in private CI"
        )
    return path.read_text()


_DECISION = [e for e in EXEMPTIONS if e.kind == "DECISION"]


class TestDecisionsResolve:
    @pytest.mark.parametrize("record", _DECISION, ids=lambda e: f"{e.method} {e.path} {e.side}")
    def test_the_decision_is_a_dated_row_naming_the_route(self, record: Exemption) -> None:
        rows = _decision_rows(padr_text())
        backing: Decision = record.backing
        assert (
            backing.decision in rows
        ), f"{backing.decision} is not a dated row of {PADR}'s Parity decisions"
        assert (
            f"`{record.method} {record.path}`" in rows[backing.decision]
        ), f"{backing.decision} does not name `{record.method} {record.path}`"


# ---- FR-16, FR-18: the baseline only shrinks ----------------------------------------------------


def _base_ref() -> str | None:
    if os.environ.get("PARITY_BASE"):
        return os.environ["PARITY_BASE"]

    def git(*args: str) -> str | None:
        done = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None

    head = git("rev-parse", "HEAD")
    base = git("merge-base", "HEAD", "origin/main")
    if base and base != head:
        return base
    return git("rev-parse", "HEAD~1")


class TestTheBaseline:
    def test_the_origin_is_sealed(self) -> None:
        assert bl.origin_sha256() == ORIGIN_SHA256, (
            "baseline_origin.json changed without its pinned SHA-256: re-seal with "
            "backend/scripts/parity_baseline.py --write (one visible diff)"
        )
        assert len(bl.origin_rows()) == ORIGIN_ROWS

    def test_the_origin_file_is_its_own_canonical_form(self) -> None:
        assert bl.ORIGIN_FILE.read_bytes() == bl.origin_bytes(bl.origin_rows())

    def test_the_rows_are_a_subset_of_the_sealed_origin(self) -> None:
        extra = set(bl.BASELINE) - set(bl.origin_rows())
        assert (
            not extra
        ), f"BASELINE ROWS OUTSIDE THE SEALED ORIGIN (a new gap parked): {sorted(extra)}"

    def test_the_baseline_is_exactly_the_open_gaps(self, parity) -> None:
        open_gaps = set(compute.open_gaps(parity, list(EXEMPTIONS)))
        rows = {r.key for r in bl.rows()}
        assert rows == open_gaps, (
            sorted(rows - open_gaps, key=str),
            sorted(open_gaps - rows, key=str),
        )

    def test_the_baseline_does_not_grow_against_the_merge_base(self) -> None:
        base = _base_ref()
        if base is None:
            assert not siblings.required(), (
                "HISTORY: no parent or merge base, and MIDATAWORKS_REQUIRE_CROSS_REPO_CHECKS=1: the "
                "no-growth check cannot run (fetch the parent: actions/checkout fetch-depth 2)"
            )
            pytest.skip("HISTORY: no parent or merge base (the mirror is a parentless snapshot)")
        rel = bl.__file__.removeprefix(str(REPO) + "/")
        shown = subprocess.run(
            ["git", "show", f"{base}:{rel}"], cwd=REPO, capture_output=True, text=True
        )
        if shown.returncode != 0:
            exists = subprocess.run(["git", "cat-file", "-e", base], cwd=REPO, capture_output=True)
            if exists.returncode != 0:
                assert not siblings.required(), f"HISTORY: {base} is not in this clone"
                pytest.skip(f"HISTORY: {base} is not in this clone (shallow history)")
            return  # this commit introduces the baseline: nothing to grow from
        grown = set(bl.BASELINE) - set(bl.parse_rows(shown.stdout))
        assert not grown, f"BASELINE ROWS ADDED SINCE {base[:12]}: {sorted(grown)}"

    def test_the_baseline_is_empty(self) -> None:
        """BR-3 / Q-C3 (a): miDataworks' baseline emptied with ENH-014 PW2 (2026-11-30), so the
        strict expected failure became this plain assertion: every write route has both sides or
        a code-backed exemption, and no gap may be parked again."""
        assert bl.BASELINE == ()


# ---- FR-19: the old ledger holds no write route -------------------------------------------------


class TestTheOldLedger:
    def test_route_exempt_holds_no_write_route(self) -> None:
        from tests.support.mcp_ledger import ROUTE_EXEMPT

        writes = sorted(k for k in ROUTE_EXEMPT if k[0] in compute.WRITE_METHODS)
        assert not writes, (
            "WRITE ROUTES IN mcp_ledger.ROUTE_EXEMPT: the parity guard owns them (Q-B4 (a)); move "
            f"each to tests/support/parity/exemptions.py or the baseline: {writes}"
        )
