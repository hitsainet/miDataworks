"""Migration 0053 (026 FTASKS 9.1; FTDD §4.5): independence warnings and the token-check kind.

The two ``independence_warnings`` columns default to ``[]`` and refuse null; the report kind
constraint admits ``jlens_token_check``; the downgrade refuses while such a report exists and
names the count, then narrows once it is gone, and an upgrade restores everything.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from alembic import command
from src.core.database import get_sync_engine, sync_session_factory
from src.models.curation import ReportKind
from tests.support import db_factories

HEX = "0" * 64


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.attributes["skip_logging"] = True
    return config


@pytest.fixture
def version_id(clean_db: None) -> Iterator[str]:
    with sync_session_factory()() as db:
        v = db_factories.version(db)
        db.commit()
        vid = str(v.id)
    yield vid
    command.upgrade(_config(), "head")


def _insert_report(version_id: str, kind: str) -> None:
    with get_sync_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO dw_version_reports (id, version_id, kind, operator_name, "
                "operator_version, manifest_hash, params_hash, params, inputs, inputs_digest, "
                "seed, state, started_by, started_by_origin) VALUES (:id, :v, :k, 'op', '1', :h, "
                ":h, '{}'::jsonb, '[]'::jsonb, :h, 0, 'running', 'test', 'operator')"
            ),
            {"id": str(uuid.uuid4()), "v": version_id, "k": kind, "h": HEX},
        )


def _columns(table: str) -> dict[str, tuple[str, str | None]]:
    with get_sync_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = :t AND column_name = 'independence_warnings'"
            ),
            {"t": table},
        ).all()
    return {r[0]: (r[1], r[2]) for r in rows}


@pytest.mark.parametrize("table", ["dw_label_runs", "dw_generation_runs"])
def test_independence_warnings_is_a_non_null_list_by_default(version_id: str, table: str) -> None:
    cols = _columns(table)
    assert cols["independence_warnings"][0] == "NO"
    assert "'[]'::jsonb" in str(cols["independence_warnings"][1])


def test_the_kind_constraint_admits_the_token_check_and_still_refuses_others(
    version_id: str,
) -> None:
    assert ReportKind.JLENS_TOKEN_CHECK == "jlens_token_check"
    _insert_report(version_id, "jlens_token_check")
    with pytest.raises(IntegrityError, match="kind_valid"):
        _insert_report(version_id, "jlens_tokens")


def test_the_downgrade_refuses_while_a_token_check_exists_then_narrows(version_id: str) -> None:
    _insert_report(version_id, "jlens_token_check")
    with pytest.raises(RuntimeError, match=r"1 jlens_token_check report"):
        command.downgrade(_config(), "0052")
    with get_sync_engine().begin() as conn:
        conn.execute(text("DELETE FROM dw_version_reports WHERE kind = 'jlens_token_check'"))
    command.downgrade(_config(), "0052")
    assert _columns("dw_label_runs") == {}
    with pytest.raises(IntegrityError, match="kind_valid"):
        _insert_report(version_id, "jlens_token_check")
    command.upgrade(_config(), "head")
    _insert_report(version_id, "jlens_token_check")
    assert "independence_warnings" in _columns("dw_generation_runs")
