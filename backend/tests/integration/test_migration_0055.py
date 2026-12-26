"""Migration 0055 (027 FTASKS 6.1; FTDD section 2): the aggregation column, the wording interval
columns and ``paired_rater`` in the verdict rule constraint.

Up adds them; down drops them and narrows the constraint; down refuses (naming the count) while a
verdict carries ``paired_rater`` and leaves the schema as it was.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text

from alembic import command
from src.core.database import get_sync_engine

RULE_CK = "ck_dw_calibration_verdicts_rule_valid"


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.attributes["skip_logging"] = True
    return config


def _state() -> tuple[str, frozenset[tuple[str, str]]]:
    with get_sync_engine().connect() as conn:
        rule = conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'dw_calibration_verdicts'::regclass AND conname = :n"
            ),
            {"n": RULE_CK},
        ).scalar_one()
        cols = conn.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns WHERE "
                "(table_name = 'dw_label_runs' AND column_name = 'aggregation') OR "
                "(table_name = 'dw_text_separability' AND column_name IN "
                "('auroc_ci_low', 'auroc_ci_high', 'resamples', 'resample_aurocs'))"
            )
        ).all()
    return str(rule), frozenset((str(a), str(b)) for a, b in cols)


def test_up_adds_and_down_removes(clean_db: None) -> None:
    rule, cols = _state()
    assert "'paired_rater'" in rule and "'held_out_rater'" in rule
    assert len(cols) == 5
    try:
        command.downgrade(_config(), "0054")
        before_rule, before_cols = _state()
        assert "'paired_rater'" not in before_rule and "'held_out_rater'" in before_rule
        assert before_cols == frozenset()
    finally:
        command.upgrade(_config(), "head")
    assert _state() == (rule, cols)


def test_down_refuses_while_a_paired_rater_verdict_exists(clean_db: None) -> None:
    after = _state()
    with get_sync_engine().begin() as conn:
        # no record behind it: skip the foreign-key triggers (CHECKs still apply)
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(
            text(
                "INSERT INTO dw_calibration_verdicts (record_id, verdict, rule, numbers) "
                "VALUES ('cr_rev0055', 'passes', 'paired_rater', '{}')"
            )
        )
    try:
        with pytest.raises(RuntimeError, match=r"0055 downgrade refused: 1 calibration verdict"):
            command.downgrade(_config(), "0054")
        assert _state() == after
    finally:
        with get_sync_engine().begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("DELETE FROM dw_calibration_verdicts WHERE record_id = 'cr_rev0055'"))
        command.upgrade(_config(), "head")
    assert _state() == after
