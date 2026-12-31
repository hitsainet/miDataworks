"""MCP client approval (ENH-015; 025 FTDD §3.3): connected clients, authorization requests, tokens,
and the old static token's use.

**Nothing secret is stored.** A token, a one-time code, a per-client key and the waiting page's
secret are each stored as their SHA-256 hex digest only (FPRD FR-10, FR-16, §8).
``tests/unit/mcp_auth/test_leak.py`` reads every row and fails on a plain or encoded value.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..core.database import Base

CLIENT_KINDS: tuple[str, ...] = ("oauth", "key")
AUTHORIZATION_STATUSES: tuple[str, ...] = (
    "pending",
    "approved",
    "denied",
    "expired",
    "issued",
    "exchanged",
)
TOKEN_KINDS: tuple[str, ...] = ("access", "refresh", "key")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class McpClient(Base):
    """One client: registered by DCR (``oauth``) or named by the operator (``key``)."""

    __tablename__ = "dw_mcp_clients"
    __table_args__ = (
        CheckConstraint(_in("kind", CLIENT_KINDS), name="kind_valid"),
        CheckConstraint("length(name) > 0", name="name_present"),
        Index("ix_dw_mcp_clients_approved_at", "approved_at"),
    )

    #: Also the public ``client_id`` (``mdw_cl_`` and 22 base64url characters; contract ``ClientId``).
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    redirect_uris: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    #: The DCR metadata as sent (no secret is ever accepted there; a public client).
    metadata_doc: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    registered_from: Mapped[str | None] = mapped_column(Text)
    registered_user_agent: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_source: Mapped[str | None] = mapped_column(Text)
    last_user_agent: Mapped[str | None] = mapped_column(Text)
    #: The resource its tokens are bound to (``{origin}/mcp``); None for a per-client key.
    resource: Mapped[str | None] = mapped_column(Text)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(Text)
    #: ``operator``, ``refresh_token_reuse`` or ``authorization_code_reuse`` (ConnectedClientRow).
    revoked_reason: Mapped[str | None] = mapped_column(String(32))


class McpAuthorization(Base):
    """One ``/authorize`` request: the approval it filed, then its one-time code."""

    __tablename__ = "dw_mcp_authorizations"
    __table_args__ = (
        CheckConstraint(_in("status", AUTHORIZATION_STATUSES), name="status_valid"),
        Index("ix_dw_mcp_authorizations_client_created", "client_id", "created_at"),
        Index("ix_dw_mcp_authorizations_code_hash", "code_hash", unique=True),
        Index("ix_dw_mcp_authorizations_approval_id", "approval_id"),
        Index("ix_dw_mcp_authorizations_handle_hash", "handle_hash", unique=True),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("dw_mcp_clients.id", ondelete="CASCADE"), nullable=False
    )
    approval_id: Mapped[str | None] = mapped_column(String(40))
    redirect_uri: Mapped[str] = mapped_column(Text, nullable=False)
    code_challenge: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str | None] = mapped_column(Text)
    resource: Mapped[str] = mapped_column(Text, nullable=False)
    #: The OAuth origin the request arrived on (``iss`` of every answer to it).
    issuer: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    #: SHA-256 of the waiting page's handle (contract ``AuthorizePendingAnswer.handle``).
    handle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    code_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class McpToken(Base):
    """An access token, a refresh token or a per-client key: the hash only."""

    __tablename__ = "dw_mcp_tokens"
    __table_args__ = (
        CheckConstraint(_in("kind", TOKEN_KINDS), name="kind_valid"),
        Index("ix_dw_mcp_tokens_token_hash", "token_hash", unique=True),
        Index("ix_dw_mcp_tokens_client_id", "client_id"),
        Index("ix_dw_mcp_tokens_expires_at", "expires_at"),
        Index("ix_dw_mcp_tokens_grant_id", "grant_id"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("dw_mcp_clients.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The authorization (``mcpa_…``) whose code started this grant; every rotation keeps it, so
    #: revoking one token of a grant ends both (FR-13). None for a per-client key.
    grant_id: Mapped[str | None] = mapped_column(String(40))
    #: ``{origin}/mcp``; None for a per-client key (accepted on every origin of the app).
    resource: Mapped[str | None] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, nullable=False, default="full")
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    #: None for a per-client key (it lasts until revoked).
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_source: Mapped[str | None] = mapped_column(Text)
    #: The refresh token this one replaced (rotation), and the one that replaced it.
    rotated_from: Mapped[str | None] = mapped_column(String(40))
    replaced_by: Mapped[str | None] = mapped_column(String(40))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(Text)


class McpLegacyTokenUse(Base):
    """Uses of the old static MCP token, per source and user agent (FR-18; BRD D5, BR-11)."""

    __tablename__ = "dw_mcp_legacy_token_uses"

    source: Mapped[str] = mapped_column(Text, primary_key=True)
    user_agent: Mapped[str] = mapped_column(Text, primary_key=True)
    count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    first_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
