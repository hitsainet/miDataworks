"""The FastAPI app with Socket.IO mounted (ADR-002, ADR-008, ADR-013; Foundation task 3.x).

``app`` is the ASGI entry point: Socket.IO wraps FastAPI, answering on ``/api/ws/socket.io`` and
passing everything else through. ``fastapi_app`` is the FastAPI instance (tests read its routes).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import socketio
from fastapi import FastAPI

from .api.v1.router import ROUTERS
from .core.agent_origin import AgentOriginMiddleware, mark_gated_routes
from .core.config import get_settings
from .core.errors import install_error_handlers
from .core.logging import configure_logging, register_secret
from .core.websocket import SOCKETIO_PATH, sio


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Process start: the runtime setting overrides first (feature 012), then the operator
    registry installed as 002's port (FTID 003 3.4)."""
    from .core.runtime_settings import refresh_from_database

    refresh_from_database()  # before anything reads a runtime-writable setting
    from .core import legacy_names

    # Feature 020 (T1): record the old sibling environment names this API process read.
    await asyncio.to_thread(legacy_names.touch_sync, role="api")
    from .operators.registry import install_process_registry

    install_process_registry()
    from .services import labeling_ports

    labeling_ports.install()  # feature 005 into 003's endpoint port and 002's bindings
    from .services.generation import install as generation_install

    generation_install.install()  # feature 007 into 002's bindings and 006's metric registry
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    register_secret(settings.settings_encryption_key.get_secret_value())
    register_secret(settings.internal_api_secret.get_secret_value())
    application = FastAPI(
        title="miDataworks",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    # ENH-015 (contract origins): an http OAuth origin that is not loopback refuses the start.
    from .mcp_server import origins as mcp_origins

    try:
        mcp_origins.load()
    except mcp_origins.OriginConfigError as exc:
        raise SystemExit(str(exc)) from exc
    install_error_handlers(application)
    # ENH-015: the client-connection approval's executor, in every API process (an approve without
    # it answers APPROVAL_EXECUTOR_MISSING; tests/unit/mcp_auth/test_approval.py).
    from .services.mcp_auth import approval as mcp_client_approval

    mcp_client_approval.register()
    # Every request: a malformed agent header is refused, agent activity is recorded (010 3.1).
    application.add_middleware(AgentOriginMiddleware)
    for router in ROUTERS:
        mark_gated_routes(router)  # before include: include_router copies openapi_extra
        application.include_router(router)
    # Outermost, in this order (review 2026-12-02, ENH015-F7-CFIP): record the socket peer, then
    # apply X-Forwarded-* (uvicorn runs --no-proxy-headers; docker-entrypoint.sh).
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from .core.socket_peer import SocketPeerMiddleware

    application.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")
    application.add_middleware(SocketPeerMiddleware)
    return application


fastapi_app = create_app()
app = socketio.ASGIApp(sio, other_asgi_app=fastapi_app, socketio_path=SOCKETIO_PATH.lstrip("/"))
