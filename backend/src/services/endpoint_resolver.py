"""The endpoint-role contract: one function turns a role into an endpoint (FR-005.3 – FR-005.5).

Rules (FTDD 005 section 6.1; FPRD 005 section 7.4 item 3):

- ``classifier`` uses its own row.
- ``judge``: ``use = own`` its own row; ``same_as_classifier`` takes the base URL and key from the
  classifier and keeps the JUDGE's protocol and model (handoff section 4a); ``none`` is
  unconfigured.
- ``generation`` and ``embeddings`` take base URL, key and model from the resolved judge unless set
  separately; their protocols are fixed by role (chat completions; ``/v1/embeddings`` or TEI).

A role that resolves to no base URL or no model raises :class:`RoleUnconfigured` naming the
Settings field to fill. Every feature calls :func:`resolve` (004 embeddings, 007 generation, 009
probe verdicts, 003's Data Designer relay through ``operators/endpoint_port``); an AST test forbids
reading ``dw_endpoint_roles`` for resolution anywhere else. Keys are decrypted here and held in
memory only (``repr=False``); they are never logged or persisted.

A key is bound to the origin it was entered for (``core/key_binding.py``, 2026-10-20): a row whose
stored key origin is not its base URL's origin resolves with NO key, and every resolved endpoint
carries ``key_origin`` so each sender checks it again against the URL it is about to call.

**Locality and data** (ENH-011 DW-2): every resolved endpoint carries its ``locality`` (``local`` or
``external``, ``core/endpoint_locality``), computed here from the base URL it will call, so an
inherited role follows the URL it inherits. :func:`resolve` and :func:`resolve_async` take
``data=`` as a REQUIRED keyword (what the call sends: ``RowsOf`` or ``NO_ROW_DATA`` with a reason)
and refuse marked rows to an external endpoint (``services/endpoint_data_guard``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ..core.encryption import decrypt_value
from ..core.endpoint_locality import locality_of
from ..core.errors import AppError
from ..core.key_binding import key_for
from ..models.endpoint_role import INHERITING_ROLES, ROLES, EndpointRole

if TYPE_CHECKING:
    from .endpoint_data_guard import RowData

#: Protocols fixed by role (FR-005.4). ``embeddings`` keeps a stored choice between the two.
FIXED_PROTOCOL: dict[str, str] = {"generation": "openai_chat"}


class _RoleRow(Protocol):
    role: str
    protocol: str | None
    base_url: str | None
    model_id: str | None
    api_key_ciphertext: str | None
    api_key_origin: str | None
    inherit_from_judge: bool
    use_mode: str


class RoleUnconfigured(AppError):
    """``409 ROLE_UNCONFIGURED``; ``details.setting`` names the Settings field."""

    status_code = 409
    code = "ROLE_UNCONFIGURED"


@dataclass(frozen=True)
class ResolvedRoleEndpoint:
    role: str
    protocol: str
    base_url: str
    model_id: str
    api_key: str | None = field(default=None, repr=False)
    #: The role whose base URL and key this endpoint uses, when not its own.
    inherited_from: str | None = None
    #: The origin ``api_key`` was entered for; senders send the key to that origin only.
    key_origin: str | None = None
    #: ENH-011 DW-2: ``local`` or ``external`` for ``base_url`` (filled by ``resolve_from_rows``).
    locality: str | None = None
    locality_basis: str | None = None
    #: The operator's one-run override this call uses (``endpoint_data_guard``), or None.
    override: dict[str, Any] | None = None
    #: Warnings about undeclared data sent to an external endpoint (never row text).
    data_warnings: tuple[dict[str, Any], ...] = ()

    def snapshot(self) -> dict[str, Any]:
        """What a run records about its endpoint: NEVER the key. A run that went through on an
        operator override records it, with its reason (ENH-011 DW-2, Q2b)."""
        out: dict[str, Any] = {
            "role": self.role,
            "protocol": self.protocol,
            "base_url": self.base_url,
            "model_id": self.model_id,
            "inherited_from": self.inherited_from,
        }
        if self.override is not None:
            out["external_endpoint_override"] = dict(self.override)
        return out


def _unconfigured(role: str, field_name: str, why: str) -> RoleUnconfigured:
    return RoleUnconfigured(
        f"The {role} endpoint is not configured: {why}. Fill in Settings → Endpoints → {role} → "
        f"{field_name.replace('_', ' ')}.",
        details={"role": role, "setting": f"endpoint_roles.{role}.{field_name}"},
    )


def _key(row: _RoleRow | None) -> tuple[str | None, str | None]:
    """(key, its origin) for ``row``'s own base URL; (None, None) when the stored key was entered
    for another origin, or for none."""
    if row is None or row.api_key_ciphertext is None:
        return None, None
    key = key_for(
        row.base_url,
        decrypt_value(row.api_key_ciphertext, setting_key=f"endpoint_role:{row.role}"),
        row.api_key_origin,
    )
    return (key, row.api_key_origin) if key is not None else (None, None)


def resolve_from_rows(role: str, rows: Mapping[str, _RoleRow]) -> ResolvedRoleEndpoint:
    """The pure resolution rule over the stored rows, with the locality of the URL it calls."""
    resolved = _resolve_rows(role, rows)
    answer = locality_of(resolved.base_url, resolved.protocol)
    return replace(resolved, locality=answer.locality, locality_basis=answer.basis)


def _resolve_rows(role: str, rows: Mapping[str, _RoleRow]) -> ResolvedRoleEndpoint:
    if role not in ROLES:
        raise AppError(f"{role!r} is not an endpoint role.", code="UNKNOWN_ROLE", status_code=422)
    row = rows.get(role)

    if role == "classifier":
        return _own(role, row)

    if role == "judge":
        if row is None:
            raise _unconfigured(role, "base_url", "no judge endpoint is set")
        if row.use_mode == "none":
            raise _unconfigured(role, "use_mode", "the judge's Use is set to none")
        if row.use_mode == "same_as_classifier":
            classifier = rows.get("classifier")
            if classifier is None or not classifier.base_url:
                raise _unconfigured(
                    "classifier", "base_url", "the judge uses the classifier's endpoint"
                )
            if not row.model_id:
                raise _unconfigured(role, "model_id", "no judge model is chosen")
            key, key_origin = _key(classifier)
            return ResolvedRoleEndpoint(
                role,
                row.protocol or "openai_chat",
                classifier.base_url,
                row.model_id,
                key,
                "classifier",
                key_origin,
            )
        return _own(role, row, default_protocol="openai_chat")

    # generation, embeddings
    assert role in INHERITING_ROLES
    if row is not None and not row.inherit_from_judge:
        return _own(
            role,
            row,
            default_protocol=FIXED_PROTOCOL.get(role, "openai_embeddings"),
            fixed=FIXED_PROTOCOL.get(role),
        )
    try:
        judge = _resolve_rows("judge", rows)
    except RoleUnconfigured:
        raise _unconfigured(
            role, "base_url", "it inherits the judge's endpoint, and the judge has none"
        ) from None
    model = row.model_id if row is not None and row.model_id else judge.model_id
    protocol = FIXED_PROTOCOL.get(role) or (
        row.protocol if row is not None and row.protocol else "openai_embeddings"
    )
    return ResolvedRoleEndpoint(
        role,
        protocol,
        judge.base_url,
        model,
        judge.api_key,
        judge.inherited_from or "judge",
        judge.key_origin,
    )


TYPESAFE = "typesafe_systemone"
TYPESAFE_DEFAULT_MODEL = "jev-latest"


def _own(
    role: str,
    row: _RoleRow | None,
    *,
    default_protocol: str | None = None,
    fixed: str | None = None,
) -> ResolvedRoleEndpoint:
    if row is None or not row.base_url:
        raise _unconfigured(role, "base_url", "no endpoint URL is set")
    protocol = fixed or row.protocol or default_protocol
    # TypeSafe's API (FR-005.56, D58): an unset model means its stable alias, ``jev-latest``.
    model_id = row.model_id or (TYPESAFE_DEFAULT_MODEL if protocol == TYPESAFE else None)
    if not model_id:
        raise _unconfigured(role, "model_id", "no model is chosen")
    if protocol is None:
        raise _unconfigured(role, "protocol", "no protocol is chosen")
    key, key_origin = _key(row)
    return ResolvedRoleEndpoint(role, protocol, row.base_url, model_id, key, key_origin=key_origin)


def resolve(role: str, session: Session | None = None, *, data: RowData) -> ResolvedRoleEndpoint:
    """Resolve through a sync session (workers, the operator port). ``data`` is what the call
    sends (ENH-011 DW-2): marked rows to an external endpoint are refused here."""
    from . import endpoint_data_guard

    if session is not None:
        rows = {r.role: r for r in session.execute(select(EndpointRole)).scalars()}
        return endpoint_data_guard.apply(data, resolve_from_rows(role, rows))
    from ..core.database import get_sync_db

    with get_sync_db() as db:
        rows = {r.role: r for r in db.execute(select(EndpointRole)).scalars()}
        resolved = resolve_from_rows(role, rows)
    return endpoint_data_guard.apply(data, resolved)


async def price_of(db: AsyncSession, role: str | None) -> Decimal | None:
    """017 TD-017.44: the price per call the operator entered on ``role`` (the role whose server
    a run calls: ``inherited_from`` or its own), or None when not priced."""
    if role is None:
        return None
    row = await db.get(EndpointRole, role)
    return row.price_per_call_usd if row is not None else None


async def resolve_async(db: AsyncSession, role: str, *, data: RowData) -> ResolvedRoleEndpoint:
    """Resolve through the API's async session. ``data`` is what the call sends (ENH-011 DW-2):
    marked rows to an external endpoint are refused here, before anything is called."""
    from fastapi.concurrency import run_in_threadpool

    from . import endpoint_data_guard

    rows = {r.role: r for r in (await db.execute(select(EndpointRole))).scalars()}
    resolved = resolve_from_rows(role, rows)
    return await run_in_threadpool(endpoint_data_guard.apply, data, resolved)
