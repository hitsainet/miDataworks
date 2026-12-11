"""MCP gap W3-a (2026-11-26): a run's kept and discarded records per template and per genre.

FU-7a's W3 check "every genre kept at least 60%" (run ``gr_1690e5b52ea8de05f01446cb``) took eight
pages of ``dataworks_get_generation_records`` (about 240 KB of full text each), joined by hand on
``template_id`` against the input version's genre cross-tab. ``GET /generation-runs/{id}/breakdown``
and ``dataworks_get_generation_breakdown`` answer it in one read, with no row text.

The fixtures do not agree by construction: two genres share ONE template, so the per-genre counts
can only come from each record's seed row, never from inverting the template map. The expected
numbers are computed here from the plan rows and the fake miServer's scripted answers, not read back
from the code under test. Driven over REST and through the PRODUCTION MCP registry.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests.integration.behaviour.test_carrier_modes import (
    SLOT_PROMPT,
    expected_slots,
    model_route,
    plan_rows,
    run_body,
    slot_answer,
    started,
    template,
)
from tests.integration.behaviour.test_carrier_plan_build import plan_version
from tests.support.generation_fixtures import (
    Gen,
    make_version,
    respond_template,
    version_table,
)
from tests.support.generation_fixtures import run_body as standard_body
from tests.support.mcp_live import call, production_mcp, refusal_of
from tests.support.operator_build_driver import RealDriver

RUNS = "/api/v1/generation-runs"
TOOL = "dataworks_get_generation_breakdown"


def expected_counts(outcomes: list[str]) -> dict[str, Any]:
    """``expected_slots`` answers per record -> the counts a group should report."""
    tally = Counter(outcomes)
    records = len(outcomes)
    reasons = {k: v for k, v in sorted(tally.items()) if k != "generated"}
    return {
        "records": records,
        "generated": tally["generated"],
        "discarded": records - tally["generated"],
        "skipped": 0,
        "kept_share": round(tally["generated"] / records, 4),
        "reasons": reasons,
    }


def counts_of(row: dict[str, Any]) -> dict[str, Any]:
    return {
        k: row[k] for k in ("records", "generated", "discarded", "skipped", "kept_share", "reasons")
    }


async def carrier_run(
    client: httpx.AsyncClient, gen: Gen, driver: RealDriver, data_dir: Path
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    plan = await plan_version(client, driver, data_dir, "fixture-alpha", 120)
    rows = model_route(plan_rows(data_dir, plan))
    genres = sorted({str(r["genre"]) for r in rows})
    assert len(genres) >= 3, genres
    shared = await template(client, "w3a-shared", {"prompt": SLOT_PROMPT})
    mapping: dict[str, Any] = {"column": "genre", "templates": {}}
    for genre in plan["behaviour_configuration"]["vocabulary"]["genres"]:
        # The first two genres share a template: by-template cannot be read as by-genre.
        mapping["templates"][genre] = (
            shared
            if genre in genres[:2]
            else await template(client, f"w3a-{genre}", {"prompt": SLOT_PROMPT})
        )
    gen.fake.gen_answer = slot_answer
    run = await started(client, run_body(plan, mapping, "carrier_slot"))
    done = gen.run_until_done(run["id"])
    assert done.state == "completed", done.error
    return run, rows, mapping


async def test_carrier_breakdown_by_genre_and_template_over_rest_and_mcp(
    client: httpx.AsyncClient,
    gen: Gen,
    driver: RealDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, rows, mapping = await carrier_run(client, gen, driver, data_dir)
    response = await client.get(f"{RUNS}/{run['id']}/breakdown")
    assert response.status_code == 200, response.text
    got = response.json()
    assert got["column"] == "genre" and got["column_read_from"] == "seeds"
    assert got["by_value_note"] is None

    by_genre: dict[str, list[str]] = defaultdict(list)
    by_template: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        outcome = expected_slots(str(row["carrier_id"]))
        by_genre[str(row["genre"])].append(outcome)
        by_template[mapping["templates"][str(row["genre"])]].append(outcome)

    assert [r["value"] for r in got["by_value"]] == sorted(by_genre)
    for entry in got["by_value"]:
        assert entry["stage"] == "respond"
        assert counts_of(entry) == expected_counts(by_genre[entry["value"]]), entry["value"]
    assert {r["template_id"] for r in got["by_template"]} == set(by_template)
    for entry in got["by_template"]:
        assert counts_of(entry) == expected_counts(by_template[entry["template_id"]])
        assert entry["template_name"] and entry["template_version"] == 1
    shared = next(r for r in got["by_template"] if r["template_name"] == "w3a-shared")
    shared_genres = sorted({str(r["genre"]) for r in rows})[:2]
    assert shared["records"] == sum(len(by_genre[g]) for g in shared_genres)

    # The totals agree with the run's own counts.
    detail = (await client.get(f"{RUNS}/{run['id']}")).json()
    assert sum(r["generated"] for r in got["by_value"]) == detail["counts"]["respond:generated"]
    assert sum(r["discarded"] for r in got["by_template"]) == detail["counts"]["respond:discarded"]
    for reason in ("slot_missing", "slot_repeated"):
        assert sum(r["reasons"].get(reason, 0) for r in got["by_value"]) == (
            detail["counts"][f"reason:{reason}"]
        )
    # No row text: neither a carrier nor its prompt is in the answer.
    blob = json.dumps(got)
    assert run["slot_token"] not in blob and "Carrier" not in blob and "Before" not in blob

    # Another column the seeds hold, by name.
    placement = await client.get(f"{RUNS}/{run['id']}/breakdown", params={"column": "placement"})
    assert placement.status_code == 200, placement.text
    by_placement: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        by_placement[str(row["placement"])].append(expected_slots(str(row["carrier_id"])))
    assert {r["value"]: counts_of(r) for r in placement.json()["by_value"]} == {
        k: expected_counts(v) for k, v in by_placement.items()
    }

    # The same answer through the PRODUCTION MCP registry: present, read-only, one GET.
    mcp, tool_client = production_mcp(monkeypatch)
    tools = {t.name: t for t in mcp._tool_manager.list_tools()}  # noqa: SLF001
    assert TOOL in tools
    assert tools[TOOL].annotations is not None
    assert tools[TOOL].annotations.read_only_hint is True
    gets: list[tuple[str, dict[str, Any]]] = []
    original = tool_client.get

    async def recorded(path: str, **params: Any) -> Any:
        gets.append((path, params))
        return await original(path, **params)

    monkeypatch.setattr(tool_client, "get", recorded)
    via = await call(mcp, TOOL, {"run_id": run["id"]})
    assert via.structured_content == got
    assert gets == [(f"/generation-runs/{run['id']}/breakdown", {"column": None})]
    named = await call(mcp, TOOL, {"run_id": run["id"], "column": "placement"})
    assert named.structured_content == placement.json()
    assert gets[1] == (f"/generation-runs/{run['id']}/breakdown", {"column": "placement"})
    with pytest.raises(ToolError) as unknown:
        await call(mcp, TOOL, {"run_id": run["id"], "column": "no_such_column"})
    code, status, details = refusal_of(unknown.value)
    assert (code, status, details["column"]) == ("column_unknown", 422, "no_such_column")
    assert len(gets) == 3


async def test_a_standard_run_reads_a_column_its_seeds_lack_from_the_input_version(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    """A standard run's seeds carry only the columns its templates read; a genre column of the
    input version is read by each seed's row key. Without a column it counts by template only."""
    train = [f"seed question {i:02d}" for i in range(9)]
    genres = ["chat", "email", "code"] * 3
    test_rows = ("held-out question one", "held-out two")
    table = version_table(train, test_rows, extra={"genre": genres + ["chat", "email"]})
    version = make_version(table)
    template_id = await respond_template(client)
    response = await client.post(
        RUNS, json=standard_body(version, template_id, sample_size=len(train))
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    assert gen.run_until_done(run_id).state == "completed"

    plain = (await client.get(f"{RUNS}/{run_id}/breakdown")).json()
    assert plain["column"] is None and plain["by_value"] is None and plain["by_value_note"]
    (only,) = plain["by_template"]
    assert (only["template_id"], only["records"], only["generated"]) == (template_id, 9, 9)

    got = await client.get(f"{RUNS}/{run_id}/breakdown", params={"column": "genre"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["column_read_from"] == "input_version"
    assert {r["value"]: (r["records"], r["generated"]) for r in body["by_value"]} == {
        "chat": (3, 3),
        "code": (3, 3),
        "email": (3, 3),
    }
    missing = await client.get(f"{RUNS}/{run_id}/breakdown", params={"column": "nope"})
    assert missing.status_code == 422, missing.text
    assert missing.json()["error"]["code"] == "column_unknown"
