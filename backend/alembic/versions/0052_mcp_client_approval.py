"""ENH-015 (025 FTDD §3.3): MCP client approval.

Four new tables: ``dw_mcp_clients`` (each connected client), ``dw_mcp_authorizations`` (each
``/authorize`` request, the approval it filed and its one-time code), ``dw_mcp_tokens`` (access and
refresh tokens and per-client keys) and ``dw_mcp_legacy_token_uses`` (uses of the old static MCP
token, per source). Tokens, codes, keys and the waiting page's secret are stored as SHA-256 only.
New tables only: no existing row changes, and the downgrade drops them.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CLIENTS = "dw_mcp_clients"
AUTHS = "dw_mcp_authorizations"
TOKENS = "dw_mcp_tokens"
LEGACY = "dw_mcp_legacy_token_uses"


def _ts(name: str, *, nullable: bool = True, default: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.func.now() if default else None,
    )


def upgrade() -> None:
    op.create_table(
        CLIENTS,
        sa.Column("id", sa.String(40), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("redirect_uris", postgresql.JSONB(), nullable=False),
        sa.Column("metadata_doc", postgresql.JSONB(), nullable=False),
        _ts("registered_at", nullable=False, default=True),
        sa.Column("registered_from", sa.Text()),
        sa.Column("registered_user_agent", sa.Text()),
        sa.Column("approved_by", sa.Text()),
        _ts("approved_at"),
        _ts("last_used_at"),
        sa.Column("last_source", sa.Text()),
        sa.Column("last_user_agent", sa.Text()),
        sa.Column("resource", sa.Text()),
        _ts("revoked_at"),
        sa.Column("revoked_by", sa.Text()),
        sa.Column("revoked_reason", sa.String(32)),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CLIENTS}")),
        sa.CheckConstraint("kind IN ('oauth', 'key')", name=op.f(f"ck_{CLIENTS}_kind_valid")),
        sa.CheckConstraint("length(name) > 0", name=op.f(f"ck_{CLIENTS}_name_present")),
    )
    op.create_index("ix_dw_mcp_clients_approved_at", CLIENTS, ["approved_at"])

    op.create_table(
        AUTHS,
        sa.Column("id", sa.String(40), nullable=False),
        sa.Column("client_id", sa.String(40), nullable=False),
        sa.Column("approval_id", sa.String(40)),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("code_challenge", sa.Text(), nullable=False),
        sa.Column("state", sa.Text()),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("source", sa.Text()),
        sa.Column("user_agent", sa.Text()),
        sa.Column("handle_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("code_hash", sa.String(64)),
        _ts("code_expires_at"),
        _ts("code_used_at"),
        _ts("created_at", nullable=False, default=True),
        _ts("expires_at", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{AUTHS}")),
        sa.ForeignKeyConstraint(
            ["client_id"],
            [f"{CLIENTS}.id"],
            name=op.f(f"fk_{AUTHS}_client_id_{CLIENTS}"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'expired', 'issued', 'exchanged')",
            name=op.f(f"ck_{AUTHS}_status_valid"),
        ),
    )
    op.create_index("ix_dw_mcp_authorizations_client_created", AUTHS, ["client_id", "created_at"])
    op.create_index("ix_dw_mcp_authorizations_code_hash", AUTHS, ["code_hash"], unique=True)
    op.create_index("ix_dw_mcp_authorizations_approval_id", AUTHS, ["approval_id"])
    op.create_index("ix_dw_mcp_authorizations_handle_hash", AUTHS, ["handle_hash"], unique=True)

    op.create_table(
        TOKENS,
        sa.Column("id", sa.String(40), nullable=False),
        sa.Column("client_id", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("grant_id", sa.String(40)),
        sa.Column("resource", sa.Text()),
        sa.Column("scope", sa.Text(), nullable=False),
        _ts("issued_at", nullable=False, default=True),
        _ts("expires_at"),
        _ts("last_used_at"),
        sa.Column("last_source", sa.Text()),
        sa.Column("rotated_from", sa.String(40)),
        sa.Column("replaced_by", sa.String(40)),
        _ts("revoked_at"),
        sa.Column("revoked_reason", sa.Text()),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TOKENS}")),
        sa.ForeignKeyConstraint(
            ["client_id"],
            [f"{CLIENTS}.id"],
            name=op.f(f"fk_{TOKENS}_client_id_{CLIENTS}"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "kind IN ('access', 'refresh', 'key')", name=op.f(f"ck_{TOKENS}_kind_valid")
        ),
    )
    op.create_index("ix_dw_mcp_tokens_token_hash", TOKENS, ["token_hash"], unique=True)
    op.create_index("ix_dw_mcp_tokens_client_id", TOKENS, ["client_id"])
    op.create_index("ix_dw_mcp_tokens_expires_at", TOKENS, ["expires_at"])
    op.create_index("ix_dw_mcp_tokens_grant_id", TOKENS, ["grant_id"])

    op.create_table(
        LEGACY,
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), nullable=False),
        sa.Column("count", sa.BigInteger(), nullable=False),
        _ts("first_used_at", nullable=False),
        _ts("last_used_at", nullable=False),
        sa.PrimaryKeyConstraint("source", "user_agent", name=op.f(f"pk_{LEGACY}")),
    )


def downgrade() -> None:
    op.drop_table(LEGACY)
    op.drop_index("ix_dw_mcp_tokens_grant_id", table_name=TOKENS)
    op.drop_index("ix_dw_mcp_tokens_expires_at", table_name=TOKENS)
    op.drop_index("ix_dw_mcp_tokens_client_id", table_name=TOKENS)
    op.drop_index("ix_dw_mcp_tokens_token_hash", table_name=TOKENS)
    op.drop_table(TOKENS)
    op.drop_index("ix_dw_mcp_authorizations_handle_hash", table_name=AUTHS)
    op.drop_index("ix_dw_mcp_authorizations_approval_id", table_name=AUTHS)
    op.drop_index("ix_dw_mcp_authorizations_code_hash", table_name=AUTHS)
    op.drop_index("ix_dw_mcp_authorizations_client_created", table_name=AUTHS)
    op.drop_table(AUTHS)
    op.drop_index("ix_dw_mcp_clients_approved_at", table_name=CLIENTS)
    op.drop_table(CLIENTS)
