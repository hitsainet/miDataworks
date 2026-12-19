"""Every route an MCP tool or a relay calls answers over HTTP, on its contract (023 FR-023.13;
FTASKS 6.1 to 6.4).

- The cases (``tests/support/called_routes/``) EQUAL the routes the ledger's tools call
  (``EXPECTED_CALLS``, templated against the live OpenAPI document) plus ``RELAYED_ONLY``. A subset
  does not pass.
- Each case answers its status through the real app, and its answer is checked against the
  committed contract with the validator's strict form (a JSON answer), or against its ``excluded``
  media type (a file).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from tests.support.answer_validator import answer_check
from tests.support.called_routes import RELAYED_ONLY, Case, Ctx, all_cases

CASES = all_cases()
#: Set to a file path to append every checked answer to it (``scripts/write_route_answers.py``).
CAPTURE = "DW_CAPTURE_ROUTE_ANSWERS"


def called_routes() -> set[str]:
    from scripts.generate_mcp_call_map import template_for
    from src.main import fastapi_app
    from tests.support.mcp_ledger import EXPECTED_CALLS

    paths = fastapi_app.openapi()["paths"]
    return {
        f"{method} {template_for(method, path, paths, tool)}"
        for tool, (method, path, _, _) in EXPECTED_CALLS.items()
    }


def test_the_cases_equal_the_called_routes() -> None:
    keys = [case.key for case in CASES]
    assert len(keys) == len(set(keys)), sorted({k for k in keys if keys.count(k) > 1})
    want = called_routes() | RELAYED_ONLY
    missing, extra = sorted(want - set(keys)), sorted(set(keys) - want)
    assert not missing and not extra, f"no case: {missing}; not called: {extra}"


@pytest.mark.parametrize("case", CASES, ids=[case.key for case in CASES])
async def test_the_route_answers_on_its_contract(
    case: Case,
    client: httpx.AsyncClient,
    operator_name: str,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = Ctx(http=client, data_dir=data_dir, operator_name=operator_name, monkeypatch=monkeypatch)
    call = await case.build(ctx)
    response = await client.request(
        call.method,
        call.path,
        json=call.json,
        params=call.params,
        files=call.files,
        data=call.data,
        headers=call.headers,
    )
    assert response.status_code in case.statuses, (response.status_code, response.text[:800])
    media = response.headers.get("content-type", "").split(";")[0].strip()
    check = answer_check()
    if response.status_code == 204 or not response.content:
        return
    if media == "application/json" and case.key in check.contract["responses"]:
        assert check.check(case.key, response.status_code, response.json()) == []
        capture = os.environ.get(CAPTURE)
        if capture:  # the answer corpus the MCP tests read (tests/support/route_answers.py)
            with open(capture, "a", encoding="utf-8") as out:
                row = {"key": case.key, "status": response.status_code, "body": response.json()}
                out.write(json.dumps(row, sort_keys=True) + "\n")
    else:
        assert check.check_media(case.key, response.status_code, media) == []
