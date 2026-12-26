"""021 A2 (FR-021.34, FR-021.1 amended): the protected roles reach every surface (test (c), (e)),
and split@1.3.0's group-key parameters are refused when they do not line up."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

ROLES = {
    "wsp_practice",
    "wsp_heldout",
    "wsp_validation",
    "wsp_calibration",
    "wsp_hidden_regression",
}
NEW = ("wsp_validation", "wsp_calibration", "wsp_hidden_regression")


def _enum(prop: dict[str, Any]) -> set[str]:
    for branch in prop.get("anyOf", [prop]):
        if "enum" in branch:
            return set(branch["enum"])
    raise AssertionError(prop)


@pytest.fixture(scope="module")
def live() -> dict[str, dict[str, Any]]:
    import src.models  # noqa: F401
    from src.mcp_server.config import MCPSettings
    from src.mcp_server.server import build_server

    mcp, _ = build_server(MCPSettings(auth_token="x" * 32))
    return {t.name: t.input_schema for t in asyncio.run(mcp.list_tools())}


def test_e_live_registry_partitions_tool_enumerates_the_five_roles(live: dict) -> None:
    assert _enum(live["dataworks_get_wsp_partitions"]["properties"]["role"]) == ROLES


def test_e_live_registry_list_versions_filter_enumerates_the_five_roles(live: dict) -> None:
    assert _enum(live["dataworks_list_versions"]["properties"]["wsp_role"]) == ROLES


def test_rest_role_filters_enumerate_the_five_roles() -> None:
    from src.main import fastapi_app

    fastapi_app.openapi_schema = None
    spec = fastapi_app.openapi()
    params = {
        p["name"]: p["schema"]
        for path, ops in spec["paths"].items()
        if path.startswith("/api/v1/versions")
        for op in ops.values()
        for p in op.get("parameters", [])
        if p["name"] in ("role", "wsp_role")
    }
    assert _enum(params["role"]) == ROLES
    assert _enum(params["wsp_role"]) == ROLES


def test_split_operator_offers_the_roles_and_group_params() -> None:
    from src.operators.native.curation.split import WSP_PARAM_SCHEMA

    assert set(WSP_PARAM_SCHEMA["wsp_roles"]["items"]["enum"]) == ROLES | {"none"}
    assert set(WSP_PARAM_SCHEMA["wsp_group_keys"]["items"]["enum"]) == {
        "none",
        "source",
        "template",
        "camera",
        "location",
        "sequence",
    }
    assert "wsp_group_columns" in WSP_PARAM_SCHEMA


# --- (c) detector-set binding ------------------------------------------------------------------


@pytest.mark.parametrize("role", NEW + ("wsp_heldout",))
@pytest.mark.parametrize("binding", ["train", "calibration_negatives"])
def test_c_a_protected_split_is_never_bound_for_training(
    role: str, binding: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.detector_sets import set_service
    from src.services.detector_sets.errors import DetectorSetError

    split = {"name": "val", "held_out": True, "wsp": {"role": role}}
    monkeypatch.setattr(set_service, "_version", lambda _s, _v: object())
    monkeypatch.setattr(set_service, "_require_completed", lambda _v: None)
    monkeypatch.setattr(set_service, "_split", lambda _v, _n: split)
    with pytest.raises(DetectorSetError) as caught:
        set_service._validate_role(
            None, {"version_id": "v", "split": "val", "role": binding}
        )  # noqa: SLF001
    assert caught.value.code == "wsp_heldout_as_training"
    # the message names the split's actual protected role, not a generic "held-out"
    assert f"WSP {role} partition" in str(caught.value)


# --- split@1.3.0 parameters ----------------------------------------------------------------------

BASE: dict[str, Any] = {
    "split_names": ["fit", "val"],
    "split_fractions": [0.5, 0.5],
    "held_out": ["val"],
    "wsp_roles": ["wsp_practice", "wsp_validation"],
    "wsp_set_kinds": ["everyday_text", "everyday_text"],
    "wsp_min_chars": [0, 0],
    "wsp_text_column": "body",
}


def _codes(params: dict[str, Any]) -> list[str]:
    from src.services.wsp_partitions import check_params

    return [p.split(": ")[1] for p in check_params(params)]


def test_a_protected_role_needs_held_out() -> None:
    assert _codes({**BASE, "held_out": []}) == ["wsp_role_conflicts_held_out"]


def test_group_params_well_formed_pass() -> None:
    assert (
        _codes({**BASE, "wsp_group_keys": ["none", "template"], "wsp_group_columns": ["", "tpl"]})
        == []
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (
            {"wsp_group_keys": ["source", "none"], "wsp_group_columns": ["src", ""]},
            "wsp_group_key_invalid",
        ),
        (
            {"wsp_group_keys": ["none", "source"], "wsp_group_columns": ["", ""]},
            "wsp_group_key_invalid",
        ),
        (
            {"wsp_group_keys": ["none", "none"], "wsp_group_columns": ["", "src"]},
            "wsp_group_key_invalid",
        ),
        (
            {"wsp_group_keys": ["none", "speaker"], "wsp_group_columns": ["", "spk"]},
            "wsp_group_key_invalid",
        ),
        ({"wsp_group_keys": ["none"]}, "wsp_params_misaligned"),
        ({"wsp_group_columns": ["", "", ""]}, "wsp_params_misaligned"),
    ],
    ids=[
        "on_practice",
        "no_column",
        "no_key",
        "unknown_kind",
        "keys_misaligned",
        "columns_misaligned",
    ],
)
def test_group_params_refused(change: dict[str, Any], code: str) -> None:
    assert _codes({**BASE, **change}) == [code]


# --- the download purpose and the generation check take the protected set ------------------------


@pytest.mark.parametrize("role", NEW)
def test_a_protected_split_is_never_downloaded_for_practice(role: str) -> None:
    from src.core.errors import AppError
    from src.services.split_download import _refuse_not_practice

    chosen = {"name": "val", "wsp": {"role": role}}
    version = type("V", (), {"splits": [chosen]})()
    with pytest.raises(AppError) as caught:
        _refuse_not_practice(version, chosen)  # type: ignore[arg-type]
    assert caught.value.code == "wsp_heldout_as_practice"


@pytest.mark.parametrize("role", NEW)
def test_a_generator_after_a_protected_split_is_an_error(role: str) -> None:
    from src.services.wsp_partitions import generated_heldout_problems

    split = {
        "split_names": ["train", "val"],
        "held_out": ["val"],
        "mode": "reassign",
        "wsp_roles": ["none", role],
        "wsp_set_kinds": ["none", "everyday_text"],
        "wsp_text_column": "text",
    }
    found = generated_heldout_problems([(1, "selector", split), (2, "generator", {})], None)
    assert [(i, sev) for i, sev, _ in found] == [(2, "error")]


def test_the_partitions_answer_carries_the_role_and_group_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The REST and MCP read (``wsp_partitions_out``): a protected role and its group key reach
    the answer, and the ``role`` filter selects by the new role."""
    from src.services import version_read_service as svc

    length = {"unit": "characters", "min": 1, "max": 9, "median": 4}
    split = {
        "name": "val",
        "rows": 3,
        "file_sha256": "a" * 64,
        "logical_digest": "b" * 64,
        "wsp": {
            "role": "wsp_validation",
            "set_kind": "everyday_text",
            "text_column": "text",
            "min_chars": 0,
            "version_length": length,
            "group_key": {"kind": "template", "column": "tpl"},
        },
    }
    version = type("V", (), {"id": "v1", "splits": [split]})()

    async def row(_db: Any, _id: str) -> Any:
        return version

    async def fields(_db: Any, _v: Any) -> dict[str, Any]:
        return {"sensitivity": None, "sensitivity_basis": {}}

    monkeypatch.setattr(svc, "get_version_row", row)
    monkeypatch.setattr(svc, "_sensitivity_fields", fields)
    out = asyncio.run(svc.wsp_partitions_out(None, "v1", "wsp_validation"))
    assert [(p.split, p.role, p.group_key) for p in out.partitions] == [
        ("val", "wsp_validation", {"kind": "template", "column": "tpl"})
    ]
    assert asyncio.run(svc.wsp_partitions_out(None, "v1", "wsp_heldout")).partitions == []


def test_recipe_validation_reports_generated_rows_reaching_a_protected_split() -> None:
    from src.operators.registry import current
    from src.schemas.recipes import StepValidation, ValidationOut
    from src.services import recipe_service

    current()  # installs the process registry as the port (app lifespan does this)

    step = {
        "operator": "split",
        "version": "1.3.0",
        "params": {
            "split_names": ["train", "val"],
            "split_fractions": [0.5, 0.5],
            "held_out": ["val"],
            "mode": "reassign",
            "wsp_roles": ["none", "wsp_validation"],
            "wsp_set_kinds": ["none", "everyday_text"],
            "wsp_min_chars": [0, 0],
            "wsp_text_column": "text",
        },
    }
    result = ValidationOut(
        valid=True, steps=[StepValidation(index=1, operator="split", version="1.3.0", errors=[])]
    )
    inputs = [{"version_id": "v1", "split": "test", "sample_keys": ["k"]}]
    got = recipe_service.report_generated_heldout(
        result, {"format": "dw.recipe/v1", "steps": [step]}, inputs
    )
    assert got.wsp_heldout_checked == "steps_and_inputs"
    assert [e.code for e in got.steps[0].errors] == ["wsp_heldout_contains_generated"]
