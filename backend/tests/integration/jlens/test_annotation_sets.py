"""026 phase 5: annotation sets (FR-026.31 - .35; FTASKS 16.x - 18.x).

Built through the routes and the REAL build path, then read back from the version's split entries,
files and the J-Lens set read. The pull runs against the fake miWorkbench on its transport, in
today's shape (refused before any page, M-40) and in 054's shape (paged to its total).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest
from sqlalchemy import update

from src.clients import miworkbench_client as mc
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.core.storage import resolve_under_data_dir
from src.models import Version
from src.models.label_run import LabelRun
from src.schemas.answers_sources import SourceDetection
from src.services.jlens import annotation
from src.services.labeling.aggregation import aggregate_labels
from tests.support.calibration_fixtures import make_run
from tests.support.fake_miworkbench import BASE, FakeMiWorkbench
from tests.support.operator_build_driver import RealDriver, real_driver

from .test_phase4_sets import _operators, built, dataset

__all__ = ["_operators", "real_driver"]

J = "/api/v1/jlens"
MODEL = "meta-llama/Llama-3.1-8B"
SAE = "sae_l12"
LENS = "a" * 64
OVERRIDE = {
    "approval_id": "apr_1",
    "approved_at": "2026-12-01T00:00:00Z",
    "reason": "pilot",
    "lens_sha256": LENS,
    "decided_in": "miworkbench",
}


def feature(
    i: int,
    gate: str = "go",
    override: dict[str, Any] | None = None,
    labeler: str = "openai/gpt-4o",
    cls: str = "workspace",
) -> dict[str, Any]:
    return {
        "feature_id": str(i),
        "sae_id": SAE,
        "model_id": MODEL,
        "layer": 12,
        "surface": "decoder",
        "existing_label": f"label {i}",
        "existing_labeler": labeler,
        "top_tokens": json.dumps([f"t{i}"]),
        "workspace_class": cls if i % 2 else "other",
        "lens_kurtosis": 3.5,
        "lexical_disagreement": 0.9 if i % 3 == 0 else 0.1,
        "lens_ref": json.dumps({"slug": "lens-1", "sha256": LENS}),
        "gate_decision": gate,
        "gate_lens_sha256": LENS,
        "gate_override": None if override is None else json.dumps(override),
        "lens_identity_check": "match",
    }


def served(i: int) -> dict[str, Any]:
    """One row as miWorkbench 054 serves it."""
    return {
        "feature_index": i,
        "sae_id": SAE,
        "surface": "decoder",
        "lens_type": "jacobian",
        "layer": 12,
        "lens_kurtosis": 3.5,
        "workspace_class": "workspace",
        "top_tokens": ["x"],
        "compared_label": f"label {i}",
        "disagreement_score": 0.5,
        "has_disagreement": False,
        "evidence_rung": 1,
        "updated_at": None,
        "model_id": MODEL,
        "lens_ref": {"slug": "lens-1", "sha256": LENS},
        "existing_label": f"label {i}",
        "existing_labeler": "openai/gpt-4o",
        "gate": {"state": "go", "lens_sha256": LENS, "override": None, "identity_check": "match"},
    }


@pytest.fixture
def workbench(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMiWorkbench]:
    fake = FakeMiWorkbench()
    monkeypatch.setattr(mc, "TRANSPORT", fake.transport())
    monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    yield fake


@pytest.fixture
def standalone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "mistudio_base_url", None)


async def features_version(
    client: httpx.AsyncClient, driver: RealDriver, rows: list[dict[str, Any]], ds: str | None = None
) -> tuple[str, Version]:
    ds = ds or await dataset(client)
    r = await client.post(
        f"{J}/annotation-features",
        json={"dataset_id": ds, "rows": rows, "model_id": MODEL, "subject_model": MODEL},
    )
    assert r.status_code == 202, r.text
    assert r.json()["pulled_from"] == "upload"
    return ds, built(driver, r.json())


def rows_of(version: Version) -> list[dict[str, Any]]:
    return pq.read_table(resolve_under_data_dir(version.splits[0]["path"])).to_pylist()


# --- 16.x: features ------------------------------------------------------------------------------


async def test_an_upload_builds_standalone_and_the_mark_ships(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    _, version = await features_version(client, real_driver, [feature(i) for i in range(6)])
    assert [s["name"] for s in version.splits] == ["features"]
    mark = version.splits[0]["jlens"]
    assert mark["set_kind"] == "annotation_features"
    assert (mark["sae_id"], mark["pulled_from"], mark["model_id"]) == (SAE, "upload", MODEL)
    assert len(rows_of(version)) == 6
    detail = (await client.get(f"{J}/sets/{version.id}")).json()
    assert detail["set_kind"] == "annotation_features", detail


async def test_features_sharing_a_label_keep_one_row_key_each(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    """026 task 19.0 (2026-12-25): 20 features sharing one placeholder label became ONE row key, so
    one verdict landed on all of them. The key names the feature, and no copy warning is raised."""
    rows = [{**feature(i), "existing_label": "feature_00018"} for i in range(5)]
    _, version = await features_version(client, real_driver, rows)
    keys = [r["_dw_row_key"] for r in rows_of(version)]
    assert len(keys) == 5 and len(set(keys)) == 5
    roles = version.column_roles
    assert {c for c, r in roles.items() if r == "content"} == {
        "sae_id",
        "feature_id",
        "existing_label",
        "top_tokens",
    }
    assert not [
        w for w in version.warnings or [] if w.get("code") == "duplicate_metadata_disagrees"
    ]


async def test_the_pull_pages_to_the_total(
    client: httpx.AsyncClient,
    operator_name: str,
    real_driver: RealDriver,
    workbench: FakeMiWorkbench,
) -> None:
    workbench.annotations = [served(i) for i in range(1203)]
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 202, r.text
    assert (r.json()["pulled_from"], r.json()["rows"]) == ("miworkbench", 1203)
    assert r.json()["skipped"]["total"] == 0
    pages = workbench.calls("GET", "/api/v1/jlens/annotations")
    assert [(int(c.query["offset"]), int(c.query["limit"])) for c in pages] == [
        (0, 500),
        (500, 500),
        (1000, 500),
    ]
    version = built(real_driver, r.json())
    assert version.splits[0]["jlens"]["pulled_from"] == "miworkbench"
    assert len(rows_of(version)) == 1203


def lensless(i: int, reason: str) -> dict[str, Any]:
    """A 054 row with no J-lens: a logit-lens row (gate ``no_lens``) or a lens gone missing."""
    row = served(i)
    if reason == "no_lens":
        row["lens_ref"], row["lens_ref_reason"] = None, "logit_lens"
        row["gate"] = {"applies": False, "reason": "no_lens"}
    else:
        row["gate"] = {"applies": True, "state": "lens_missing", "lens_sha256": LENS}
    return row


@pytest.mark.parametrize("reason", ["no_lens", "lens_missing"])
async def test_a_lensless_row_is_skipped_and_counted_by_reason(
    client: httpx.AsyncClient,
    operator_name: str,
    real_driver: RealDriver,
    workbench: FakeMiWorkbench,
    reason: str,
) -> None:
    """Operator 2026-12-12 (option A): skipped, not refused; the answer says how many and why."""
    workbench.annotations = [served(i) for i in range(4)] + [lensless(i, reason) for i in (4, 5, 6)]
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["rows"] == 4
    other = "lens_missing" if reason == "no_lens" else "no_lens"
    assert body["skipped"] == {"total": 3, "by_reason": {reason: 3, other: 0}}
    version = built(real_driver, body)
    assert sorted(int(r["feature_id"]) for r in rows_of(version)) == [0, 1, 2, 3]


async def test_both_reasons_are_counted_apart(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    workbench.annotations = [served(0), lensless(1, "no_lens"), lensless(2, "no_lens")] + [
        lensless(3, "lens_missing")
    ]
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 202, r.text
    assert r.json()["skipped"] == {"total": 3, "by_reason": {"no_lens": 2, "lens_missing": 1}}
    assert r.json()["rows"] == 1


async def test_an_all_lensless_pull_refuses_and_writes_nothing(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    workbench.annotations = [lensless(0, "no_lens"), lensless(1, "lens_missing")] + [
        lensless(i, "no_lens") for i in (2, 3)
    ]
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 409, r.text
    err = r.json()["error"]
    assert err["code"] == "jlens_pull_all_lensless"
    assert err["details"]["skipped"] == {"total": 4, "by_reason": {"no_lens": 3, "lens_missing": 1}}
    with sync_session_factory()() as db:
        assert db.query(Version).count() == 0


async def test_a_real_closed_gate_still_refuses_on_the_pull(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    """Only lens-less rows are skipped: a no_go gate without an override keeps refusing."""
    closed = served(1)
    closed["gate"] = {
        "applies": True,
        "state": "no_go",
        "lens_sha256": LENS,
        "override": None,
        "identity_check": "match",
    }
    workbench.annotations = [served(0), closed, lensless(2, "no_lens")]
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "jlens_lens_ungated_unacknowledged"


async def test_an_upload_reports_zero_skipped(
    client: httpx.AsyncClient, operator_name: str, standalone: None
) -> None:
    r = await client.post(
        f"{J}/annotation-features",
        json={"dataset_id": await dataset(client), "rows": [feature(0)], "model_id": MODEL},
    )
    assert r.status_code == 202, r.text
    assert r.json()["skipped"] == {"total": 0, "by_reason": {"no_lens": 0, "lens_missing": 0}}


async def test_todays_miworkbench_is_refused_before_any_page(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    workbench.annotations = [served(i) for i in range(3)]
    workbench.annotations_shape = "today"
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 409, r.text
    err = r.json()["error"]
    assert err["code"] == "jlens_annotation_fields_not_served"
    assert err["details"]["missing"] == sorted(annotation.SERVED_REQUIRED)
    assert workbench.count("GET", "/api/v1/jlens/annotations") == 0


async def test_a_short_page_refuses_and_writes_nothing(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    workbench.annotations = [served(i) for i in range(700)]
    workbench.annotations_short_at = 500
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "jlens_pull_short_read"
    assert r.json()["error"]["details"]["offset"] == 500  # refused at the short page itself
    with sync_session_factory()() as db:
        assert db.query(Version).count() == 0


async def test_no_miworkbench_refuses_the_pull_by_name(
    client: httpx.AsyncClient, operator_name: str, standalone: None
) -> None:
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert r.json()["error"]["code"] == "mistudio_not_configured", r.text


@pytest.mark.parametrize(
    ("row", "code", "status"),
    [
        (feature(1, gate="none"), "jlens_lens_ungated_unacknowledged", 409),
        (
            feature(1, gate="stale", override={**OVERRIDE, "lens_sha256": "b" * 64}),
            "jlens_override_lens_mismatch",
            409,
        ),
        ({**feature(1), "model_id": "other/model"}, "jlens_set_unformable", 422),
        (
            {k: v for k, v in feature(1).items() if k != "existing_labeler"},
            "jlens_set_unformable",
            422,
        ),
    ],
)
async def test_the_gate_and_row_rules(
    client: httpx.AsyncClient,
    operator_name: str,
    standalone: None,
    row: dict[str, Any],
    code: str,
    status: int,
) -> None:
    r = await client.post(
        f"{J}/annotation-features",
        json={"dataset_id": await dataset(client), "rows": [feature(0), row], "model_id": MODEL},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (status, code), r.text
    if row.get("model_id") == "other/model":
        assert r.json()["error"]["details"]["problem"] == "model_id"


# --- 17.x / 18.x: judging, labels, queues ---------------------------------------------------------


def judges(version: Version, models: list[str], verdicts: list[dict[str, str]]) -> list[str]:
    keys = [str(r["_dw_row_key"]) for r in rows_of(version)]
    ids = []
    for model, verdict in zip(models, verdicts, strict=True):
        run = make_run(
            str(version.id),
            dict.fromkeys(keys, 0.5),
            model_id=model,
            outcomes={k: verdict.get(k, "agrees") for k in keys},
        )
        ids.append(run.id)
    with sync_session_factory()() as db:
        db.execute(update(LabelRun).where(LabelRun.id.in_(ids)).values(kind="judge"))
        db.commit()
    return ids


async def test_judging_needs_different_families_and_warns(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    _, version = await features_version(client, real_driver, [feature(i) for i in range(4)])
    ids = judges(version, ["openai/gpt-4o", "meta-llama/Llama-3.1-8B-Instruct"], [{}, {}])
    same = await client.post(
        f"{J}/annotation-runs",
        json={
            "features_version_id": str(version.id),
            "judge_label_run_ids": ids,
            "families": ["Qwen", "qwen"],
        },
    )
    assert (same.status_code, same.json()["error"]["code"]) == (422, "jlens_judges_same_family")
    r = await client.post(
        f"{J}/annotation-runs",
        json={
            "features_version_id": str(version.id),
            "judge_label_run_ids": ids,
            "families": ["openai", "llama"],
        },
    )
    assert r.status_code == 201, r.text
    codes = sorted((w["code"], w["run_id"]) for w in r.json()["independence_warnings"])
    assert codes == sorted([("judge_is_labeler", ids[0]), ("judge_is_subject", ids[1])])
    with sync_session_factory()() as db:
        agg = db.get(LabelRun, r.json()["aggregate_run_id"])
        assert agg is not None and agg.kind == "aggregate"


async def test_labels_keep_the_gate_and_an_override_is_cautioned(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    rows = [feature(i) for i in range(5)] + [feature(5, gate="no_go", override=OVERRIDE)]
    ds, version = await features_version(client, real_driver, rows)
    keys = [str(r["_dw_row_key"]) for r in rows_of(version)]
    ids = judges(version, ["openai/gpt-4o", "qwen/Qwen2.5-7B"], [{keys[0]: "disagrees"}, {}])
    r = await client.post(
        f"{J}/annotation-labels",
        json={"dataset_id": ds, "features_version_id": str(version.id), "judge_label_run_ids": ids},
    )
    assert r.status_code == 202, r.text
    assert r.json()["gate_counts"]["no_go"] == 1
    labels = built(real_driver, r.json())
    mark = labels.splits[0]["jlens"]
    assert mark["set_kind"] == "annotation_labels" and mark["gate_counts"]["no_go"] == 1
    assert [j["label_run_id"] for j in mark["judges"]] == ids
    assert [w["code"] for w in mark["independence_warnings"]] == ["judge_is_labeler"]
    out = {r["feature_row_key"]: r for r in rows_of(labels)}
    for col in annotation.GATE_COLUMNS:
        assert all(col in row for row in out.values())
    assert out[keys[0]]["verdict_1"] == "disagrees" and out[keys[0]]["verdict"] is None  # a tie
    assert out[keys[1]]["verdict"] == "agrees" == out[keys[1]]["effective_label"]
    detail = (await client.get(f"{J}/sets/{labels.id}")).json()
    caveats = [c["code"] for c in detail["caveats"]]
    assert "jlens_lens_ungated" in caveats, detail["caveats"]
    # the queues: four ids in one call
    q = await client.post(
        f"{J}/annotation-queues",
        json={"labels_version_id": str(labels.id), "label_run_id": ids[0], "sample": 2},
    )
    assert q.status_code == 201, q.text
    queues = q.json()["queues"]
    assert set(queues) == {"judges_disagree", "lexical_disagree", "stratified", "gold"}
    assert queues["judges_disagree"]["rows"] == 1 and queues["gold"]["rows"] == 2
    assert all(v["queue_id"] for v in queues.values() if v["rows"])


def _alias(key: str, family: str) -> None:
    from src.services.generation import family_aliases

    with sync_session_factory()() as db:
        family_aliases.set_alias(db, key=key, family=family, reason="one family", set_by="op")


async def test_judging_warnings_honour_the_operators_family_aliases(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    """TD-027-1 at ``start_judging``'s recompute: with ``gpt-4o`` aliased to the subject's family
    (``llama-3.1``), the gpt-4o judge is ALSO warned ``judge_is_subject``."""
    _, version = await features_version(client, real_driver, [feature(i) for i in range(4)])
    ids = judges(version, ["openai/gpt-4o", "meta-llama/Llama-3.1-8B-Instruct"], [{}, {}])
    _alias("gpt-4o", "llama-3.1")
    r = await client.post(
        f"{J}/annotation-runs",
        json={
            "features_version_id": str(version.id),
            "judge_label_run_ids": ids,
            "families": ["openai", "llama"],
        },
    )
    assert r.status_code == 201, r.text
    codes = sorted((w["code"], w["run_id"]) for w in r.json()["independence_warnings"])
    assert ("judge_is_subject", ids[0]) in codes, codes


async def test_label_build_warnings_honour_the_operators_family_aliases(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    """TD-027-1 at the labels build's recompute: with ``qwen2.5`` aliased to the subject's family,
    the Qwen judge is warned ``judge_is_subject`` in the shipped mark."""
    ds, version = await features_version(client, real_driver, [feature(i) for i in range(5)])
    ids = judges(version, ["openai/gpt-4o", "qwen/Qwen2.5-7B"], [{}, {}])
    _alias("qwen2.5", "llama-3.1")
    r = await client.post(
        f"{J}/annotation-labels",
        json={"dataset_id": ds, "features_version_id": str(version.id), "judge_label_run_ids": ids},
    )
    assert r.status_code == 202, r.text
    mark = built(real_driver, r.json()).splits[0]["jlens"]
    codes = sorted((w["code"], w["run_id"]) for w in mark["independence_warnings"])
    assert ("judge_is_subject", ids[1]) in codes, codes


def test_the_lexical_selection_and_majority() -> None:
    rows = [
        {
            "feature_row_key": "a",
            "verdict": "agrees",
            "lexical_disagreement": 0.9,
            "workspace_class": "w",
            "verdict_1": "agrees",
        },
        {
            "feature_row_key": "b",
            "verdict": "disagrees",
            "lexical_disagreement": 0.1,
            "workspace_class": "w",
            "verdict_1": "disagrees",
        },
        {
            "feature_row_key": "c",
            "verdict": "agrees",
            "lexical_disagreement": 0.1,
            "workspace_class": "o",
            "verdict_1": "agrees",
        },
    ]
    picked = annotation.queue_selections(rows, 1, 0)
    assert picked["lexical_disagree"] == ["a", "b"]
    assert len(picked["stratified"]) == 2 and len(picked["gold"]) == 1
    # 027 FR-027.3 (changed on purpose): the private majority is gone; the labels table calls
    # ``aggregation.aggregate_labels`` (pinned by integration/labeling/test_aggregation_wiring.py).
    assert not hasattr(annotation, "majority")
    assert annotation.verdict_of(aggregate_labels({"r": ["x", "x", "y"]}).rows["r"]) == "x"
    assert annotation.verdict_of(aggregate_labels({"r": ["x", "y"]}).rows["r"]) is None


async def test_a_miworkbench_without_the_route_is_refused_before_any_page(
    client: httpx.AsyncClient, operator_name: str, workbench: FakeMiWorkbench
) -> None:
    r = await client.post(
        f"{J}/annotation-features", json={"dataset_id": await dataset(client), "sae_id": SAE}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "jlens_route_not_served"), r.text
    assert workbench.count("GET", "/api/v1/jlens/annotations") == 0


# --- FR-026.32: the built-in judge rubrics ---------------------------------------------------------


async def test_the_annotation_rubrics_are_seeded_on_first_import_once(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    """FR-026.32: the first features import seeds ``jlens-label-agreement-v1`` (the four verdicts
    the FPRD names) and ``jlens-readout-class-v1``; a second import answers the same two ids; each
    is a valid rubric whose input fields are columns of the features set."""
    before = {r["name"] for r in (await client.get("/api/v1/rubrics")).json()}
    assert not before & {"jlens-label-agreement-v1", "jlens-readout-class-v1"}
    ds = await dataset(client)
    rows = [feature(i) for i in range(4)]
    first = await client.post(
        f"{J}/annotation-features", json={"dataset_id": ds, "rows": rows, "model_id": MODEL}
    )
    assert first.status_code == 202, first.text
    ids = first.json()["rubric_ids"]
    assert set(ids) == {"label_agreement", "readout_class"}
    second = await client.post(
        f"{J}/annotation-features",
        json={"dataset_id": ds, "rows": [feature(i) for i in range(5)], "model_id": MODEL},
    )
    assert second.json()["rubric_ids"] == ids
    rubrics = {r["id"]: r for r in (await client.get("/api/v1/rubrics")).json()}
    assert rubrics[ids["label_agreement"]]["name"] == "jlens-label-agreement-v1"
    assert rubrics[ids["readout_class"]]["name"] == "jlens-readout-class-v1"
    agreement = (await client.get(f"/api/v1/rubrics/{ids['label_agreement']}/export")).json()
    body = agreement["rubric"]["body"] if "rubric" in agreement else agreement["body"]
    assert body["allowed_verdicts"] == [
        "agrees",
        "disagrees",
        "readout_uninformative",
        "insufficient",
    ]
    columns = set(feature(0))
    for key in ids.values():
        doc = (await client.get(f"/api/v1/rubrics/{key}/export")).json()
        fields = (doc["rubric"]["body"] if "rubric" in doc else doc["body"])["input_fields"]
        assert set(fields) <= columns, fields


async def test_two_concurrent_first_seeds_answer_one_rubric(client: httpx.AsyncClient) -> None:
    """Review fix: two first imports race on the built-in rubric. The second's insert collides
    with the first's uncommitted row, waits, fails in its savepoint and re-reads the winner's id
    rather than raising (a 500)."""
    import asyncio

    from src.core.database import async_session_factory
    from src.models.rubric import Rubric
    from src.services.jlens.calibration import ensure_builtin_rubric

    seed = annotation.ANNOTATION_RUBRIC_SEEDS["label_agreement"]
    factory = async_session_factory()
    async with factory() as first, factory() as second:
        won = await ensure_builtin_rubric(first, seed)  # flushed, not committed
        loser = asyncio.create_task(ensure_builtin_rubric(second, seed))
        await asyncio.sleep(0.5)
        assert not loser.done()  # blocked on the unique index behind the open transaction
        await first.commit()
        assert await asyncio.wait_for(loser, 30) == won
        await second.commit()
    async with factory() as db:
        from sqlalchemy import func, select

        n = (
            await db.execute(select(func.count()).where(Rubric.name == "jlens-label-agreement-v1"))
        ).scalar()
    assert n == 1


async def test_an_operator_rubric_squatting_a_builtin_name_is_refused(
    client: httpx.AsyncClient,
) -> None:
    """Review fix: an operator's own rubric under a built-in's name and version is never answered
    as the built-in one; the seeding refuses ``RUBRIC_VERSION_EXISTS`` naming the stored row."""
    from src.core.database import async_session_factory
    from src.core.errors import ConflictError
    from src.schemas.labeling import RubricBody
    from src.services.decision_template_service import Who, _insert_rubric
    from src.services.jlens.calibration import ensure_builtin_rubric

    seed = annotation.ANNOTATION_RUBRIC_SEEDS["label_agreement"]
    doc = json.loads(seed.read_text(encoding="utf-8"))
    body = json.loads(json.dumps(doc["body"]))
    body["messages"][0]["content"] += " (the operator's own edit)"
    factory = async_session_factory()
    async with factory() as db:
        squat = await _insert_rubric(
            db,
            doc["name"],
            int(doc["version"]),
            RubricBody.model_validate(body),
            Who("Test Operator", "operator"),
        )
        await db.commit()
        with pytest.raises(ConflictError) as err:
            await ensure_builtin_rubric(db, seed)
    assert err.value.code == "RUBRIC_VERSION_EXISTS"
    assert err.value.details["existing_id"] == squat.id


async def test_the_features_source_serves_a_whole_detection(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver, standalone: None
) -> None:
    """Operator, 2026-12-29: opening the features source on the Datasets screen crashed it. The
    import stored a half detection ({text_columns, label_columns}) and the drawer read
    ``detection.reasons``. The source detail must serve the whole ``SourceDetection``."""
    await features_version(client, real_driver, [feature(i) for i in range(3)])
    listed = (await client.get("/api/v1/sources", params={"limit": 200})).json()["items"]
    ids = [
        s["id"]
        for s in listed
        if s["display_name"].startswith("midataworks.annotation-features/v1")
    ]
    assert len(ids) == 1, listed
    detail = (await client.get(f"/api/v1/sources/{ids[0]}")).json()
    whole = SourceDetection.model_validate(detail["detection"])
    assert whole.text_columns == ["existing_label"] and whole.reasons
    with sync_session_factory()() as db:
        from src.models.source import Source

        stored = db.get(Source, ids[0]).detection  # stored whole, not only filled on read
    assert SourceDetection.model_validate(stored).reasons


async def test_a_source_stored_with_a_half_detection_is_served_whole(
    client: httpx.AsyncClient,
    operator_name: str,
    real_driver: RealDriver,
    standalone: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sources stored before 2026-12-29 keep their half detection (a ready source is frozen);
    the detail fills it on read, so the drawer that crashed on them opens."""
    half = {"text_columns": ["existing_label"], "label_columns": []}
    monkeypatch.setattr(annotation.detection, "declared", lambda *_: dict(half))
    await features_version(client, real_driver, [feature(i) for i in range(2)])
    listed = (await client.get("/api/v1/sources", params={"limit": 200})).json()["items"]
    ids = [
        s["id"]
        for s in listed
        if s["display_name"].startswith("midataworks.annotation-features/v1")
    ]
    with sync_session_factory()() as db:
        from src.models.source import Source

        assert db.get(Source, ids[0]).detection == half  # the stored row really is the old shape
    detail = (await client.get(f"/api/v1/sources/{ids[0]}")).json()
    filled = SourceDetection.model_validate(detail["detection"])
    assert filled.text_columns == ["existing_label"] and filled.reasons
