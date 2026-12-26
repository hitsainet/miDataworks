"""Judge independence for J-Lens sets (feature 026, FR-026.33; FTDD §6.6; FTID I13).

Three warnings, never a refusal (D34): ``judge_is_subject`` (the labeler is the set's subject
model), ``judge_is_labeler`` (an annotation judge is a row's existing labeler; ``rows`` counts
them), ``judge_not_reported`` (an identity reads "not reported"; never counted independent).
Registered as a label-run preflight WARNING check by import (``REGISTRATION_MODULES``); the T-35
judge-versus-generator refusal (``services/generation/independence.py``) is untouched.

``matches(a, b)``: the two ids are of one model family (``services/generation/model_families.
same_family``; 027 FR-027.6), so another size or a quantised republish of the subject matches, under
the operator's alias table (TD-027-1): the preflight passes ``WarningContext.family_aliases``, and
:func:`recompute`'s callers pass ``family_aliases.load(session)``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..generation.model_families import same_family
from ..label_run_preflight import WarningContext, register_warning

JLENS_CHAT_SUFFIXES: tuple[str, ...] = ("-instruct", "-it", "-chat")
NOT_REPORTED = "not reported"


def matches(a: str | None, b: str | None, aliases: Mapping[str, str] | None = None) -> bool:
    """One model family (027 FR-027.6): delegates to ``model_families.same_family``."""
    if not a or not b or NOT_REPORTED in (a, b):
        return False
    return same_family(a, b, aliases)


def _identity(model_id: str | None, revision: str | None) -> str:
    return f"{model_id or NOT_REPORTED}@{revision or NOT_REPORTED}"


def warnings_for(
    *,
    role: str,
    model_id: str | None,
    revision: str | None,
    subject_model: str | None,
    run_kind: str,
    run_id: str,
    existing_labelers: Mapping[str, int] | None = None,
    aliases: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The warnings of one labeler, judge, classifier or generator."""
    if role not in ("judge", "classifier", "generator"):
        return []
    who = _identity(model_id, revision)
    base = {"role": role, "identity": who, "run_kind": run_kind, "run_id": run_id}
    out: list[dict[str, Any]] = []
    if not model_id or model_id == NOT_REPORTED:
        out.append(
            {
                "code": "judge_not_reported",
                "other": subject_model or NOT_REPORTED,
                "rows": None,
                **base,
            }
        )
        return out
    if subject_model and matches(model_id, subject_model, aliases):
        out.append({"code": "judge_is_subject", "other": subject_model, "rows": None, **base})
    for labeler, rows in sorted((existing_labelers or {}).items()):
        if matches(model_id, labeler, aliases):
            out.append({"code": "judge_is_labeler", "other": labeler, "rows": int(rows), **base})
    return out


def check_independence(context: WarningContext) -> list[dict[str, Any]]:
    return warnings_for(
        role=context.role,
        model_id=context.model_id,
        revision=context.model_revision,
        subject_model=context.subject_model,
        run_kind=context.run_kind,
        run_id=context.run_id,
        existing_labelers=context.existing_labelers,
        aliases=context.family_aliases,
    )


register_warning(check_independence)


def recompute(
    runs: Sequence[Any],
    existing_labelers: Mapping[str, int],
    subject_model: str | None,
    aliases: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The set build's warnings over its bound label runs (D49): recomputed from each run's
    identity, never copied from a stale run row."""
    out: list[dict[str, Any]] = []
    for run in runs:
        identity = dict(run.labeler_identity or {})
        out.extend(
            warnings_for(
                role="judge" if run.kind in ("judge", "aggregate") else str(run.kind),
                model_id=identity.get("model_id"),
                revision=identity.get("model_revision"),
                subject_model=subject_model,
                run_kind="label_run",
                run_id=str(run.id),
                existing_labelers=existing_labelers,
                aliases=aliases,
            )
        )
    return out
