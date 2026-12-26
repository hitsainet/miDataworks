"""027 FR-027.3 (M-11): one aggregation function, called once per run by every path.

A spy wraps ``aggregation.aggregate_labels`` (the real function still runs) and records each call's
payload. The aggregate run must call it ONCE with every row's votes keyed by row, in parent-run
order; the J-Lens labels table built without an aggregate run must call it ONCE with every feature
row's judge verdicts. Deleting either call, or restoring a private majority, turns this red.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.core.database import sync_session_factory
from src.models.label import Label
from src.services.labeling import aggregation
from tests.integration.jlens.test_annotation_sets import (
    J,
    feature,
    features_version,
    judges,
    rows_of,
    standalone,
)
from tests.integration.labeling.test_judge_and_rederive import judge_body, judge_setup
from tests.support.labeling_fixtures import Labeling
from tests.support.operator_build_driver import RealDriver, real_driver

__all__ = ["real_driver", "standalone"]


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    real: Callable[..., aggregation.AggregationResult] = aggregation.aggregate_labels

    def wrapped(
        votes_by_row: Mapping[str, Sequence[str | None]], **kw: Any
    ) -> aggregation.AggregationResult:
        calls.append({"votes": {k: list(v) for k, v in votes_by_row.items()}, **kw})
        return real(votes_by_row, **kw)

    monkeypatch.setattr(aggregation, "aggregate_labels", wrapped)
    return calls


async def three_judges(client: httpx.AsyncClient, labeling: Labeling) -> list[str]:
    version_id, rubric_id = await judge_setup(client, labeling, 6)
    run_ids = []
    for verdicts in (["yes"] * 6, ["yes", "no"] * 3, ["no"] * 3 + ["yes"] * 3):
        answers = iter(verdicts)
        labeling.millm.judge_answer = lambda msgs, a=answers: "r\nVERDICT: " + next(a)
        run = (
            await client.post(
                "/api/v1/label-runs",
                json=judge_body(version_id, rubric_id, question=str(len(run_ids))),
            )
        ).json()
        labeling.run_until_done(run["id"])
        run_ids.append(run["id"])
    return run_ids


def outcomes(run_id: str) -> dict[str, str]:
    with sync_session_factory()() as db:
        return {
            str(k): str(o)
            for k, o in db.execute(
                select(Label.row_key, Label.outcome).where(Label.label_run_id == run_id)
            ).all()
        }


async def test_an_aggregate_run_calls_aggregate_labels_once_with_every_row(
    client: httpx.AsyncClient, labeling: Labeling, spy: list[dict[str, Any]]
) -> None:
    run_ids = await three_judges(client, labeling)
    assert spy == [], "judge runs do not aggregate"
    response = await client.post("/api/v1/label-runs/aggregate", json={"run_ids": run_ids})
    assert response.status_code == 201, response.text
    agg = labeling.run_until_done(response.json()["id"])
    assert agg.state == "completed"
    assert len(spy) == 1, spy
    per_run = [outcomes(r) for r in run_ids]
    keys = sorted(per_run[0])
    assert len(keys) == 6
    assert spy[0]["votes"] == {k: [p[k] for p in per_run] for k in keys}
    assert spy[0]["method"] == "plurality"
    with sync_session_factory()() as db:
        rows = db.execute(select(Label).where(Label.label_run_id == agg.id)).scalars().all()
    assert len(rows) == 6
    for row in rows:
        pv = row.parsed_value
        assert set(pv) == {"verdicts", "flag", "method", "winning_share", "posterior"}
        assert pv["method"] == "plurality" and pv["posterior"] is None
        assert pv["winning_share"] == pytest.approx(2 / 3) or pv["winning_share"] == 1.0
    # 027-P2 (migration 0055): the block lives on the run's own column, not the snapshot
    assert agg.aggregation is not None and "aggregation" not in agg.endpoint_snapshot
    block = agg.aggregation
    assert block["method"] == "plurality" and block["method_version"] == aggregation.METHOD_VERSION
    assert block["rows"] == 6 and block["alpha"]["metric"] == "nominal"
    assert block["alpha"]["n_units"] == 6 and block["alpha"]["n_pairable"] == 18
    shown = (await client.get(f"/api/v1/label-runs/{agg.id}")).json()
    assert shown["aggregation"]["alpha"] == block["alpha"]


async def test_dawid_skene_is_refused_before_queueing_with_three_judges(
    client: httpx.AsyncClient, labeling: Labeling, spy: list[dict[str, Any]]
) -> None:
    run_ids = await three_judges(client, labeling)
    r = await client.post(
        "/api/v1/label-runs/aggregate", json={"run_ids": run_ids, "method": "dawid_skene"}
    )
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "aggregation_method_refused"
    details = error["details"]
    assert (details["rows"], details["min_labels_seen"]) == (6, 3)
    assert details["needs"] == {"min_labels_per_row": 4, "min_rows": aggregation.DS_MIN_ROWS}
    assert details["next"]["tool"] == "dataworks_aggregate_judges"
    assert details["next"]["args"] == {"run_ids": run_ids, "method": "plurality"}
    assert spy == []
    bad = await client.post(
        "/api/v1/label-runs/aggregate", json={"run_ids": run_ids, "method": "mean"}
    )
    assert bad.status_code == 422


@pytest.fixture
def jlens_operators(real_driver: RealDriver, monkeypatch: pytest.MonkeyPatch) -> RealDriver:
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port

    reg = OperatorRegistry.build(catalogues=(), entry_points=())
    monkeypatch.setattr(operator_port, "_registry", reg)
    monkeypatch.setattr(registry_module, "_process", reg)
    real_driver.registry = reg
    return real_driver


async def test_a_jlens_labels_build_without_an_aggregate_run_calls_it_once(
    client: httpx.AsyncClient,
    operator_name: str,
    jlens_operators: RealDriver,
    standalone: None,
    spy: list[dict[str, Any]],
) -> None:
    from tests.integration.jlens.test_annotation_sets import built

    ds, version = await features_version(client, jlens_operators, [feature(i) for i in range(5)])
    keys = [str(r["_dw_row_key"]) for r in rows_of(version)]
    ids = judges(
        version,
        ["openai/gpt-4o", "qwen/Qwen2.5-7B", "mistralai/Mistral-7B"],
        [{keys[0]: "disagrees"}, {keys[0]: "disagrees", keys[1]: "disagrees"}, {}],
    )
    r = await client.post(
        f"{J}/annotation-labels",
        json={"dataset_id": ds, "features_version_id": str(version.id), "judge_label_run_ids": ids},
    )
    assert r.status_code == 202, r.text
    labels = built(jlens_operators, r.json())
    assert len(spy) == 1, spy
    expected = {
        keys[0]: ["disagrees", "disagrees", "agrees"],
        keys[1]: ["agrees", "disagrees", "agrees"],
        **{k: ["agrees"] * 3 for k in keys[2:]},
    }
    assert spy[0]["votes"] == expected
    out = {row["feature_row_key"]: row for row in rows_of(labels)}
    assert out[keys[0]]["verdict"] == "disagrees" and out[keys[1]]["verdict"] == "agrees"
