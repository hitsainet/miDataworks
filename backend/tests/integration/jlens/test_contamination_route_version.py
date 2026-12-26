"""``POST /versions/{id}/contamination`` with ``benchmark_version_ids`` (026 FR-026.19, route
side; FTASKS 8.7 note, 9.4). The route pins each benchmark version at the logical digest its files
hold when the check is asked for, and adds the version keys to the parameters ONLY when given, so a
source-only check keeps the identity it had (FTDD §4.6)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from src.core.database import sync_session_factory
from src.models import Version, VersionReport
from src.services.curation import contamination_service as cs
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version

ROLES = {"text": "content"}
WORDS = [f"w{i:02d}" for i in range(60)]
PROMPT = " ".join(WORDS[40:50])
FIT = [" ".join(WORDS[0:30]), " ".join(WORDS[30:60])]
EVAL = [PROMPT, " ".join(f"eval{i}" for i in range(20))]


def _version(rows: list[str]) -> str:
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns([{"text": t} for t in rows]), ROLES)
        return str(v.id)


def _digest(vid: str) -> str:
    with sync_session_factory()() as db:
        v = db.get(Version, vid)
        assert v is not None
        return cs.version_logical_digest(v)


def _params(vid: str) -> dict:  # type: ignore[type-arg]
    with sync_session_factory()() as db:
        report = (
            db.query(VersionReport)
            .filter_by(version_id=vid, kind="contamination")
            .order_by(VersionReport.created_at.desc())
            .first()
        )
        assert report is not None
        return dict(report.params)


async def test_a_version_benchmark_is_pinned_and_measured(
    client: httpx.AsyncClient, data_dir: Path, operator_name: str
) -> None:
    fit, ev = _version(FIT), _version(EVAL)
    answer = await client.post(
        f"/api/v1/versions/{ev}/contamination",
        json={"benchmark_version_ids": [fit], "n_min": 8},
    )
    assert answer.status_code == 200, answer.text
    params = _params(ev)
    assert params["benchmark_version_ids"] == [fit]
    assert params["benchmark_logical_digests"] == [_digest(fit)]
    assert params["version_logical_digest"] == _digest(ev)
    # 027 FR-027.21: changed on purpose from 5 (the floor is now 8)
    assert params["n_min"] == 8 and params["benchmark_source_ids"] == []
    assert params["boilerplate"] == cs.BOILERPLATE
    read = await client.get(f"/api/v1/versions/{ev}/contamination")
    assert read.status_code == 200, read.text
    bench = read.json()["result"]["benchmarks"]
    assert len(bench) == 1 and bench[0]["rows_overlapping"] == 1


async def test_a_source_only_check_keeps_its_identity(
    client: httpx.AsyncClient, data_dir: Path, clean_db: None
) -> None:
    """Without versions the route refuses the unknown source before writing anything, and the
    body carries no version keys (the parameters hashed are the ones 004 hashed)."""
    ev = _version(EVAL)
    bad = await client.post(
        f"/api/v1/versions/{ev}/contamination", json={"benchmark_source_ids": ["nope"]}
    )
    assert bad.status_code == 404 and bad.json()["error"]["code"] == "benchmark_not_found"


@pytest.mark.parametrize("body", [{}, {"benchmark_source_ids": []}, {"benchmark_version_ids": []}])
async def test_no_benchmark_is_refused(
    body: dict,
    client: httpx.AsyncClient,
    data_dir: Path,
    clean_db: None,  # type: ignore[type-arg]
) -> None:
    ev = _version(EVAL)
    answer = await client.post(f"/api/v1/versions/{ev}/contamination", json=body)
    assert answer.status_code == 422


async def test_sixteen_benchmark_versions_are_refused(
    client: httpx.AsyncClient, data_dir: Path, clean_db: None
) -> None:
    ev = _version(EVAL)
    answer = await client.post(
        f"/api/v1/versions/{ev}/contamination",
        json={"benchmark_version_ids": [f"v{i}" for i in range(16)]},
    )
    assert answer.status_code == 422


async def test_an_n_min_under_eight_is_refused(
    client: httpx.AsyncClient, data_dir: Path, operator_name: str
) -> None:
    """027 FR-027.21: both requests that take ``n_min`` refuse one under 8 (a 422, nothing runs)."""
    fit, ev = _version(FIT), _version(EVAL)
    bad = await client.post(
        f"/api/v1/versions/{ev}/contamination",
        json={"benchmark_version_ids": [fit], "n_min": 5},
    )
    assert bad.status_code == 422, bad.text
    assert "n_min" in bad.text and "NO_IDENTITY" not in bad.text
    bad = await client.post(
        "/api/v1/jlens/overlap",
        json={"fit_version_id": fit, "eval_version_ids": [ev], "n_min": 5},
    )
    assert bad.status_code == 422, bad.text
    assert "n_min" in bad.text and "NO_IDENTITY" not in bad.text
    ok = await client.post(
        f"/api/v1/versions/{ev}/contamination",
        json={"benchmark_version_ids": [fit], "n_min": 8},
    )
    assert ok.status_code == 200, ok.text
