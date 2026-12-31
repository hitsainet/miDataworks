"""The socket peer, recorded before ``X-Forwarded-*`` rewrites ``scope["client"]`` (review 2026-12-02).

uvicorn runs with ``--no-proxy-headers``; ``create_app`` applies ``ProxyHeadersMiddleware`` itself
(scheme and client for everything else, as before) and, outside it, ``SocketPeerMiddleware``,
which stores the untouched peer under ``SOCKET_PEER``. The MCP OAuth source rule (ENH015-F7-CFIP)
must test the REAL peer against ``MCP_OAUTH_TRUSTED_PROXIES``: behind ingress-nginx,
``X-Forwarded-For`` is the address the ingress was reached from (the tunnel host for every public
client), so a rewritten peer put the tunnel host on every approval card.
"""

from __future__ import annotations

from typing import Any

SOCKET_PEER = "midataworks.socket_peer"


class SocketPeerMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            scope[SOCKET_PEER] = client[0] if client else None
        await self.app(scope, receive, send)


def socket_peer(request: Any) -> str | None:
    """The recorded socket peer, else (an app built without the middleware) ``request.client``."""
    if SOCKET_PEER in request.scope:
        peer: str | None = request.scope[SOCKET_PEER]
        return peer
    return request.client.host if request.client else None
