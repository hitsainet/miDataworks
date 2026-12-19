"""Overlap is stated, never refused (feature 026, FR-026.20; FTASKS 8.6).

A fitting corpus whose declaration names an evaluation version, checked by the real overlap check,
with one fitting row copied verbatim into the evaluation version: the publish and the export both
SUCCEED, and their manifests carry ``jlens_overlap_found`` with the counts and report ids; the
mark's ``overlap`` block is ``checked`` with the same counts. A test fails if either is refused.
``EMIT_JLENS`` is turned on as from 9.2.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.database import sync_session_factory
from src.core.storage import export_dir
from src.services.jlens import overlap
from src.services.publishing import manifest_builder as mb
from tests.fixtures.humor_pool import with_system_columns
from tests.integration.jlens.test_shipped_marks import export_corpus, fit_version
from tests.integration.publishing.test_generated_held_out_caveat import publisher
from tests.support.curation_fixtures import make_version
from tests.support.publish_fixtures import (
    REPO,
    PublishDriver,
    completed_build,
    publish_and_run,
    store_token,
)
from tests.support.version_fixtures import BuildDriver, driver

__all__ = ["driver", "publisher"]


async def overlapping_set(
    client: httpx.AsyncClient, driver: BuildDriver, data_dir: Path
) -> tuple[str, str]:
    with sync_session_factory()() as db:
        ev = str(
            make_version(
                db,
                with_system_columns(
                    [{"text": "fitting row number 0003"}, {"text": "an unrelated evaluation row"}]
                ),
                {"text": "content"},
            ).id
        )
    fit = await fit_version(client, driver, data_dir, overlap_with=[ev])
    with sync_session_factory()() as db:
        overlap.run(db, fit, [ev], started_by="t", origin="operator")
    return fit, ev


def _found(manifest: dict[str, Any], ev: str) -> dict[str, Any]:
    (c,) = [c for c in manifest["caveats"] if c["code"].startswith("jlens_")]
    assert c["code"] == "jlens_overlap_found" and c["severity"] == "amber"
    assert c["detail"]["against"] == [ev]
    assert c["detail"]["counts"]["exact"] == 1
    assert len(c["detail"]["report_ids"]) == 2
    return c


async def test_a_set_with_overlap_publishes_with_the_caveat(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mb, "EMIT_JLENS", True)
    await store_token(client)
    fit, ev = await overlapping_set(client, driver, data_dir)
    build = await completed_build(client, publisher, fit, label_column=None)
    (entry,) = build["files"]
    assert entry["jlens"]["overlap"]["state"] == "checked"
    assert entry["jlens"]["overlap"]["counts"]["exact"] == 1
    pub = await publish_and_run(client, publisher, fit, build["id"])
    assert pub["status"] == "published", pub["error"]
    manifest = json.loads(publisher.hub.head_files(REPO)["midataworks-dataset-version.json"])
    c = _found(manifest, ev)
    assert c["detail"]["report_ids"] == entry["jlens"]["overlap"]["report_ids"]
    assert "decontaminate" in c["message"]


async def test_a_set_with_overlap_exports_with_the_caveat(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mb, "EMIT_JLENS", True)
    fit, ev = await overlapping_set(client, driver, data_dir)
    row = await export_corpus(client, publisher, fit)
    assert row["status"] == "completed", row
    manifest = json.loads((export_dir(row["id"]) / mb.MANIFEST_FILE).read_bytes())
    _found(manifest, ev)
    (split,) = manifest["content"]["splits"]
    assert split["jlens"]["overlap"]["state"] == "checked"
