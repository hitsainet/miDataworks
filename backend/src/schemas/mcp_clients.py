"""Connected clients (ENH-015 FR-14 to FR-16): the operator's page, in the suite contract's shapes
(``ConnectedClientRow``, ``ClientKeyIssueAnswer``).

No model here carries a token, a code or a hash. The one exception is
:class:`McpClientKeyIssued`'s ``key``, the per-client key shown ONCE (FR-16); no route reads it
again.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..models.mcp_client import CLIENT_KINDS
from .answers_common import closed_enum

REVOKED_REASONS: tuple[str, ...] = ("operator", "refresh_token_reuse", "authorization_code_reuse")


class McpClientOut(BaseModel):
    """One connected client (FR-14; contract ``ConnectedClientRow``)."""

    client_id: str = Field(description="The client id (also its OAuth client_id).")
    client_name: str
    kind: str = closed_enum(CLIENT_KINDS, description="oauth (connected itself) or key.")
    redirect_uris: list[str]
    resource: str | None = Field(
        description="The MCP address its tokens are bound to; null for a per-client key."
    )
    approved_by: str
    approved_at: datetime
    last_used_at: datetime | None
    last_source_address: str | None
    last_user_agent: str | None
    status: str = closed_enum(("active", "revoked"))
    revoked_at: datetime | None
    revoked_by: str | None
    revoked_reason: str | None = Field(
        json_schema_extra={"enum": [*REVOKED_REASONS, None]},
        description="Why it was revoked; null while active.",
    )


class McpClientList(BaseModel):
    clients: list[McpClientOut]


class McpClientKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200, description="What the key is for.")


class McpClientKeyIssued(BaseModel):
    """FR-16 (contract ``ClientKeyIssueAnswer``): the key is shown ONCE; only its hash is kept."""

    client_id: str
    client_name: str
    kind: Literal["key"] = "key"
    key: str = Field(description="Shown once. Use it as the bearer token; it cannot be read again.")
    shown_once: Literal[True] = True
