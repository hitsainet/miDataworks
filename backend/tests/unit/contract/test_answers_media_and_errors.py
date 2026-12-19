"""True media types and the error envelope (023 FR-023.11; FTASKS 5.7, 5.8).

- ``excluded`` holds exactly the routes that answer no JSON body, each with its reason: the two file
  downloads, the two stored-file attachments, and the ``204``s.
- The validator holds a non-JSON answer to its ``excluded`` media type (or types), and refuses one
  from a JSON route.
- A refusal from an ``AppError``, an ``HTTPException`` and request validation each validates against
  ``errors.app``; a body off the envelope does not.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from src.core.errors import NotFoundError, install_error_handlers
from src.schemas.answers_contract import CONTRACT_PATH
from tests.support.answer_validator import answer_check

EXCLUDED = {
    "GET /api/v1/downloads/{token}": "file download",
    "GET /api/v1/exports/{export_id}/files/{name}": "file download",
    "GET /api/v1/versions/{version_id}/manifest": "attachment:",
    "GET /api/v1/recipes/{recipe_id}/revisions/{revision_id}/export": "attachment:",
    "DELETE /api/v1/recipe-drafts/{draft_id}": "no body",
    "DELETE /api/v1/reproduction-links/{link_id}": "no body",
}


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def test_the_excluded_routes_and_their_reasons(contract: dict[str, Any]) -> None:
    assert set(contract["excluded"]) == set(EXCLUDED)
    for key, start in EXCLUDED.items():
        assert contract["excluded"][key]["reason"].startswith(start), key
    downloads = contract["excluded"]["GET /api/v1/downloads/{token}"]
    assert downloads["x-media-types"] == ["application/vnd.apache.parquet", "application/x-ndjson"]
    assert contract["excluded"]["GET /api/v1/exports/{export_id}/files/{name}"][
        "x-media-by-extension"
    ]


def test_a_non_json_answer_is_held_to_its_media_type() -> None:
    check = answer_check()
    key = "GET /api/v1/downloads/{token}"
    assert check.check_media(key, 200, "application/vnd.apache.parquet") == []
    assert check.check_media(key, 200, "application/x-ndjson") == []
    assert check.check_media(key, 200, "text/csv")
    assert check.check_media("GET /api/v1/jobs/{job_id}", 200, "text/plain")
    assert check.check_media("GET /api/v1/exports/{export_id}/files/{name}", 200, "text/x") == []


def _app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/app-error")
    async def app_error() -> None:
        raise NotFoundError("Nothing here.", details={"next": "dataworks_list_jobs"})

    @app.get("/http-error")
    async def http_error() -> None:
        raise HTTPException(status_code=409, detail="busy")

    @app.get("/validation/{n}")
    async def validation(n: int) -> dict[str, int]:
        return {"n": n}

    return app


@pytest.mark.parametrize("path", ["/app-error", "/http-error", "/validation/not-a-number"])
async def test_each_kind_of_refusal_answers_the_envelope(path: str) -> None:
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        response = await http.get(path)
    assert response.status_code >= 400
    assert answer_check().check_error(f"GET {path}", response.status_code, response.json()) == []


def test_a_body_off_the_envelope_is_refused() -> None:
    assert answer_check().check_error("GET /x", 400, {"detail": "nope"})
