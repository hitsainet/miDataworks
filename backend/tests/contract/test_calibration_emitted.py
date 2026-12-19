"""027 FR-027.14 with emission on (FTDD M-2): a computed record's calibration gate, method version
and small-class flag reach the manifest's ``CalibrationRef`` through the real seam
(``check_inputs.assemble`` -> ``feature_seams.calibration_status`` -> 006's status), and the
manifest validates against the published schema file."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx

from src.core.database import sync_session_factory
from src.models.calibration import CalibrationVerdict
from src.models.version import Version
from src.services.calibration.constants import CODE_VERSION
from src.services.publishing import manifest_builder as mb
from src.services.publishing.check_inputs import assemble
from tests.integration.calibration.test_publish_seam_006 import calibrated
from tests.support.calibration_fixtures import Runner, runner  # noqa: F401 - pytest fixture
from tests.unit.contract.test_manifest_goldens import FIXTURES, _rebuild


async def test_a_computed_record_emits_its_calibration_gate(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, data_dir: Path  # noqa: F811
) -> None:
    assert mb.EMIT_CALIBRATION_V2 is True
    record_id, published = await calibrated(client, runner, data_dir, None)
    with sync_session_factory()() as s:
        version = s.get(Version, published)
        assert version is not None
        refs = assemble(
            s, version, label_column=None, visibility="public", token_scope="write"
        ).calibration
        stored_gate = s.get(CalibrationVerdict, record_id).numbers["calibration_gate"]  # type: ignore[union-attr]
    (entry,) = refs
    assert entry["record_id"] == record_id
    assert entry["method_version"] == CODE_VERSION
    assert entry["calibration_gate"] == stored_gate
    assert entry["calibration_gate"]["verdict"] in ("passes", "fails")
    assert isinstance(entry["small_class"], bool)

    doc = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    doc["content"]["calibration"] = [copy.deepcopy(entry)]
    built = _rebuild(doc)
    (written,) = built["content"]["calibration"]
    assert written["calibration_gate"] == stored_gate
    assert written["method_version"] == CODE_VERSION
    assert written["small_class"] == entry["small_class"]
    mb.validate_against_file(built)
