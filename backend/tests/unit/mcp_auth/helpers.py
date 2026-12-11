"""Shared steps for the ENH-015 tests: register a client, file a request, decide it, get tokens."""

from __future__ import annotations

import secrets
from typing import Any

import httpx
from sqlalchemy import text

from src.core.database import async_session_factory, get_sync_engine
from src.mcp_server.origins import Origin
from src.services.mcp_auth import credentials, service

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}
REDIRECT = "http://127.0.0.1:33418/callback"
ORIGIN = Origin("https://mcp-dataworks.hitsai.net")
RESOURCE = ORIGIN.resource


def verifier() -> str:
    return secrets.token_urlsafe(48)


async def register(name: str = "Claude Code", redirect: str = REDIRECT, source: str = "192.0.2.10"):
    async with async_session_factory()() as db:
        return await service.register_client(
            db,
            {"client_name": name, "redirect_uris": [redirect]},
            source=source,
            user_agent="claude-code/9.9",
        )


async def file(
    client_id: str, code_verifier: str, *, redirect: str = REDIRECT, state: str = "st-1"
):
    """GET /authorize's service call; answers the outcome (``approval``, ``authorization``,
    ``handle``)."""
    async with async_session_factory()() as db:
        outcome = await service.authorize(
            db,
            {
                "client_id": [client_id],
                "redirect_uri": [redirect],
                "response_type": ["code"],
                "code_challenge": [credentials.s256(code_verifier)],
                "code_challenge_method": ["S256"],
                "state": [state],
            },
            origin=ORIGIN,
            source="192.0.2.10",
            user_agent="Mozilla/5.0 test",
        )
    assert outcome.approval is not None, (outcome.error, outcome.redirect)
    return outcome


async def status(handle: str) -> str:
    async with async_session_factory()() as db:
        return str((await service.status(db, handle))["status"])


async def continue_(handle: str) -> str:
    async with async_session_factory()() as db:
        return await service.continue_(db, handle)


def code_of(redirect: str) -> str:
    from urllib.parse import parse_qs, urlsplit

    return parse_qs(urlsplit(redirect).query)["code"][0]


async def exchange(client_id: str, code: str, code_verifier: str, redirect: str = REDIRECT):
    async with async_session_factory()() as db:
        return await service.token(
            db,
            {
                "grant_type": ["authorization_code"],
                "client_id": [client_id],
                "code": [code],
                "code_verifier": [code_verifier],
                "redirect_uri": [redirect],
            },
            origin=ORIGIN,
        )


async def check(token: str) -> bool:
    async with async_session_factory()() as db:
        answer = await service.introspect(
            db, token, resource=RESOURCE, source="192.0.2.10", user_agent="ua"
        )
    return bool(answer["active"])


async def connected(http: httpx.AsyncClient) -> tuple[Any, dict[str, Any]]:
    """Register, file, approve as the operator, continue and exchange: a connected client."""
    v = verifier()
    client = await register()
    filed = await file(client.id, v)
    response = await http.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "executed", response.text
    pair = await exchange(client.id, code_of(await continue_(filed.handle)), v)
    return client, pair


def rows(table: str) -> list[dict[str, Any]]:
    with get_sync_engine().connect() as conn:
        return [
            dict(r) for r in conn.execute(text(f"SELECT * FROM {table}")).mappings()
        ]  # noqa: S608
