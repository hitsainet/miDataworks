"""``PATCH /detector-sets/{id}`` stores a role exactly as ``POST /detector-sets`` stores it (train D-3).

Latent defect recorded by 023's P3 workers (FTASKS 023, "P3 notes and debt"): the route dumped its
body with ``exclude_unset=True``, which Pydantic applies at every depth, so a role's
``negatives_basis`` (and a supplied ``behaviour_definition``) lost every key the caller left at its
default. The same roles saved through ``POST`` kept them, so one set's stored basis depended on
which route wrote it. Only the TOP level may omit unset fields: an absent field means "leave it".
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from src.clients import miworkbench_client as mc
from src.core.config import get_settings
from src.schemas.detector_sets import DetectorSetUpdate
from tests.support.detector_fixtures import (
    humicroedit_body,
    humicroedit_version,
    humor_versions,
    set_body,
)
from tests.support.fake_miworkbench import BASE, FakeMiWorkbench, catalogue_head

API = "/api/v1"
KEY = "fixture-alpha"


def _bases(got: dict) -> dict[str, object]:
    return {f"{r['role']}#{r['position']}": r["negatives_basis"] for r in got["roles"]}


async def test_the_same_roles_store_the_same_basis_through_either_route(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path
) -> None:
    body = humicroedit_body(humicroedit_version(), name="hum-patch-as-post")
    created = await client.post(f"{API}/detector-sets", json=body)
    assert created.status_code == 201, created.text
    set_id = created.json()["id"]
    posted = _bases((await client.get(f"{API}/detector-sets/{set_id}")).json())
    assert posted["calibration_negatives#0"] == {
        "kind": "assumed_negative",
        "labeler_identity_hash": None,
        "rule": None,
    }

    patched = await client.patch(f"{API}/detector-sets/{set_id}", json={"roles": body["roles"]})
    assert patched.status_code == 200, patched.text
    assert _bases((await client.get(f"{API}/detector-sets/{set_id}")).json()) == posted


async def test_an_absent_top_level_field_still_leaves_the_set_alone(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path
) -> None:
    """Control for the fix: only the top level keeps ``exclude_unset``. A PATCH naming just the
    description leaves the roles (and their bases) as they were."""
    body = humicroedit_body(humicroedit_version(), name="hum-patch-desc")
    created = (await client.post(f"{API}/detector-sets", json=body)).json()
    before = (await client.get(f"{API}/detector-sets/{created['id']}")).json()
    patched = await client.patch(
        f"{API}/detector-sets/{created['id']}", json={"description": "changed"}
    )
    assert patched.status_code == 200, patched.text
    after = (await client.get(f"{API}/detector-sets/{created['id']}")).json()
    assert after["description"] == "changed"
    assert [r["id"] for r in after["roles"]] == [r["id"] for r in before["roles"]]
    assert _bases(after) == _bases(before)


@pytest.fixture
def catalogue(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMiWorkbench]:
    fake = FakeMiWorkbench()
    monkeypatch.setattr(mc, "TRANSPORT", fake.transport())
    monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    yield fake


async def test_a_supplied_definition_is_stored_the_same_through_either_route(
    client: httpx.AsyncClient, operator_name: str, catalogue: FakeMiWorkbench
) -> None:
    """D-3 review (R-17): the builder's claim that a supplied ``behaviour_definition`` lost its
    defaulted keys through PATCH had no test (only the roles' basis did). The definition is given
    with its optional keys absent; POST stores them as nulls, and so must PATCH."""
    catalogue.behaviours[KEY] = catalogue_head(KEY, version=1)
    definition = {"key": KEY, "verified": False, "source": "supplied"}
    body = set_body(
        humor_versions(),
        name="patch-defn-as-post",
        behaviour_key=KEY,
        behaviour_definition=definition,
    )
    created = await client.post(f"{API}/detector-sets", json=body)
    assert created.status_code == 201, created.text
    set_id = created.json()["id"]
    posted = (await client.get(f"{API}/detector-sets/{set_id}")).json()["behaviour_definition"]
    assert posted == {
        "key": KEY,
        "definition_version": None,
        "positive_meaning": None,
        "verified": False,
        "source": "supplied",
        "read_at": None,
    }
    patched = await client.patch(
        f"{API}/detector-sets/{set_id}", json={"behaviour_definition": definition}
    )
    assert patched.status_code == 200, patched.text
    stored = (await client.get(f"{API}/detector-sets/{set_id}")).json()["behaviour_definition"]
    assert stored == posted


def test_every_patch_field_defaults_to_null() -> None:
    """D-3 review (F6): the route keeps only the fields the caller SET; a full dump would act the
    same today (control R-15 survived, equivalent) only because every field of the PATCH body
    defaults to None, which update_set reads as "leave it". A field given any other default
    would make that equivalence false and an absent field rewrite the set; this holds the
    precondition with the code that relies on it."""
    defaults = {n: f.default for n, f in DetectorSetUpdate.model_fields.items()}
    assert defaults and all(v is None for v in defaults.values()), defaults
    assert not any(f.default_factory for f in DetectorSetUpdate.model_fields.values())
