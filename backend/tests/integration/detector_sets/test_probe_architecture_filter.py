"""Filtering combined lists of linear and non-linear probes (ENH-019 addition, operator request
2026-12-29): the miServer probe list (``GET /labeling/probes``) and the detector-set results
(``GET /detector-sets/{id}/results``).

The siblings serve a top-level ``architecture`` only from ENH-019. Each list is checked against a
mix: a row stating it, a row stating it only in another place miDataworks reads (miServer's
definition, miWorkbench's report), and a row stating nothing, which must read as unknown and never
as linear."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.config import get_settings
from tests.integration.detector_sets.test_results_and_marks import sent_set, serve_run_c
from tests.support.fake_miserver import ORIGIN, probe_row
from tests.support.labeling_fixtures import Labeling, labeling  # noqa: F401
from tests.support.send_fixtures import API, SendDriver

LLAMA = "meta-llama/Llama-3.1-8B-Instruct"


@pytest.fixture
def mixed(labeling: Labeling, monkeypatch: pytest.MonkeyPatch) -> Labeling:  # noqa: F811
    labeling.millm.resident = {"id": 3, "name": "Llama-3.1-8B-Instruct", "repo_id": LLAMA}
    labeling.millm.probes = {
        # A miServer that serves the field.
        "pr_lin": probe_row("pr_lin", hf_id=LLAMA, served_architecture="linear"),
        "pr_mlp": probe_row("pr_mlp", hf_id="google/gemma-2-2b-it", served_architecture="mlp"),
        # An older miServer: no row field, but the definition names its head explicitly.
        "pr_bar": probe_row("pr_bar", hf_id=LLAMA, architecture="barrier_mlp"),
        # Neither says: unknown, never guessed as linear.
        "pr_unk": probe_row("pr_unk", hf_id=LLAMA),
    }
    monkeypatch.setattr(get_settings(), "millm_base_url", ORIGIN)
    return labeling


async def _probes(client: httpx.AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get(f"{API}/labeling/probes", params=params)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def _ids(items: list[dict[str, Any]]) -> list[str]:
    return sorted(i["probe_id"] for i in items)


async def test_each_probe_states_its_architecture_and_absent_reads_unknown(
    client: httpx.AsyncClient, operator_name: str, mixed: Labeling
) -> None:
    data = await _probes(client)
    arch = {i["probe_id"]: i["architecture"] for i in data["items"]}
    assert arch == {"pr_lin": "linear", "pr_mlp": "mlp", "pr_bar": "barrier_mlp", "pr_unk": None}
    assert data["architecture_counts"] == {"barrier_mlp": 1, "linear": 1, "mlp": 1, "unknown": 1}


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        ("all", ["pr_bar", "pr_lin", "pr_mlp", "pr_unk"]),
        ("linear", ["pr_lin"]),
        ("nonlinear", ["pr_bar", "pr_mlp"]),
        ("mlp", ["pr_mlp"]),
        ("barrier_mlp", ["pr_bar"]),
        ("unknown", ["pr_unk"]),
    ],
)
async def test_the_probe_list_filters_by_architecture(
    client: httpx.AsyncClient, operator_name: str, mixed: Labeling, wanted: str, expected: list[str]
) -> None:
    data = await _probes(client, architecture=wanted)
    assert _ids(data["items"]) == expected
    # The counts describe the whole list, whatever the filter.
    assert sum(data["architecture_counts"].values()) == 4
    # Filtered here, over one read of miServer's whole list (an older one ignores filters).
    assert len(mixed.millm.calls("/api/probes", "GET")) == 1


async def test_the_probe_list_filters_by_the_loaded_model(
    client: httpx.AsyncClient, operator_name: str, mixed: Labeling
) -> None:
    fits = await _probes(client, fits_resident_model="true")
    assert _ids(fits["items"]) == ["pr_bar", "pr_lin", "pr_unk"]
    other = await _probes(client, fits_resident_model="false", architecture="nonlinear")
    assert _ids(other["items"]) == ["pr_mlp"]


async def test_an_unknown_architecture_filter_is_refused_with_the_accepted_values(
    client: httpx.AsyncClient, operator_name: str, mixed: Labeling
) -> None:
    response = await client.get(f"{API}/labeling/probes", params={"architecture": "attention"})
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "unknown_architecture_filter"
    accepted = error["details"]["accepted"]
    assert accepted[:4] == ["all", "linear", "nonlinear", "unknown"]
    assert {"mlp", "barrier_mlp"} <= set(accepted) and "attention" not in accepted


async def test_a_type_the_list_carries_is_accepted_beyond_the_known_ones(
    client: httpx.AsyncClient, operator_name: str, mixed: Labeling
) -> None:
    mixed.millm.probes["pr_new"] = probe_row("pr_new", hf_id=LLAMA, served_architecture="attention")
    data = await _probes(client, architecture="attention")
    assert _ids(data["items"]) == ["pr_new"]
    assert "pr_new" in _ids((await _probes(client, architecture="nonlinear"))["items"])


# --- detector-set results ------------------------------------------------------------------------


def _serve_three(sender: SendDriver, send: dict[str, Any]) -> None:
    """Run C's report under three probe ids: the list row states ``linear``; only the report's
    probe states ``mlp``; neither states anything."""
    serve_run_c(sender, send, probe_id="pm_lin")
    report = sender.mistudio.reports["pm_lin"]
    reports: dict[str, Any] = {}
    for probe_id in ("pm_lin", "pm_mlp", "pm_unk"):
        r = copy.deepcopy(report)
        r["probe"]["id"] = probe_id
        r["probe"].pop("architecture", None)
        reports[probe_id] = r
    reports["pm_mlp"]["probe"]["architecture"] = "mlp"
    sender.mistudio.reports = reports
    sender.mistudio.probes = {
        "pmr_a2bcffdcd695": [
            {"id": "pm_lin", "architecture": "linear"},
            {"id": "pm_mlp"},
            {"id": "pm_unk"},
        ]
    }


async def test_results_carry_and_filter_by_architecture(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, sender: SendDriver
) -> None:
    set_id, send = await sent_set(client, sender)
    _serve_three(sender, send)
    refreshed = await client.post(f"{API}/detector-sets/{set_id}/results/refresh")
    assert refreshed.status_code == 200, refreshed.text
    url = f"{API}/detector-sets/{set_id}/results"
    whole = (await client.get(url)).json()
    assert {f["probe_id"]: f["architecture"] for f in whole["evaluations"]} == {
        "pm_lin": "linear",
        "pm_mlp": "mlp",
        "pm_unk": None,
    }
    assert whole["architecture_counts"] == {"linear": 1, "mlp": 1, "unknown": 1}
    for wanted, expected in (
        ("linear", ["pm_lin"]),
        ("nonlinear", ["pm_mlp"]),
        ("mlp", ["pm_mlp"]),
        ("unknown", ["pm_unk"]),
        ("all", ["pm_lin", "pm_mlp", "pm_unk"]),
    ):
        got = (await client.get(url, params={"architecture": wanted})).json()
        assert _ids(got["evaluations"]) == expected, wanted
        assert got["architecture_counts"] == whole["architecture_counts"]
    refused = await client.get(url, params={"architecture": "quadratic"})
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "unknown_architecture_filter"
    assert "nonlinear" in refused.json()["error"]["details"]["accepted"]
