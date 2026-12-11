"""A documented-only route serves the bytes it served before 023 (DW3 as amended 2026-11-26, F1 (a)).

A route that keeps the ``dict[str, Any]`` response model FastAPI infers from its return annotation is
serialized by Pydantic (``dump_json``); ``response_model=None`` would switch it to ``jsonable_encoder``
and ``json.dumps``, which write a datetime, a small float, a ``Decimal`` and a ``timedelta``
differently, and refuse a NaN with a 500. The route here is declared the way every documented-only
route is (its answer in ``responses``, nothing on ``response_model``), and its bytes must equal
Pydantic's. ``test_answers_documented_only.py`` holds the real routes to their former model.
"""

from __future__ import annotations

import datetime as dt
import decimal
import math
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI
from pydantic import BaseModel, TypeAdapter

BODY: dict[str, Any] = {
    "when": dt.datetime(2026, 11, 26, 10, 0, tzinfo=dt.UTC),
    "small": 0.00001,
    "big": 1e16,
    "dec": decimal.Decimal("1.50"),
    "dur": dt.timedelta(seconds=90),
    "nan": math.nan,
}


class _Declared(BaseModel):
    when: str


def _app() -> FastAPI:
    router = APIRouter()

    @router.get("/documented", responses={200: {"model": _Declared, "description": "declared"}})
    async def documented() -> dict[str, Any]:
        return BODY

    app = FastAPI()
    app.include_router(router)
    return app


async def test_the_answer_is_serialized_as_before() -> None:
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        response = await http.get("/documented")
    assert response.status_code == 200, response.text
    assert response.content == TypeAdapter(dict[str, Any]).dump_json(BODY)
