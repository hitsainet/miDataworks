"""D-10 reads unmeasured contamination rows as "not measured", never as a pass (026 FR-026.3;
FTASKS 2.3, 2.4; controls M-25, M-26).

The detector-set check reads the newest contamination report of each role's exact version
(``set_service._newest_contamination``). Two facts are pinned here, both through the real check
route: a report's ``rows_unmeasured`` reaches the note with its count and N (M-26), and a report
computed before 026 (its params carry no ``short_rows``) is not a measurement, so the role reads
"contamination not measured" (M-25), as if no report existed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from src.core.database import sync_session_factory
from src.models import VersionReport
from src.services.curation.report_service import params_hash
from tests.support.detector_fixtures import humor_versions, set_body

API = "/api/v1"


def stored_report(
    version_id: str,
    *,
    short_rows: bool,
    unmeasured: int,
    overlapping: int,
    created_at: datetime | None = None,
    bench: str = "bench-x",
) -> str:
    params: dict[str, Any] = {"benchmark_source_ids": [bench], "n": 13, "content_read": "c"}
    if short_rows:
        params["short_rows"] = "unmeasured/v1"
        params["boilerplate"] = "doc_freq_gt10/v1"  # 027 FR-027.20: a current report reads both
    result: dict[str, Any] = {
        "n": 13,
        "n_rows": 40,
        "benchmarks": [
            {
                "source_id": bench,
                "rows_overlapping": overlapping,
                **({"rows_unmeasured": unmeasured} if short_rows else {}),
            }
        ],
    }
    if short_rows:
        result["rows_unmeasured"] = unmeasured
    report_id = str(uuid.uuid4())
    with sync_session_factory()() as db:
        db.add(
            VersionReport(
                id=report_id,
                version_id=version_id,
                kind="contamination",
                operator_name="contamination_check",
                operator_version="1.0.0",
                manifest_hash="0" * 64,
                params_hash=params_hash(params),
                params=params,
                inputs=[{"version_id": version_id}],
                inputs_digest="0" * 64,
                seed=7,
                state="completed",
                result=result,
                artefacts=[],
                started_by="Test Operator",
                started_by_origin="operator",
                completed_at=datetime.now(UTC),
                **({"created_at": created_at} if created_at is not None else {}),
            )
        )
        db.commit()
    return report_id


async def d10(client: httpx.AsyncClient, name: str, v: dict[str, str]) -> dict[str, Any]:
    created = await client.post(f"{API}/detector-sets", json=set_body(v, name=name))
    assert created.status_code == 201, created.text
    response = await client.post(f"{API}/detector-sets/{created.json()['id']}/checks")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = next(o for o in response.json()["outcomes"] if o["code"] == "D-10")
    return found


async def test_unmeasured_rows_are_named_with_their_count(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """M-26: dropping the count in ``_newest_contamination`` turns this red."""
    v = humor_versions()
    report_id = stored_report(v["train"], short_rows=True, unmeasured=7, overlapping=2)
    found = await d10(client, "d10-unmeasured", v)
    train = next(r for r in found["details"]["roles"] if r["kind"] == "train")
    assert train["contamination"]["report_id"] == report_id
    assert train["contamination"]["rows_unmeasured"] == 7
    notes = found["details"]["notes"]
    on_train = [r["role"] for r in found["details"]["roles"] if r["version_id"] == v["train"]]
    expected = "contamination not measured on 7 row(s) shorter than 13 words."
    # one note per role reading that version, and none for a role on another version
    assert sorted(n.split(":")[0] for n in notes if n.endswith(expected)) == sorted(on_train)
    assert any(n.endswith("2 row(s) overlap a named benchmark.") for n in notes), notes
    assert found["outcome"] == "note"


async def test_a_pre_fix_report_is_not_a_measurement(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """M-25: a report whose params carry no ``short_rows`` (computed before 026) may have read a
    short row as clean; the role reads "not measured" exactly as without a report."""
    v = humor_versions()
    stored_report(v["train"], short_rows=False, unmeasured=0, overlapping=0)
    found = await d10(client, "d10-pre-fix", v)
    train = next(r for r in found["details"]["roles"] if r["kind"] == "train")
    assert train["contamination"] is None
    assert any(f.startswith("contamination: not measured") for f in train["figures"]), train


@pytest.mark.parametrize(
    ("old_bench", "new_bench"), [("bench-a", "bench-b"), ("bench-b", "bench-a")]
)
async def test_the_newest_counted_report_is_the_one_read(
    client: httpx.AsyncClient, operator_name: str, old_bench: str, new_bench: str
) -> None:
    """026 review F-3: ``_newest_contamination`` now walks every completed report (it skips a pre-fix
    one) instead of taking ``limit(1)``, so its ordering is load-bearing: of two counted reports on one
    version, the NEWER is read. Ordering them oldest first turns this red; so does dropping the
    ``ORDER BY`` (the two cases swap the benchmark names, so neither the insertion order nor an index's
    order on the parameter hash can make the newer report come first by chance in both)."""
    v = humor_versions()
    now = datetime.now(UTC)
    # two benchmarks, so two reports (one completed report per parameter set)
    stored_report(
        v["train"],
        short_rows=True,
        unmeasured=3,
        overlapping=0,
        created_at=now - timedelta(hours=1),
        bench=old_bench,
    )
    newer = stored_report(
        v["train"], short_rows=True, unmeasured=7, overlapping=0, created_at=now, bench=new_bench
    )
    found = await d10(client, "d10-newest", v)
    train = next(r for r in found["details"]["roles"] if r["kind"] == "train")
    assert train["contamination"]["report_id"] == newer
    assert train["contamination"]["rows_unmeasured"] == 7
