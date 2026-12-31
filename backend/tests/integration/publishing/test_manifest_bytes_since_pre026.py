"""Since the pre-026 bytes: push 1 (026-P1) changes nothing a consumer receives (026 FTASKS 0.6, 4.2;
FR-026.6; PD-026-19, PD-026-37).

The golden bytes were captured at the 026 handoff commit (``04e578b7``, before any 026 code) from the
same five manifest documents 021's golden test reads, on the same NON-J-Lens fixture ``golden-plain``
(``tests/integration/publishing/test_manifest_bytes_since_pre021.py``): the draft, the publish job's
in-repository file, the stored published manifest, a miForge-set export and a reward bundle. 021's
goldens cannot serve (PD-026-37 (b)): they predate 021's own emission of ``sensitivity`` and ``wsp``.

Frozen inputs and placeholders are 021's (``frozen_uuid4``, ``golden_bytes``): ``uuid.uuid4`` is a
fixed sequence; prefixed row ids, timestamps and the fake Hub's commit oid become placeholders, never
dropped. Keys, structure and every content value are compared byte for byte.

026-P3 turned emission on (``manifest_builder.EMIT_JLENS``, FTASKS 9.2): every site equals its
golden plus ``jlens: null`` on each rows split (the fixture is not a J-Lens set), and nothing else:
no new caveat code, no other key. Push 1's exact comparison (M-04) is what this replaced.

Recapture (only at the handoff commit, twice, identical): ``MIDATAWORKS_CAPTURE_GOLDEN_PRE026=1``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from src.core.canonical_json import canonical_json
from tests.integration.publishing.test_generated_held_out_caveat import publisher
from tests.integration.publishing.test_manifest_bytes_since_pre021 import (
    SITES,
    frozen_uuid4,
    golden_bytes,
    site_documents,
    stored_golden,
)
from tests.integration.test_directed_held_out import driver
from tests.support.operator_build_driver import RealDriver
from tests.support.publish_fixtures import PublishDriver

__all__ = ["driver", "frozen_uuid4", "publisher"]

GOLDEN = Path(__file__).resolve().parents[2] / "unit/contract/fixtures/golden_pre026"
CAPTURE = os.environ.get("MIDATAWORKS_CAPTURE_GOLDEN_PRE026") == "1"


async def test_every_site_equals_the_pre026_bytes(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: RealDriver,
    publisher: PublishDriver,
    data_dir: Path,
    frozen_uuid4: None,
) -> None:
    """FR-026.6 (FTASKS 4.2, 9.2): with emission on, the draft, the publish (in the repository and
    as stored), the miForge-set export and the reward bundle are the pre-026 bytes with
    ``jlens: null`` added to each rows split, and nothing more."""
    docs = await site_documents(client, driver, publisher, data_dir)
    assert set(docs) == set(SITES)
    if CAPTURE:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        for site, document in docs.items():
            (GOLDEN / f"{site}.json").write_bytes(golden_bytes(document))
        # a real stored publish, unnormalised (pre026_manifest.json; FTASKS 0.6)
        (GOLDEN.parent / "pre026_manifest.json").write_bytes(
            canonical_json(docs["published"]) + b"\n"
        )
        pytest.skip("captured the pre-026 goldens; rerun without the capture switch")
    for site in SITES:
        document = json.loads(json.dumps(docs[site]))
        content = document.get("content") or {}
        if content.get("content_kind") == "rows":
            for split in content.get("splits") or []:
                assert split.pop("jlens") is None, site  # present, and null: not a J-Lens set
        assert golden_bytes(document) == stored_golden(GOLDEN / f"{site}.json"), site
