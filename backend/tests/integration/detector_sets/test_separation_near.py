"""TD-027-2 (027 FPRD OQ-4): probe separation runs a near-duplicate check, through the production
path: 009's registrations -> ``reward_marks.trace`` (reads each training split's row keys AND its
content text from the version files) -> ``reward_marks.evaluation_slot`` -> ``separation.separate``.

Fixtures do not agree by construction: the near row differs from its partner in one word of 80
(exact Jaccard of word 5-gram shingles 71/81 = 0.877, over the leakage threshold 0.8), so the two
row keys differ and an exact-key comparison alone calls the probes separate. The fail-closed case
is a training version whose only content column holds numbers: its text cannot be read, so the
near check is ``not_run`` and the slot is refused, never passed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.core.database import sync_session_factory
from src.core.ids import new_id
from src.models.detector_send import MiStudioRegistration
from src.services.detector_sets import reward_marks
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version

BASE_URL = "http://mistudio.test"
BASE = " ".join(f"word{i}" for i in range(80))
NEAR = BASE.replace("word40", "changed40")
FAR = [" ".join(f"{p}{i}" for i in range(60)) for p in ("alpha", "beta", "gamma", "delta")]


def _view(rows: list[dict[str, Any]], view_id: str, roles: dict[str, str] | None = None) -> None:
    with sync_session_factory()() as db:
        roles = roles or {"text": "content"}
        table = with_system_columns(rows, content=tuple(roles))
        version = make_version(db, table, roles)
        db.add(
            MiStudioRegistration(
                id=new_id("msr"),
                kind="view",
                mistudio_base_url=BASE_URL,
                mistudio_dataset_id=f"ds-{view_id}",
                role="train",
                mapping_sha256="0" * 64,
                columns_sha256="1" * 64,
                probe_dataset_id=view_id,
                version_id=str(version.id),
                split="train",
            )
        )
        db.commit()


def _slot(reward_view: str, evaluator_view: str) -> dict[str, Any]:
    with sync_session_factory()() as db:
        reward = reward_marks.trace(
            db,
            base_url=BASE_URL,
            probe_id="pm_reward",
            train_view_id=reward_view,
            model_id="m1",
            layer=12,
        )
        evaluator = reward_marks.trace(
            db,
            base_url=BASE_URL,
            probe_id="pm_eval",
            train_view_id=evaluator_view,
            model_id="m1",
            layer=16,
        )
        return reward_marks.evaluation_slot(reward, evaluator)


def test_a_near_duplicate_training_row_makes_probes_not_separate(
    data_dir: Path, clean_db: None
) -> None:
    _view([{"text": BASE}, {"text": FAR[0]}], "pmd_reward")
    _view([{"text": NEAR}, {"text": FAR[1]}], "pmd_near")
    _view([{"text": FAR[2]}, {"text": FAR[3]}], "pmd_far")

    near = _slot("pmd_reward", "pmd_near")
    assert near["allowed"] is False
    assert near["verdict"] == "not_separate"
    assert near["near_check"] == "found" and near["near_pairs"] == 1
    assert near["basis"] == "exact_row_key+near_jaccard"
    assert "near duplicates" in near["reason"]

    far = _slot("pmd_reward", "pmd_far")
    assert far["allowed"] is True and far["verdict"] == "separate"
    assert far["near_check"] == "passed" and far["near_pairs"] == 0
    assert far["basis"] == "exact_row_key+near_jaccard"


def test_unreadable_training_text_fails_closed(data_dir: Path, clean_db: None) -> None:
    _view([{"text": BASE}], "pmd_reward2")
    _view([{"idx": 1}, {"idx": 2}], "pmd_numbers", roles={"idx": "content"})
    for slot in (_slot("pmd_reward2", "pmd_numbers"), _slot("pmd_numbers", "pmd_reward2")):
        assert slot["allowed"] is False
        assert slot["verdict"] == "unprovable"
        assert slot["near_check"] == "not_run" and slot["basis"] == "exact_row_key"
        assert "no text content column" in slot["reason"]
