"""Review 2026-12-12: a token-check answer with a non-object entry is refused as a protocol
error (``MiWorkbenchNotJson``), never silently filtered into a shorter list that later fails a
strict zip with a bare ``ValueError`` (an HTTP 500 instead of the documented 502)."""

from __future__ import annotations

import httpx
import pytest

from src.clients import miworkbench_client as mc


def _client(monkeypatch: pytest.MonkeyPatch, body: object) -> mc.MiWorkbenchClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    monkeypatch.setattr(mc, "TRANSPORT", httpx.MockTransport(handler))
    return mc.MiWorkbenchClient("http://miworkbench.test")


def test_a_non_object_entry_is_a_protocol_error(monkeypatch: pytest.MonkeyPatch) -> None:
    body = [{"token": "a", "ids": [1], "n_tokens": 1, "usable": True}, "b"]
    with _client(monkeypatch, body) as client, pytest.raises(mc.MiWorkbenchNotJson):
        client.token_check("m1", ["a", "b"])


def test_one_object_per_string_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    body = [{"token": "a", "ids": [1], "n_tokens": 1, "usable": True}]
    with _client(monkeypatch, body) as client:
        assert client.token_check("m1", ["a"]) == body
