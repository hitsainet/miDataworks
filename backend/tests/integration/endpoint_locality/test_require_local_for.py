"""ENH-011 DW-2 (2.2; AC-4): what is refused, what is warned, and what the refusal carries.

Controls: C2 drops the effective-``sensitive`` branch of ``_version_marking`` (the sensitive cases
go red); C3 refuses an undeclared (``null``) version (the undeclared case goes red). Recorded in
``0xcc/reviews/ENH-011_DW-2_controls_2026-11-26.md``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from src.services.endpoint_data_guard import (
    NO_ROW_DATA,
    REFUSAL_CODE,
    WARNING_CODE,
    RowsOf,
    SensitiveDataExternalEndpoint,
    require_local_for,
)
from src.services.endpoint_resolver import ResolvedRoleEndpoint
from tests.integration.endpoint_locality.helpers import make_version, session_source

EXTERNAL = ResolvedRoleEndpoint("classifier", "openai_scoring", "https://api.example.test/v1", "m")
LOCAL = ResolvedRoleEndpoint("classifier", "openai_scoring", "http://10.0.0.7:8000/v1", "m")
SECRET = "row text that must never leave 7f3c"


@pytest.fixture
def versions(clean_db: None, data_dir: Path) -> dict[str, str]:
    kinds = {
        "private_only": {"floor": "private_only"},
        "sensitive": {"sensitivity": "sensitive"},
        "raised": {"sources": [session_source()]},
        "not_sensitive": {"sensitivity": "not_sensitive"},
        "null": {},
    }
    return {
        name: make_version(data_dir, [f"{SECRET} {name} {i}" for i in range(3)], **kw)  # type: ignore[arg-type]
        for name, kw in kinds.items()
    }


def _refused(version_ids: tuple[str, ...]) -> SensitiveDataExternalEndpoint:
    data = RowsOf("label_run", version_ids, request={"input_version_id": version_ids[0]})
    with pytest.raises(SensitiveDataExternalEndpoint) as caught:
        require_local_for(data, EXTERNAL)
    return caught.value


def test_private_only_is_refused_with_the_adr013_details(
    versions: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    exc = _refused((versions["private_only"],))
    assert exc.status_code == 409 and exc.code == REFUSAL_CODE == "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
    d = exc.details
    assert {k: d[k] for k in ("role", "host", "locality", "locality_basis")} == {
        "role": "classifier",
        "host": "api.example.test",
        "locality": "external",
        "locality_basis": "not_allow_listed",
    }
    assert d["version_id"] == versions["private_only"] and d["marking"] == "private_only"
    assert d["marking_basis"]["visibility_floor"] == "private_only"
    assert d["entry"] == "label_run" and d["request_digest"].startswith("sha256:")
    assert d["next"]["tool"] == "dataworks_request_endpoint_override"
    assert d["next"]["args"] == {
        "entry": "label_run",
        "role": "classifier",
        "version_ids": [versions["private_only"]],
        "source_ids": [],
        "declared": [],
        "request": {"input_version_id": versions["private_only"]},
    }
    # No row text in the message, the details or any log line
    assert SECRET not in exc.message and SECRET not in json.dumps(d)
    assert SECRET not in caplog.text
    assert any(r.__dict__.get("code") == REFUSAL_CODE for r in caplog.records)


def test_a_stored_sensitive_version_is_refused(versions: dict[str, str]) -> None:
    exc = _refused((versions["sensitive"],))
    assert exc.details["marking"] == "sensitive"
    assert exc.details["marking_basis"]["sensitivity"] == "sensitive"


def test_an_effectively_sensitive_version_is_refused(versions: dict[str, str]) -> None:
    """Nothing stored: the lineage reaches a session-data source, so 021's reader says sensitive."""
    exc = _refused((versions["raised"],))
    assert exc.details["version_id"] == versions["raised"]
    assert exc.details["marking"] == "sensitive"
    assert exc.details["marking_basis"]["floor"] is None
    assert [r["kind"] for r in exc.details["marking_basis"]["raised_by"]] == ["session_data_source"]


def test_not_sensitive_passes_with_no_warning(versions: dict[str, str]) -> None:
    got = require_local_for(RowsOf("label_run", (versions["not_sensitive"],)), EXTERNAL)
    assert got.override is None and got.warnings == ()


def test_undeclared_passes_with_a_warning(
    versions: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    got = require_local_for(RowsOf("label_run", (versions["null"],)), EXTERNAL)
    assert got.override is None
    [warning] = got.warnings
    assert warning["code"] == WARNING_CODE and warning["version_id"] == versions["null"]
    assert warning["host"] == "api.example.test" and "not declared" in warning["message"]
    assert SECRET not in json.dumps(warning) and SECRET not in caplog.text


def test_a_mixed_input_set_is_refused_naming_the_marked_version(versions: dict[str, str]) -> None:
    exc = _refused((versions["null"], versions["not_sensitive"], versions["private_only"]))
    assert exc.details["version_id"] == versions["private_only"]
    assert [m["version_id"] for m in exc.details["marked"]] == [versions["private_only"]]


def test_a_local_endpoint_and_no_row_data_pass_a_marked_version(versions: dict[str, str]) -> None:
    data = RowsOf("label_run", (versions["private_only"], versions["sensitive"]))
    assert require_local_for(data, LOCAL).override is None
    assert require_local_for(NO_ROW_DATA("an identity probe"), EXTERNAL).override is None


def test_a_session_data_source_and_a_recipe_declaration_are_marked(
    versions: dict[str, str],
) -> None:
    source_id = session_source()
    with pytest.raises(SensitiveDataExternalEndpoint) as caught:
        require_local_for(RowsOf("operator_preview", source_ids=(source_id,)), EXTERNAL)
    assert caught.value.details["marked"][0]["source_id"] == source_id
    with pytest.raises(SensitiveDataExternalEndpoint) as caught:
        require_local_for(
            RowsOf("build_step", declared=(("visibility_floor", "private_only"),)), EXTERNAL
        )
    assert caught.value.details["marked"][0]["declared"] == "recipe"
