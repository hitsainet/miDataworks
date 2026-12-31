"""026 phase 3: the J-Lens token check (FR-026.23; FTID I12; FTASKS 12.1 - 12.3).

Against the fake miWorkbench on its transport: the strings are a minimal-pairs set's unique
concept and answer values; the model is found by its repository id in miWorkbench's model list;
one ``POST /api/v1/jlens/token-check`` per 32 strings (payload and count asserted). With no
miWorkbench, no route in its OpenAPI or no such model, the report reads ``not_measured`` with the
reason and nothing refuses.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from src.clients import miworkbench_client as mc
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models import Version
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version
from tests.support.fake_miworkbench import BASE, FakeMiWorkbench

MODEL = "meta-llama/Llama-3.1-8B"
J = "/api/v1/jlens"


def _mark(kind: str = "minimal_pairs") -> dict[str, Any]:
    if kind == "control_vocabulary":
        return {"set_kind": kind, "model_id": MODEL, "subject_model": None, "strings": 3}
    return {
        "set_kind": "minimal_pairs",
        "model_id": MODEL,
        "subject_model": None,
        "uses": ["swap"],
        "latent": False,
        "pairs": 20,
        "split_role": "dev",
        "overlap_with": [],
    }


def pair_set(pairs: int = 20) -> str:
    rows = []
    for i in range(pairs):
        rows.append({"text": f"row a {i}", "concept": f"c{i}", "answer": f"ans {i}"})
        rows.append({"text": f"row b {i}", "concept": f"c{i}", "answer": "shared"})
    with sync_session_factory()() as db:
        version = make_version(
            db,
            with_system_columns(rows, split="dev"),
            {"text": "content"},
            split_marks={"dev": _mark()},
        )
        return str(version.id)


@pytest.fixture
def workbench(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMiWorkbench]:
    fake = FakeMiWorkbench(
        models=[{"id": "m_other", "repo_id": "x/y"}, {"id": "m_llama", "repo_id": MODEL}],
        models_page_size=1,  # the model sits on page two: every page is read
        vocabulary={"c0": [42]},
    )
    monkeypatch.setattr(mc, "TRANSPORT", fake.transport())
    monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    yield fake


async def test_measured_one_call_per_32_strings(
    client: httpx.AsyncClient, workbench: FakeMiWorkbench, operator_name: str
) -> None:
    version_id = pair_set()
    ran = await client.post(f"{J}/sets/{version_id}/token-check")
    assert ran.status_code == 200, ran.text
    body = ran.json()
    # 20 concepts + 20 distinct answers + "shared"
    assert body["state"] == "measured" and body["reason"] is None and body["strings"] == 41
    calls = workbench.calls("POST", "/api/v1/jlens/token-check")
    assert [len(c.body["tokens"]) for c in calls] == [32, 9]
    assert {c.body["model_id"] for c in calls} == {"m_llama"}
    assert calls[0].body["tokens"][:3] == ["c0", "c1", "c2"]
    by_string = {r["string"]: r for r in body["results"]}
    assert by_string["c0"] == {"string": "c0", "single_token": True, "token_id": 42, "n_tokens": 1}
    assert by_string["ans 3"]["single_token"] is False and by_string["ans 3"]["token_id"] is None
    assert body["unusable"] == 20  # the twenty two-word answers
    read = await client.get(f"{J}/sets/{version_id}/token-check")
    assert read.status_code == 200 and read.json()["report_id"] == body["report_id"]


async def test_the_mark_carries_the_newest_check(
    client: httpx.AsyncClient, workbench: FakeMiWorkbench, operator_name: str
) -> None:
    """12.3: ``marks.shipped_jlens`` copies the newest report into the mark's token_check."""
    from src.core.storage import resolve_under_data_dir
    from src.services.jlens import marks

    version_id = pair_set(2)
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        split = version.splits[0]
        before = marks.shipped_jlens(db, version, split, resolve_under_data_dir(split["path"]))
    assert before["token_check"] == {
        "state": "not_measured",
        "reason": "not_run",
        "strings": 0,
        "unusable": None,
        "report_id": None,
    }
    body = (await client.post(f"{J}/sets/{version_id}/token-check")).json()
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        split = version.splits[0]
        after = marks.shipped_jlens(db, version, split, resolve_under_data_dir(split["path"]))
    assert after["token_check"] == {
        "state": "measured",
        "reason": None,
        "strings": 5,
        "unusable": 2,
        "report_id": body["report_id"],
    }


async def test_route_not_served_is_not_measured_and_calls_nothing(
    client: httpx.AsyncClient, workbench: FakeMiWorkbench, operator_name: str
) -> None:
    """M-16: the route is called only when miWorkbench's OpenAPI serves it."""
    workbench.serves_token_check = False
    version_id = pair_set(2)
    body = (await client.post(f"{J}/sets/{version_id}/token-check")).json()
    assert (body["state"], body["reason"], body["strings"]) == (
        "not_measured",
        "route_not_served",
        5,
    )
    assert workbench.calls("POST", "/api/v1/jlens/token-check") == []
    assert workbench.calls("GET", "/api/v1/models") == []


async def test_unconfigured_is_not_measured(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, operator_name: str
) -> None:
    monkeypatch.setattr(get_settings(), "mistudio_base_url", None)
    version_id = pair_set(2)
    ran = await client.post(f"{J}/sets/{version_id}/token-check")
    assert ran.status_code == 200
    assert (ran.json()["state"], ran.json()["reason"]) == ("not_measured", "not_configured")


async def test_a_model_miworkbench_lacks_is_not_measured(
    client: httpx.AsyncClient, workbench: FakeMiWorkbench, operator_name: str
) -> None:
    workbench.models = [{"id": "m_other", "repo_id": "x/y"}]
    version_id = pair_set(2)
    body = (await client.post(f"{J}/sets/{version_id}/token-check")).json()
    assert body["reason"] == "model_not_in_miworkbench"
    assert workbench.calls("POST", "/api/v1/jlens/token-check") == []


async def test_a_fit_corpus_is_not_token_checked(
    client: httpx.AsyncClient, workbench: FakeMiWorkbench, operator_name: str
) -> None:
    with sync_session_factory()() as db:
        version_id = str(
            make_version(
                db,
                with_system_columns([{"text": "a"}], split="fit"),
                {"text": "content"},
                split_marks={"fit": {"set_kind": "fit_corpus", "model_id": MODEL}},
            ).id
        )
    ran = await client.post(f"{J}/sets/{version_id}/token-check")
    assert (
        ran.status_code == 409 and ran.json()["error"]["code"] == "jlens_token_check_not_applicable"
    )
    unread = await client.get(f"{J}/sets/{version_id}/token-check")
    assert unread.status_code == 404
