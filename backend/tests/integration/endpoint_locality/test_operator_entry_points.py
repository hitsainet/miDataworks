"""ENH-011 DW-2 (2.4; AC-1): a Data Designer build step, a model-calling operator's preview and the
Data Designer preview never send a marked version's rows to an external endpoint; a local one
proceeds.

005's real port resolver is installed over the fake miServer at ``http://millm.test`` (EXTERNAL by
default, LOCAL once allow-listed). Control C7 (the check at the executor's dispatch removed) turns
``test_a_designer_build_step_is_refused_before_dispatch`` red.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models.version import Version, VersionBuild
from src.operators import endpoint_port, executor
from src.operators.data_designer import handoff
from src.operators.errors import OperatorError
from src.operators.registry import DD_CATALOGUE, OperatorRegistry
from src.services.operator_port import StepSpec
from tests.integration.endpoint_locality.helpers import error_of, make_version
from tests.support import db_factories
from tests.support.labeling_fixtures import Labeling, set_operator, set_role

CODE = "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
SECRET = "keep-this-inside"
KEY = "sk-test-endpoint-key-0123456789"


@pytest.fixture
def ports(labeling: Labeling) -> Iterator[Labeling]:
    from src.services import labeling_ports

    old_resolver, old_leases = endpoint_port.resolver(), endpoint_port.lease_manager()
    labeling_ports.install()
    set_operator()
    for role in ("generation", "judge"):
        set_role(role, model="JEV-9B-decision", protocol="openai_chat")
    yield labeling
    endpoint_port.install_resolver(old_resolver)
    endpoint_port.install_lease_manager(old_leases)


def _build_reading(version_id: str) -> str:
    """A build job whose request reads ``version_id`` (what ``data_for_build`` reads)."""
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        assert version is not None
        job = db_factories.job(db, kind="version_build", status="running")
        db.add(
            VersionBuild(
                job_id=job.id,
                dataset_id=version.dataset_id,
                request_digest="b" * 64,
                request={"inputs": [{"kind": "version", "version_id": version_id}], "bindings": []},
            )
        )
        db.commit()
        return str(job.id)


def _dd_registry() -> OperatorRegistry:
    return OperatorRegistry.build(
        native=(), catalogues=((DD_CATALOGUE, "data_designer"),), entry_points=()
    )


def _dd_spec(reg: OperatorRegistry, job_id: str) -> StepSpec:
    entry = reg.entry("dd_llm_text", reg.current_version("dd_llm_text") or "")
    return StepSpec(
        step_execution_id="00000000-0000-0000-0000-0000000000ee",
        operator="dd_llm_text",
        version=entry.version,
        params={"prompt": "Rewrite: {{ text }}"},
        input_dir=f"runs/{job_id}/in",
        output_dir=f"runs/{job_id}/steps/s",
        step_seed=1,
        job_id=job_id,
        bindings=[],
        column_roles={"text": "content"},
        rowkey_scheme="dw.rowkey/v1",
        expected_manifest_hash=str(entry.manifest_hash),
    )


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    sent: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(executor, "send_task", lambda name, **kw: sent.append((name, kw)))
    monkeypatch.setattr(handoff, "put", lambda ref, key: None)
    return sent


def test_a_designer_build_step_is_refused_before_dispatch(
    ports: Labeling, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _capture(monkeypatch)
    version_id = make_version(data_dir, [f"{SECRET} {i}" for i in range(3)], floor="private_only")
    job_id = _build_reading(version_id)
    reg = _dd_registry()
    with pytest.raises(OperatorError) as caught:
        executor.dispatch_step(reg, _dd_spec(reg, job_id), "midataworks.versions.advance_build", [])
    assert caught.value.code == CODE and caught.value.status_code == 409
    details = caught.value.details
    assert details["version_id"] == version_id and details["entry"] == "build_step"
    assert details["role"] == "generation" and details["host"] == "millm.test"
    assert details["next"]["args"]["request"] == {"build_request_digest": "b" * 64}
    assert sent == [] and ports.millm.requests == []
    assert SECRET not in json.dumps(details)


def test_a_designer_build_step_is_dispatched_to_a_local_endpoint(
    ports: Labeling, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _capture(monkeypatch)
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "millm.test")
    version_id = make_version(data_dir, [f"{SECRET} {i}" for i in range(3)], floor="private_only")
    job_id = _build_reading(version_id)
    reg = _dd_registry()
    executor.dispatch_step(reg, _dd_spec(reg, job_id), "midataworks.versions.advance_build", [])
    ((name, options),) = sent
    assert name == "midataworks.designer.step"
    assert options["args"][0]["endpoint"]["base_url"] == "http://millm.test/v1"
    assert options["args"][0]["endpoint"]["model"] == "JEV-9B-decision"


# --- previews -------------------------------------------------------------------------------


def _preview_request(entry: Any, version_id: str) -> dict[str, Any]:
    return {
        "operator": entry.name,
        "version": entry.version,
        "params": {"prompt": "x"},
        "input": {"version_id": version_id, "split": None, "source_id": None},
        "preview_id": "d" * 64,
        "seed": 3,
        "sample_size_effective": 5,
        "resolved_input": {
            "files": [f"versions/{version_id}/train.parquet"],
            "column_roles": {"text": "content"},
            "rowkey_scheme": "dw.rowkey/v1",
        },
    }


def test_the_designer_preview_is_refused_before_it_is_sent(
    ports: Labeling, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.api.v1.endpoints import operators as endpoint
    from src.core.celery_app import celery_app

    sent: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, **kw: sent.append((name, kw)))
    monkeypatch.setattr(handoff, "put", lambda ref, key: None)
    version_id = make_version(
        data_dir, [f"{SECRET} {i}" for i in range(3)], sensitivity="sensitive"
    )
    reg = _dd_registry()
    entry = reg.entry("dd_llm_text", reg.current_version("dd_llm_text") or "")
    with pytest.raises(OperatorError) as caught:
        endpoint.send_preview(_preview_request(entry, version_id), entry)
    assert caught.value.code == CODE and caught.value.details["entry"] == "operator_preview"
    assert caught.value.details["version_id"] == version_id
    assert sent == [] and ports.millm.requests == []
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "millm.test")
    endpoint.send_preview(_preview_request(entry, version_id), entry)
    ((name, options),) = sent
    assert name == "midataworks.designer.preview"
    assert options["args"][0]["endpoint"]["base_url"] == "http://millm.test/v1"


async def test_a_model_calling_operator_preview_is_refused_through_the_route(
    client: httpx.AsyncClient,
    ports: Labeling,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``fx_endpoint_probe`` asks its run context for the judge endpoint (``RunContext.endpoint``);
    the preview runs in-process through the real task body."""
    from src.api.v1.endpoints import operators as endpoint
    from src.operators import preview

    ran: list[dict[str, Any]] = []

    def run(req: dict[str, Any], entry: Any) -> None:
        ran.append(req)
        preview.run_request(req)

    monkeypatch.setattr(endpoint, "send_preview", run)
    version_id = make_version(data_dir, [f"{SECRET} {i}" for i in range(6)], floor="private_only")
    url = "/api/v1/operators/fx_endpoint_probe/1/preview"
    body = {"params": {}, "input": {"version_id": version_id}, "sample_size": 5, "seed": 1}
    refused = await client.post(url, json=body)
    assert refused.status_code == 409, refused.text
    error = error_of(refused)
    assert error["code"] == CODE and error["details"]["version_id"] == version_id
    assert error["details"]["entry"] == "operator_preview" and error["details"]["role"] == "judge"
    assert ports.millm.requests == [] and SECRET not in refused.text
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "millm.test")
    ok = await client.post(url, json={**body, "seed": 2})
    assert ok.status_code == 200, ok.text
    assert len(ran) == 2
