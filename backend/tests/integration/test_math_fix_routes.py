"""``GET /api/v1/math-fixes/reruns`` and ``GET /api/v1/thresholds`` (027 FR-027.24, .25)."""

from __future__ import annotations

import httpx

from src.services import math_fixes, threshold_register


async def test_reruns_lists_every_kind(client: httpx.AsyncClient) -> None:
    resp = await client.get("/api/v1/math-fixes/reruns")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body["counts_by_kind"]) == set(math_fixes.kinds())
    assert body["total"] == sum(body["counts_by_kind"].values())
    assert (body["page"], body["limit"]) == (1, 50)


async def test_reruns_filters_and_refuses_an_unknown_kind(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/math-fixes/reruns", params={"kind": "leakage_report"})).json()
    assert set(body["counts_by_kind"]) == {"leakage_report"}
    bad = await client.get("/api/v1/math-fixes/reruns", params={"kind": "nope"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "rerun_kind_unknown"


async def test_thresholds_route_serves_the_register(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/thresholds")).json()
    assert [r["name"] for r in body["items"]] == [t.name for t in threshold_register.REGISTER]
    one = (
        await client.get("/api/v1/thresholds", params={"module": "services.calibration.constants"})
    ).json()["items"]
    assert one and {r["module"] for r in one} == {"services.calibration.constants"}
