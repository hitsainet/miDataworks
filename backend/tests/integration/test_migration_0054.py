"""Migration 0054 (026 FTASKS 12.4; FR-026.42): the ``jlens`` steering-setting kind.

After the upgrade the snapshot constraints admit ``jlens`` with a null set hash and still demand a
hash for every SAE kind; the downgrade narrows both back and an upgrade restores them. (A ``jlens``
snapshot written through a real run is exercised in ``generation/test_steering_jlens.py``.)
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import text

from alembic import command
from src.core.database import get_sync_engine


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.attributes["skip_logging"] = True
    return config


def _defs() -> dict[str, str]:
    with get_sync_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'dw_steering_snapshots'::regclass AND contype = 'c'"
            )
        ).all()
    return {r[0]: r[1] for r in rows}


def test_the_constraints_admit_jlens_and_narrow_on_downgrade(clean_db: None) -> None:
    kind = "ck_dw_steering_snapshots_kind_valid"
    shape = "ck_dw_steering_snapshots_set_hash_shape"
    after = _defs()
    assert "'jlens'" in after[kind] and "'inline'" in after[kind]
    assert "'jlens'" in after[shape]
    try:
        command.downgrade(_config(), "0053")
        before = _defs()
        assert "'jlens'" not in before[kind] and "'jlens'" not in before[shape]
    finally:
        command.upgrade(_config(), "head")
    assert _defs() == after


def test_the_downgrade_refuses_while_a_jlens_snapshot_exists(clean_db: None) -> None:
    """Review 2026-12-12: the downgrade narrows the kind constraint, so a stored ``jlens``
    snapshot must stop it (naming the count) and leave both constraints as they were."""
    import pytest

    after = _defs()
    insert = text(
        "INSERT INTO dw_steering_snapshots (run_id, side, kind, profile_id, features, "
        "sent_features, set_hash, body_overrides, snapshot_hash) VALUES ('gr_rev0054', 'a', "
        "'jlens', 'jp_1', '[]', '[]', NULL, '{}', :h)"
    )
    with get_sync_engine().begin() as conn:
        # no generation run behind it: skip the foreign-key triggers (CHECKs still apply)
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(insert, {"h": "0" * 64})
    try:
        with pytest.raises(RuntimeError, match=r"0054 downgrade refused: 1 jlens"):
            command.downgrade(_config(), "0053")
        assert _defs() == after
    finally:
        with get_sync_engine().begin() as conn:
            # the table is append-only by trigger; replica role skips it for this cleanup only
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("DELETE FROM dw_steering_snapshots WHERE run_id = 'gr_rev0054'"))
        command.upgrade(_config(), "head")
    assert _defs() == after
