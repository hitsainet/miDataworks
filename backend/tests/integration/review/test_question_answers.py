"""An audit drawn with a QUESTION on a version no run labels has no model label to accept: the
reviewer's answer is the decision (2026-12-26: 100 answers were stored as label-less accepts)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from tests.support.calibration_fixtures import make_version

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}


async def _question_audit(client: httpx.AsyncClient, data_dir: Path) -> tuple[str, list[Any]]:
    version = make_version(data_dir, [{"text": f"t{i}"} for i in range(80)])
    r = await client.post(
        f"/api/v1/versions/{version}/audit", json={"question": "Is this positive?", "size": 50}
    )
    assert r.status_code == 201, r.text
    queue_id = r.json()["queue_id"]
    items = (await client.get(f"/api/v1/review-queues/{queue_id}/items?limit=200")).json()["items"]
    assert items and all((i["model_snapshot"] or {}).get("label") is None for i in items)
    return queue_id, items


async def test_accept_on_a_row_with_no_model_label_is_refused_and_writes_nothing(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path
) -> None:
    queue_id, items = await _question_audit(client, data_dir)
    for headers in ({}, AGENT):
        r = await client.post(
            f"/api/v1/review-items/{items[0]['id']}/decisions",
            json={"decision": "accept"},
            headers=headers,
        )
        assert r.status_code == 422, r.text
        err = r.json()["error"]
        assert err["code"] == "NO_MODEL_LABEL" and "Record your answer" in err["message"]
    assert (await client.get(f"/api/v1/review-items/{items[0]['id']}/decisions")).json() == []
    assert (await client.get(f"/api/v1/review-queues/{queue_id}")).json()["decided"] == 0


async def test_the_chosen_answer_is_stored_without_a_reason_and_reads_back(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path
) -> None:
    queue_id, items = await _question_audit(client, data_dir)
    queue = (await client.get(f"/api/v1/review-queues/{queue_id}")).json()
    negative = queue["label_set"][-1]
    r = await client.post(
        f"/api/v1/review-items/{items[0]['id']}/decisions",
        json={"decision": "override", "override_label": negative},
    )
    assert r.status_code == 201, r.text
    assert r.json()["override_label"] == negative and r.json()["recorded_label"] == negative
    history = (await client.get(f"/api/v1/review-items/{items[0]['id']}/decisions")).json()
    assert [h["recorded_label"] for h in history] == [negative]
    page = (await client.get(f"/api/v1/review-queues/{queue_id}/items?limit=200")).json()["items"]
    assert page[0]["latest_decision"]["recorded_label"] == negative
    after = (await client.get(f"/api/v1/review-queues/{queue_id}")).json()
    assert after["recorded_answers"] == {negative: 1}
