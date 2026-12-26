"""The operator's model-family alias table (TD-027-1, operator decision 2026-12-18; 027 OQ-3).

``model_families`` strips a model id to its family key; this table lets the operator say that one
key is another family (a fine-tune published under its own name, ``acme-support-7b`` ->
``llama-3.1``). **The one loader** is :func:`load` (and :func:`load_async`, the same query on an
async session; :func:`load_now`, the same on a session of its own): every family decision calls it
when it decides and passes the mapping into ``model_families`` / ``rules.judge_family_conflicts``,
so the API, the Celery workers and the operators all read the same table and nothing is cached.

Writes are append-only history (``dw_model_family_aliases``): a ``set`` row names the family, a
``clear`` row ends the alias and is kept. Who and origin come from the caller (the route's
``_alias_author``); an agent never writes here directly: its request waits for the operator
(``family_alias_write``) and is recorded as the operator's change once approved.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ...core.errors import AppError
from ...models.model_family_alias import KEY_PATTERN, ModelFamilyAlias
from . import model_families

HISTORY_LIMIT = 100
_KEY = re.compile(KEY_PATTERN)


def _rows(session: Session) -> list[ModelFamilyAlias]:
    return list(
        session.execute(
            select(ModelFamilyAlias).order_by(
                ModelFamilyAlias.created_at.desc(), ModelFamilyAlias.id.desc()
            )
        ).scalars()
    )


def _in_force(rows: list[ModelFamilyAlias]) -> dict[str, ModelFamilyAlias]:
    """The latest row per key, kept only when it is a ``set`` (rows newest first)."""
    seen: dict[str, ModelFamilyAlias] = {}
    for row in rows:
        seen.setdefault(row.alias_key, row)
    return {k: r for k, r in seen.items() if r.action == "set" and r.family}


def load(session: Session) -> dict[str, str]:
    """The aliases in force, key -> family: what every family decision passes in."""
    return {k: str(r.family) for k, r in _in_force(_rows(session)).items()}


async def load_async(db: AsyncSession) -> dict[str, str]:
    result: dict[str, str] = await db.run_sync(load)
    return result


def load_now() -> dict[str, str]:
    """:func:`load` on a short session of its own (workers and operators without one)."""
    from ...core.database import sync_session_factory

    with sync_session_factory()() as session:
        return load(session)


def _as_dict(row: ModelFamilyAlias) -> dict[str, Any]:
    return {
        "key": row.alias_key,
        "action": row.action,
        "family": row.family,
        "reason": row.reason,
        "set_by": row.set_by,
        "origin": row.origin,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def view(session: Session, model_id: str | None = None) -> dict[str, Any]:
    """The aliases in force, their history (newest first) and, given a model id, a preview of the
    family key it gives with and without the aliases."""
    rows = _rows(session)
    in_force = _in_force(rows)
    out: dict[str, Any] = {
        "aliases": [_as_dict(r) for _, r in sorted(in_force.items())],
        "history": [_as_dict(r) for r in rows[:HISTORY_LIMIT]],
        "preview": None,
    }
    if model_id is not None and model_id.strip():
        aliases = {k: str(r.family) for k, r in in_force.items()}
        out["preview"] = {
            "model_id": model_id,
            "key": model_families.family_key(model_id),
            "family": model_families.family_key(model_id, aliases),
            "families": sorted(model_families.family_keys(model_id, aliases)),
        }
    return out


def _refuse(code: str, message: str, **details: Any) -> AppError:
    return AppError(message, code=code, status_code=422, details=details or None)


def normal_key(value: str, what: str = "key") -> str:
    key = str(value or "").strip().lower()
    if not _KEY.fullmatch(key):
        raise _refuse(
            "family_alias_key_invalid",
            f"A family {what} is lower case letters, digits, '.', '-' and '_', starting with a "
            "letter or digit, at most 128 characters (as the preview's 'key' shows it).",
            **{what: value},
        )
    return key


def _reason(reason: str | None) -> str:
    text = (reason or "").strip()
    if not text:
        raise _refuse(
            "override_reason_required",
            "Give a reason for changing a model-family alias; it is kept in the alias history.",
        )
    return text


def set_alias(
    session: Session, *, key: str, family: str, reason: str, set_by: str, origin: str = "operator"
) -> ModelFamilyAlias:
    alias_key, target = normal_key(key), normal_key(family, "family")
    if alias_key == target:
        raise _refuse(
            "family_alias_self",
            "An alias maps a key to a DIFFERENT family; this key already is that family.",
            key=alias_key,
        )
    row = ModelFamilyAlias(
        alias_key=alias_key,
        action="set",
        family=target,
        reason=_reason(reason),
        set_by=set_by,
        origin=origin,  # the caller's REAL origin: the table check is the second wall
    )
    session.add(row)
    session.commit()
    return row


def clear_alias(
    session: Session, *, key: str, reason: str, set_by: str, origin: str = "operator"
) -> ModelFamilyAlias:
    alias_key = normal_key(key)
    if alias_key not in _in_force(_rows(session)):
        raise AppError(
            f"No alias is in force for the family key {alias_key}.",
            code="family_alias_not_found",
            status_code=404,
            details={"key": alias_key},
        )
    row = ModelFamilyAlias(
        alias_key=alias_key,
        action="clear",
        family=None,
        reason=_reason(reason),
        set_by=set_by,
        origin=origin,
    )
    session.add(row)
    session.commit()
    return row
