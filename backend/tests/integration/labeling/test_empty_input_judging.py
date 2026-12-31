"""A judge is never asked about an input it cannot see, and a judge run always records a seed.

Live 2026-12-25 (026 19.0 rerun): an annotation features version pulled from miWorkbench had 20 of 64
rows with ``existing_label`` null. Judge run ``lr_01a114e8...`` showed the judge a blank label and it
answered ``agrees`` on 15 of those 20, once quoting a label it invented. The same run sent no seed
(``sampling.seed`` null), so every row read "seed not confirmed" (FR-005.42 says a run records one).
"""

from __future__ import annotations

from typing import Any

import httpx

from src.services.label_run_service import DEFAULT_JUDGE_SEED
from tests.integration.labeling.helpers import texts
from tests.support.labeling_fixtures import Labeling, make_version, set_operator, set_role

AGREEMENT = {
    "style": "pointwise",
    "messages": [
        {
            "role": "user",
            "content": "Label: {existing_label}\nTokens: {text}\nEnd with VERDICT: <word>.",
        }
    ],
    "input_fields": ["existing_label", "text"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["agrees", "disagrees", "insufficient"],
}
#: No ``insufficient`` verdict: an empty row is skipped, never given a verdict.
BINARY = {**AGREEMENT, "style": "binary", "allowed_verdicts": ["yes", "no"]}
LABELS: list[Any] = ["cats", None, "", "   ", "dogs", None]
EMPTY = {1, 2, 3, 5}


async def _setup(
    client: httpx.AsyncClient, lab: Labeling, rubric: dict[str, Any]
) -> tuple[str, str]:
    set_operator()
    set_role("judge", model="JEV-9B-decision", protocol="openai_chat")
    created = await client.post(
        "/api/v1/rubrics", json={"name": f"empty/{rubric['style']}", "body": rubric}
    )
    assert created.status_code == 201, created.text
    version = make_version(lab.data_dir, texts(len(LABELS)), extra={"existing_label": LABELS})
    return version, created.json()["id"]


def _body(version_id: str, rubric_id: str, **kw: Any) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "role": "judge",
        "rubric_id": rubric_id,
        "field_map": {"existing_label": "existing_label", "text": "text"},
        **kw,
    }


def _sent_labels(lab: Labeling) -> list[str]:
    return [c.body["messages"][0]["content"] for c in lab.millm.calls("/v1/chat/completions")]


async def test_an_empty_label_is_insufficient_without_asking_the_judge(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, rubric_id = await _setup(client, labeling, AGREEMENT)
    labeling.millm.judge_answer = lambda msgs: "It fits.\nVERDICT: agrees"
    run = (await client.post("/api/v1/label-runs", json=_body(version_id, rubric_id))).json()
    final = labeling.run_until_done(run["id"])
    assert final.state == "completed", final.error
    # only the two labelled rows reached the judge (the probe request aside)
    asked = [m for m in _sent_labels(labeling) if "Tokens: row" in m]
    assert len(asked) == 2 and all(("cats" in m) or ("dogs" in m) for m in asked)
    assert final.counts == {"agrees": 2, "insufficient": 4}
    items = (await client.get(f"/api/v1/label-runs/{run['id']}/labels")).json()["items"]
    by_text = {i["row_key"]: i for i in items}
    assert len(by_text) == 6
    decided = [i for i in items if i["outcome"] == "insufficient"]
    for item in decided:
        assert item["parsed_value"]["decided_without_judge"] is True
        assert item["parsed_value"]["reason"] == "input_empty"
        assert item["parsed_value"]["empty_fields"] == ["existing_label"]
        assert item["skip_reason"] is None and item["latency_ms"] is None


async def test_a_rubric_without_insufficient_skips_the_empty_row(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, rubric_id = await _setup(client, labeling, BINARY)
    labeling.millm.judge_answer = lambda msgs: "Reason.\nVERDICT: yes"
    run = (await client.post("/api/v1/label-runs", json=_body(version_id, rubric_id))).json()
    final = labeling.run_until_done(run["id"])
    assert final.counts == {"yes": 2, "skipped": 4}
    items = (await client.get(f"/api/v1/label-runs/{run['id']}/labels")).json()["items"]
    skipped = [i for i in items if i["outcome"] == "skipped"]
    assert {i["skip_reason"] for i in skipped} == {"input_empty"}
    assert all(i["parsed_value"]["verdict"] is None for i in skipped)


async def test_the_sample_answers_an_empty_label_the_same_way(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, rubric_id = await _setup(client, labeling, AGREEMENT)
    labeling.millm.judge_answer = lambda msgs: "It fits.\nVERDICT: agrees"
    response = await client.post(
        "/api/v1/labeling/sample",
        json={
            "input_version_id": version_id,
            "role": "judge",
            "rubric_id": rubric_id,
            "field_map": {"existing_label": "existing_label", "text": "text"},
            "rows": 6,
        },
    )
    assert response.status_code == 200, response.text
    outcomes = sorted(r["outcome"] for r in response.json()["rows"])
    assert outcomes == ["agrees", "agrees"] + ["insufficient"] * 4
    asked = [m for m in _sent_labels(labeling) if "Tokens: row" in m]
    assert len(asked) == 2


async def test_a_judge_run_without_a_seed_sends_and_records_the_default(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, rubric_id = await _setup(client, labeling, AGREEMENT)
    labeling.millm.judge_answer = lambda msgs: "It fits.\nVERDICT: agrees"
    run = (await client.post("/api/v1/label-runs", json=_body(version_id, rubric_id))).json()
    assert run["sampling"]["seed"] == DEFAULT_JUDGE_SEED
    labeling.run_until_done(run["id"])
    sent = [c.body for c in labeling.millm.calls("/v1/chat/completions")]
    assert sent and all(b.get("seed") == DEFAULT_JUDGE_SEED for b in sent)
    items = (await client.get(f"/api/v1/label-runs/{run['id']}/labels")).json()["items"]
    judged = [i for i in items if i["outcome"] == "agrees"]
    # the fake miServer echoes the seed it was sent: a confirmed seed, not "seed not confirmed"
    assert judged and all(i["parsed_value"]["seed"] == DEFAULT_JUDGE_SEED for i in judged)


async def test_rows_decided_without_a_judge_are_not_agreement_between_judges(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    """Two judges whose ONLY agreement is on the four auto-``insufficient`` rows: the aggregate
    must not read that as agreement (alpha over the 2 judged rows, which they split)."""
    from sqlalchemy import select

    from src.core.database import sync_session_factory
    from src.models.label import Label
    from src.models.label_run import LabelRun

    version_id, rubric_id = await _setup(client, labeling, AGREEMENT)
    run_ids = []
    for word in ("agrees", "disagrees"):
        labeling.millm.judge_answer = lambda msgs, w=word: f"r\nVERDICT: {w}"
        run = (
            await client.post(
                "/api/v1/label-runs", json=_body(version_id, rubric_id, question=word)
            )
        ).json()
        assert labeling.run_until_done(run["id"]).state == "completed"
        run_ids.append(run["id"])
    response = await client.post("/api/v1/label-runs/aggregate", json={"run_ids": run_ids})
    assert response.status_code == 201, response.text
    agg = labeling.run_until_done(response.json()["id"])
    assert agg.state == "completed", agg.error
    with sync_session_factory()() as db:
        rows = db.execute(select(Label).where(Label.label_run_id == agg.id)).scalars().all()
        block = db.get(LabelRun, agg.id).aggregation
    flags = [r.parsed_value["flag"] for r in rows]
    assert len(rows) == 6
    assert flags.count("decided_without_judge") == 4
    auto = [r for r in rows if r.parsed_value["flag"] == "decided_without_judge"]
    assert {r.outcome for r in auto} == {"insufficient"}
    assert block["excluded_without_judge"]["rows"] == 4
    assert block["excluded_without_judge"]["votes"] == 8
    # alpha sees only the two rows a judge actually read, where the judges disagree
    assert block["alpha"]["n_units"] == 2
    assert block["alpha"]["value"] is None or block["alpha"]["value"] <= 0
    answer = (await client.get(f"/api/v1/label-runs/{agg.id}")).json()
    assert answer["aggregation"]["excluded_without_judge"]["rows"] == 4
