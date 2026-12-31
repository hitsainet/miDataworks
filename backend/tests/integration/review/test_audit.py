"""The audit before export (006 FTASKS 9.1 – 9.5; FR-006.27 – FR-006.29)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.support.calibration_fixtures import make_run, make_version, row_key

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}


@pytest.fixture
def version_with_run(client: httpx.AsyncClient, data_dir: Path) -> tuple[str, str]:
    rows = [{"text": f"row {i}", "origin_tag": "gen" if i % 3 else "src"} for i in range(300)]
    version = make_version(data_dir, rows)
    run = make_run(version, {row_key(r["text"]): (i % 10) / 10 + 0.05 for i, r in enumerate(rows)})
    return version, run.id


async def draw(client: httpx.AsyncClient, version: str, **body: Any) -> httpx.Response:
    return await client.post(f"/api/v1/versions/{version}/audit", json=body)


async def draw_run(client: httpx.AsyncClient, vr: tuple[str, str], **body: Any) -> httpx.Response:
    return await draw(client, vr[0], label_run_id=vr[1], **body)


async def all_items(client: httpx.AsyncClient, queue_id: str) -> list[dict[str, Any]]:
    return list(
        (await client.get(f"/api/v1/review-queues/{queue_id}/items?limit=200")).json()["items"]
    )


def labelled(item: dict[str, Any]) -> bool:
    return (item["model_snapshot"] or {}).get("label") is not None


async def answer(client: httpx.AsyncClient, item: dict[str, Any], **kw: Any) -> httpx.Response:
    """Accept the model's label where there is one, else record an answer (an override)."""
    body: dict[str, Any] = (
        {"decision": "accept"}
        if labelled(item)
        else {"decision": "override", "override_label": "humorous"}
    )
    return await client.post(f"/api/v1/review-items/{item['id']}/decisions", json=body, **kw)


async def test_status_none_before_any_draw(
    client: httpx.AsyncClient, version_with_run: Any
) -> None:
    version, _ = version_with_run
    status = (await client.get(f"/api/v1/versions/{version}/audit")).json()
    assert status["state"] == "none" and status["result"] is None


async def test_default_draw_is_100_rows_stratified_by_label_and_band(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    version, run_id = version_with_run
    response = await draw_run(client, version_with_run, seed=3)
    assert response.status_code == 201, response.text
    status = response.json()
    assert status["state"] == "in_progress" and status["size"] == 100 and status["decided"] == 0
    assert status["strata"]["kind"] == "effective_label_x_probability_band"
    items = await all_items(client, status["queue_id"])
    assert len(items) == 100
    strata = {i["stratum"] for i in items}
    assert {"humorous|at_or_above", "not_humorous|at_or_below"} <= strata
    assert any(s.endswith("|excluded") for s in strata)


async def test_caller_strata_columns_are_accepted(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    version, _ = version_with_run
    status = (
        await draw_run(client, version_with_run, size=60, strata_columns=["origin_tag"], seed=1)
    ).json()
    items = await all_items(client, status["queue_id"])
    assert {i["stratum"] for i in items} == {'{"origin_tag":"gen"}', '{"origin_tag":"src"}'}
    assert status["strata"]["columns"] == ["origin_tag"]


@pytest.mark.parametrize("size", [49, 101])
async def test_size_out_of_range_is_refused_with_a_next_step(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any, size: int
) -> None:
    version, _ = version_with_run
    response = await draw_run(client, version_with_run, size=size)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "AUDIT_SIZE_OUT_OF_RANGE"
    assert "50 to 100" in error["message"] and "100 is the default" in error["message"]


async def test_the_operator_completes_it_and_the_result_counts(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    version, _ = version_with_run
    status = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    items = await all_items(client, status["queue_id"])
    for n, item in enumerate(items):
        if n == 0:
            body: dict[str, Any] = {
                "decision": "override",
                "override_label": "humorous",
                "reason": "x",
            }
        elif n == 1:
            body = {"decision": "flag", "reason": "unsure"}
        elif labelled(item):
            body = {"decision": "accept"}
        else:  # an excluded row has no model label to accept: the reviewer answers it
            body = {"decision": "override", "override_label": "not_humorous"}
        r = await client.post(f"/api/v1/review-items/{item['id']}/decisions", json=body)
        assert r.status_code == 201, r.text
    accepts = sum(1 for item in items[2:] if labelled(item))
    assert 0 < accepts < 48  # both paths are exercised
    done = (await client.get(f"/api/v1/versions/{version}/audit")).json()
    assert done["state"] == "complete"
    assert done["result"] == {
        "accept": accepts,
        "override": 1 + 48 - accepts,
        "flag": 1,
        "decided": 50,
        "size": 50,
        "agreement_share": accepts / 50,
    }
    queue = (await client.get(f"/api/v1/review-queues/{status['queue_id']}")).json()
    assert queue["state"] == "closed"
    assert queue["closed_at"] and queue["closed_by"] is None
    assert queue["close_reason"].startswith("audit complete")


async def test_an_agent_accept_on_the_last_row_leaves_it_in_progress(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    version, _ = version_with_run
    status = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    items = await all_items(client, status["queue_id"])
    last_item = next(i for i in reversed(items) if labelled(i))
    for item in items:
        if item is not last_item:
            assert (await answer(client, item)).status_code == 201
    last = await client.post(
        f"/api/v1/review-items/{last_item['id']}/decisions",
        json={"decision": "accept"},
        headers=AGENT,
    )
    assert last.status_code == 201
    now = (await client.get(f"/api/v1/versions/{version}/audit")).json()
    assert now["state"] == "in_progress" and now["decided"] == 49


async def test_a_redraw_supersedes_and_earlier_operator_decisions_count(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    version, _ = version_with_run
    first = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    items = await all_items(client, first["queue_id"])
    # accepts only: an answer on an excluded row changes its effective label, so its stratum
    for item in [i for i in items if labelled(i)][:10]:
        assert (await answer(client, item)).status_code == 201
    second = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    assert second["audit_id"] != first["audit_id"] and second["state"] == "in_progress"
    assert second["decided"] == 10  # the same seed draws the same rows; prior decisions count
    old_queue = (await client.get(f"/api/v1/review-queues/{first['queue_id']}")).json()
    assert old_queue["state"] == "closed"
    assert old_queue["closed_at"] and old_queue["close_reason"].startswith("audit superseded")
    status = (await client.get(f"/api/v1/versions/{version}/audit")).json()
    assert status["audit_id"] == second["audit_id"]


async def test_an_audit_without_a_question_source_is_refused(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path
) -> None:
    version = make_version(data_dir, [{"text": f"t{i}"} for i in range(80)])
    r = await draw(client, version)
    assert r.status_code == 422 and r.json()["error"]["code"] == "AUDIT_NEEDS_QUESTION"
    ok = await draw(client, version, question="Is this row fit to publish?")
    assert ok.status_code == 201 and ok.json()["size"] == 100


async def test_an_audit_in_progress_keeps_its_version_from_deletion(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    """006's REFERENCE_CHECKERS entry (002 FR-002.37): finish the audit before deleting."""
    status = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    refused = await client.request(
        "DELETE", f"/api/v1/versions/{version_with_run[0]}", json={"reason": "superseded"}
    )
    assert refused.status_code == 409, refused.text
    assert status["audit_id"] in refused.text


async def test_a_redraw_does_not_count_accepts_that_recorded_no_answer(
    client: httpx.AsyncClient, operator_name: str, version_with_run: Any
) -> None:
    """2026-12-26: 100 accepts on rows with no model label (made before NO_MODEL_LABEL) stored
    no answer, yet a redraw carried them over and arrived complete. They must not count."""
    from src.core.database import sync_session_factory
    from src.core.ids import new_id
    from src.models.review import ReviewDecision

    first = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    items = await all_items(client, first["queue_id"])
    bare = [i for i in items if not labelled(i)][:10]
    good = [i for i in items if labelled(i)][:5]
    assert len(bare) == 10 and len(good) == 5
    for item in good:
        assert (await answer(client, item)).status_code == 201
    template = (await client.get(f"/api/v1/review-items/{good[0]['id']}/decisions")).json()[0]
    with sync_session_factory()() as db:
        src = db.get(ReviewDecision, template["id"])
        assert src is not None
        for item in bare:  # what the screen stored before the rule: an accept with no label
            db.add(
                ReviewDecision(
                    id=new_id("rd"),
                    item_id=item["id"],
                    queue_id=first["queue_id"],
                    row_key=item["row_key"],
                    question_hash=src.question_hash,
                    version_id=src.version_id,
                    decision="accept",
                    override_label=None,
                    reason=src.reason,
                    model_output_visible=True,
                    decided_by=src.decided_by,
                    decided_by_origin="operator",
                )
            )
        db.commit()
    second = (await draw_run(client, version_with_run, size=50, seed=2)).json()
    assert second["state"] == "in_progress"
    assert second["decided"] == 5  # only the accepts that recorded the model's label
    status = (await client.get(f"/api/v1/versions/{version_with_run[0]}/audit")).json()
    assert status["decided"] == 5 and status["state"] == "in_progress"
