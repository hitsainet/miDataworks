"""027 FR-027.24 (FTASKS 9.T): one stored artifact computed before ENH-018 per kind, and one
computed after for the kinds that store a method field. Each stale one is listed once, under its
kind, with its fix ids and action; no fixed one is listed. Read through the live route."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.core.database import sync_session_factory
from src.core.ids import new_id
from src.models.calibration import CalibrationRecord, CalibrationVerdict
from src.models.curation import VersionReport
from src.models.detector_results import AgreementReport
from src.models.generation import GenerationRun
from src.models.label_run import LabelRun
from src.models.publish import Publish, PublishBuild
from src.models.text_separability import TextSeparability
from src.services import math_fixes
from src.services.curation.leakage_service import NEAR_PAIRS_EXACT
from src.services.detector_sets.agreement import METHOD_VERSION as AGREEMENT_NOW
from tests.integration.calibration.test_publish_seam_006 import calibrated
from tests.support import db_factories as f
from tests.support.calibration_fixtures import Runner, runner  # noqa: F401 - pytest fixture

H = hashlib.sha256(b"x").hexdigest()


def report(version_id: str, kind: str, params: dict[str, Any]) -> VersionReport:
    return VersionReport(
        id=str(uuid.uuid4()),
        version_id=version_id,
        kind=kind,
        operator_name=kind,
        operator_version="1.0.0",
        manifest_hash=H,
        params_hash=hashlib.sha256(repr(params).encode()).hexdigest(),
        params=params,
        inputs=[{"version_id": version_id}],
        inputs_digest=H,
        seed=7,
        state="completed",
        result={},
        completed_at=datetime.now(UTC),
        started_by="Test Operator",
        started_by_origin="operator",
    )


def agreement(version_id: str, figures: dict[str, Any]) -> AgreementReport:
    return AgreementReport(
        id=new_id("agr"),
        version_id=version_id,
        split="test",
        probe_label_run_id="lr_probe",
        judge_label_run_id="lr_judge",
        reference={"kind": "label_column", "column": "label"},
        figures=figures,
        judge_is_training_labeler=False,
        created_by="Test Operator",
        created_by_origin="operator",
    )


def wording(version_id: str, measure: str) -> TextSeparability:
    return TextSeparability(
        version_id=version_id,
        split="test",
        input_column="text",
        label_column="label",
        mapping_sha256=H,
        pair_column="",
        sample_n=200,
        measure_version=measure,
        n=200,
        n_positive=100,
        n_negative=100,
        auroc=0.6,
        folds=5,
        grouped=False,
        seed=7,
    )


def label_run(version_id: str, kind: str, parents: list[str], snapshot: dict[str, Any]) -> LabelRun:
    return LabelRun(
        id=new_id("lr"),
        kind=kind,
        state="completed",
        input_version_id=version_id,
        field_map={},
        endpoint_snapshot=snapshot,
        parent_run_ids=parents,
        labeler_identity={"kind": "aggregate"},
        labeler_identity_hash="a" * 64,
        labeler_fingerprint=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
        sampling={},
        chunk_size=200,
        started_by="Test Operator",
        started_by_origin="operator",
    )


def generation_run(version_id: str, judge: str, generator: str) -> GenerationRun:
    return GenerationRun(
        id=new_id("gr"),
        mode="standard",
        target_type="sft",
        input_version_id=version_id,
        held_out_origin_version_id=version_id,
        held_out_splits=["test"],
        prompt_column="text",
        seed_splits=["train"],
        sample_size=10,
        seed=1,
        n_responses=1,
        stages=["respond"],
        generation_endpoint={"role": "generator"},
        server_kind="generic",
        generator_identities=[{"model_id": generator, "revision": None, "set_hash": None}],
        judge_identity={"model_id": judge, "revision": None, "set_hash": None},
        engine_path="native",
        steering_supported=False,
        state="completed",
        warnings=[],
        counts={},
        started_by="Test Operator",
        started_by_origin="operator",
    )


def publish(
    db: Any, version_id: str, entry: dict[str, Any], repo: str, manifest: Any = None
) -> Publish:
    build = PublishBuild(
        id=new_id("pbld"),
        version_id=version_id,
        projection_digest=hashlib.sha256(repo.encode()).hexdigest(),
        projection={},
        status="completed",
        files=[],
        started_by="Test Operator",
        started_by_origin="operator",
    )
    db.add(build)
    db.flush()
    row = Publish(
        id=new_id("pub"),
        job_id=f.job(db, kind="publish").id,
        version_id=version_id,
        build_id=build.id,
        kind="publish",
        repo_id=repo,
        requested_visibility="private",
        status="published",
        card_prose="",
        request_digest="e" * 64,
        started_by="Test Operator",
        started_by_origin="operator",
        commit="c" * 40,
        published_manifest=(
            manifest if manifest is not None else {"content": {"calibration": [entry]}}
        ),
        visibility_after="private",
    )
    db.add(row)
    db.flush()
    return row


def v1_copy(record_id: str) -> str:
    """The computed record as a ``dw.calibration/v1`` record would have been stored."""
    with sync_session_factory()() as s:
        old = s.get(CalibrationRecord, record_id)
        assert old is not None
        new = CalibrationRecord(
            id=new_id("cr"),
            calibration_set_id=old.calibration_set_id,
            label_run_id=old.label_run_id,
            labeler_identity=old.labeler_identity,
            labeler_identity_hash=old.labeler_identity_hash,
            labeler_fingerprint=old.labeler_fingerprint,
            score_kind=old.score_kind,
            metrics=old.metrics,
            metrics_sha256=old.metrics_sha256,
            settings={**old.settings, "code_version": "dw.calibration/v1"},
            warnings=[],
            job_id=f.job(s, kind="calibration_compute").id,
            created_by="Test Operator",
            created_by_origin="operator",
        )
        s.add(new)
        s.flush()
        s.add(
            CalibrationVerdict(
                record_id=new.id, verdict="passes", rule="held_out_rater", numbers={}
            )
        )
        s.commit()
        return new.id


async def test_one_stale_artifact_per_kind_is_listed_once_with_its_action(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, data_dir: Path  # noqa: F811
) -> None:
    fresh_record, _ = await calibrated(client, runner, data_dir, None)
    stale: dict[str, str] = {"calibration_record": v1_copy(fresh_record)}
    with sync_session_factory()() as db:
        v = f.version(db)
        # manifest entry: recorded without method_version (stale) and with it (fixed)
        recorded = {"status": "recorded", "record_id": "cr_x", "verdict": "passes"}
        stale["manifest_calibration_entry"] = publish(db, v.id, recorded, "a/old").id
        publish(db, v.id, {**recorded, "method_version": "dw.calibration/v2"}, "a/new")
        # aggregate run without aggregation (stale) and one with it (fixed); the stale one's
        # judges feed a J-Lens annotation-labels version
        judges = [new_id("lr"), new_id("lr")]
        agg = label_run(v.id, "aggregate", judges, {})
        fixed_agg = label_run(v.id, "aggregate", judges, {})
        fixed_agg.aggregation = {"method_version": "dw.aggregation/v2"}
        db.add_all([agg, fixed_agg])
        stale["aggregate_label_run"] = agg.id
        _, rev = f.recipe(
            db,
            {
                "jlens": {
                    "set_kind": "annotation_labels",
                    "params": {"judge_label_run_ids": judges},
                },
                "steps": [],
            },
        )
        stale["jlens_annotation_labels"] = f.version(
            db, recipe_hash=rev.recipe_hash, recipe_revision_id=rev.id
        ).id
        # a judge of the generator's family (another quantisation) and one of another family
        same = generation_run(v.id, "Qwen/Qwen2.5-7B-Instruct-AWQ", "Qwen/Qwen2.5-7B-Instruct")
        other = generation_run(v.id, "meta-llama/Llama-3.1-8B-Instruct", "Qwen/Qwen2.5-7B-Instruct")
        db.add_all([same, other])
        stale["same_family_judge_run"] = same.id
        # leakage: estimates only (stale) and exact (fixed)
        old_leak = report(v.id, "leakage", {"threshold": 0.8})
        db.add_all(
            [old_leak, report(v.id, "leakage", {"threshold": 0.8, "near_pairs": NEAR_PAIRS_EXACT})]
        )
        stale["leakage_report"] = old_leak.id
        # a recipe step on an operator version from before its fix
        _, old_rev = f.recipe(db, {"steps": [{"operator": "dedup_minhash", "version": "1.0.0"}]})
        stale["old_operator_version"] = f.version(
            db, recipe_hash=old_rev.recipe_hash, recipe_revision_id=old_rev.id
        ).id
        # contamination without the boilerplate mark (stale) and with it (fixed)
        old_cont = report(v.id, "contamination", {"n": 13})
        db.add_all(
            [old_cont, report(v.id, "contamination", {"n": 13, "boilerplate": "ignored/v1"})]
        )
        stale["contamination_report"] = old_cont.id
        # a J-Lens overlap containment report under the floor of 8 (listed once, as overlap)
        overlap = report(v.id, "contamination", {"n": 13, "n_min": 5})
        db.add(overlap)
        stale["jlens_overlap_report"] = overlap.id
        # wording figures: v2 (stale) and v3 (fixed)
        db.add_all([wording(v.id, "dw.wording/v2"), wording(v.id, "dw.wording/v3")])
        stale["wording_figure"] = f"{v.id}/test/200"
        # agreement: no method version (stale) and the current one (fixed)
        old_agr = agreement(v.id, {})
        db.add_all([old_agr, agreement(v.id, {"method_version": AGREEMENT_NOW})])
        stale["detector_agreement_report"] = old_agr.id
        db.commit()

    assert set(stale) == set(math_fixes.kinds()), "seed one artifact of every kind"
    body = (await client.get("/api/v1/math-fixes/reruns", params={"limit": 200})).json()
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for item in body["items"]:
        by_kind.setdefault(item["kind"], []).append(item)
    fixes = {fx.kind: fx for fx in math_fixes.FIXES}
    for kind, artifact in stale.items():
        listed = by_kind.get(kind, [])
        assert [i["id"] for i in listed] == [artifact], (kind, listed)
        (item,) = listed
        assert item["fix_ids"] == list(fixes[kind].fix_ids), kind
        assert item["action"]["mcp_tool"] == fixes[kind].mcp_tool, kind
        assert item["action"]["ui_path"] == fixes[kind].ui_path, kind
        assert item["label"].startswith("Computed before ENH-018 fix DW-027-"), kind
    assert body["counts_by_kind"] == dict.fromkeys(stale, 1)
    assert body["total"] == len(stale)
    # every artifact appears once overall: the overlap report is not also a contamination report
    ids = [i["id"] for i in body["items"]]
    assert len(ids) == len(set(ids))
    with sync_session_factory()() as s:
        assert fresh_record not in ids
        assert s.execute(select(CalibrationRecord.id)).scalars().all()


@pytest.mark.parametrize("content", [["not", "a", "mapping"], "text", {"calibration": None}])
async def test_a_manifest_whose_content_is_not_a_mapping_lists_nothing(
    client: httpx.AsyncClient, content: Any  # noqa: F811
) -> None:
    """027-P2 review F6: ``content.get`` ran before the mapping check (operator precedence), so
    a published manifest whose content is not a mapping answered 500."""
    with sync_session_factory()() as db:
        v = f.version(db)
        publish(db, v.id, {"status": "recorded"}, "a/odd", {"content": content})
        db.commit()
    answer = await client.get("/api/v1/math-fixes/reruns", params={"limit": 200})
    assert answer.status_code == 200, answer.text
    assert answer.json()["counts_by_kind"].get("manifest_calibration_entry", 0) == 0
