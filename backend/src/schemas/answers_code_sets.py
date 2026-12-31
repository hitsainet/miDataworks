"""The code sets the answer contract publishes as an ``enum``, ``const`` or ``pattern`` (train CL;
operator decision CLASSIFIER-EVIDENCE-ROW, 2026-11-29; miServer FR-044.16's ``code set introduced``
row, which FR-023.19 copies).

A field that was free may gain a set inside v1 only when the set is what miDataworks' own code can
send, and a test fails when the code's set grows without the contract. Three parts keep that true
(the design: miServer ``0xcc/reviews/train_cl_2026-11-29.md`` section 2; the same form in every
producer):

- **The declaration.** The model field renders its set and ``x-code-set: <name>`` from this
  registry through ``code_set(name)``; the values are never typed in by hand.
- **The writer** (``answers_contract.write``) refuses a body whose declarations
  ``contract_tools.code_set_problems`` finds unproven against ``registry()``.
- **The evidence test** (``tests/unit/contract/test_answers_code_sets.py``) runs the same check on
  the committed file with each entry's authority READ LIVE (a ``Literal``'s arguments, a StrEnum's
  members, a CHECK's ``IN`` list from the table metadata).

Revision 3 (train CL) registers three sets: ``token_tier``, the journey ``step`` and the publish
check ``outcome``.
"""

from __future__ import annotations

import enum
import re
import typing
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from .contract_tools import CODE_SET, ROLE_CODE_SET

#: The kinds of authority the decision accepts as "what the code can send". `format` (the operator's
#: answer of 2026-11-29 to train CL's question 6): a minting function's id format, for a `pattern`,
#: read by minting ids and matching them.
AUTHORITIES = ("Literal", "enum", "CHECK", "format")


@dataclass(frozen=True)
class CodeSet:
    """One set the contract publishes. `values` is what the model renders; `read()` reads `authority` live."""

    name: str
    values: tuple[Any, ...]
    authority: str
    read: Callable[[], frozenset[Any]]
    #: `enum` (the default), `const` (one value) or `pattern` (`values` holds the one regular expression).
    key: str = "enum"
    #: ROLE-SET-WIDENING (operator, 2026-12-13): a role set, which consumers must refuse a value of they do not
    #: know (FR-021.34); renders ``x-role-code-set: true``, under which the classifier rates a widening additive.
    role: bool = False

    def constraint(self) -> dict[str, Any]:
        out: dict[str, Any] = (
            {"enum": list(self.values)} if self.key == "enum" else {self.key: self.values[0]}
        )
        if self.role:
            out[ROLE_CODE_SET] = True
        return out


def literal_values(annotation: Any) -> frozenset[Any]:
    """The arguments of a `Literal[...]` (through `Optional`/unions of Literals)."""
    if typing.get_origin(annotation) is typing.Literal:
        return frozenset(typing.get_args(annotation))
    out: set[Any] = set()
    for arg in typing.get_args(annotation):
        if arg is not type(None):
            out |= literal_values(arg)
    return frozenset(out)


def enum_values(kind: type[enum.Enum]) -> frozenset[Any]:
    return frozenset(member.value for member in kind)


_IN = re.compile(r"^\s*\(?\s*(\w+)\s+IN\s*\((.*)\)\s*\)?\s*$", re.IGNORECASE | re.DOTALL)


def check_values(table: Any, constraint: str, column: str) -> frozenset[str]:
    """The quoted values of the CHECK named `constraint` on `table` (a SQLAlchemy `Table`), which must read
    `<column> IN ('a', 'b', ...)`. Anything else raises: a CHECK this cannot read proves nothing."""
    for c in table.constraints:
        if getattr(c, "name", None) == constraint:
            text = str(getattr(c, "sqltext", ""))
            found = _IN.match(text)
            if not found or found.group(1) != column:
                raise ValueError(f"{table.name}.{constraint} is not `{column} IN (...)`: {text!r}")
            return frozenset(
                v.replace("''", "'") for v in re.findall(r"'((?:[^']|'')*)'", found.group(2))
            )
    raise KeyError(f"{table.name} has no CHECK named {constraint!r}")


def minted_format(pattern: str, mint: Callable[[], str], samples: int = 64) -> frozenset[str]:
    """A ``format`` authority: ``pattern``, when every id ``mint`` makes matches it; otherwise the
    first id that does not, so the comparison with the published pattern fails."""
    compiled = re.compile(pattern)
    for _ in range(samples):
        made = mint()
        if not compiled.fullmatch(made):
            return frozenset({f"<minted {made!r}, not {pattern!r}>"})
    return frozenset({pattern})


def _build() -> dict[str, CodeSet]:
    """The entries, built on first use: their code lives in models and services, which import
    schemas, so nothing is imported here until a schema is generated or the registry is read."""
    from ..models.source_enums import TokenTier
    from ..services import approval_service
    from ..services.behaviour.journey import JOURNEY, StepKey
    from ..services.calibration.verdict import CalibrationGateVerdict
    from ..services.publishing.checks import Outcome
    from .dataset_version import WspRole

    entries = (
        # ``SourceSummary.token_tier`` (and ``SourceOut``'s): the column's CHECK
        # ``token_tier_valid`` is rendered from the same enum (``models/source.py``).
        CodeSet(
            "src.models.source_enums.TokenTier",
            tuple(t.value for t in TokenTier),
            "enum",
            lambda: enum_values(TokenTier),
        ),
        # ``BehaviourNextStep.step`` and ``BehaviourJourneyStep.step``: ``journey.walk`` sends
        # ``s.key`` of a ``JOURNEY`` step, and MyPy holds every key to ``StepKey``.
        CodeSet(
            "src.services.behaviour.journey.StepKey",
            tuple(s.key for s in JOURNEY),
            "Literal",
            lambda: literal_values(StepKey),
        ),
        # ``CheckRunOut.results[].outcome``: ``CheckOutcome.as_dict`` sends ``Outcome.value``, and
        # the check run's own ``repository`` row sends ``Outcome.NOTE`` (``publish_job.py``).
        CodeSet(
            "src.services.publishing.checks.Outcome",
            tuple(o.value for o in Outcome),
            "enum",
            lambda: enum_values(Outcome),
        ),
        # Revision 4: every approval id miDataworks sends is a ``dw_approvals`` row id, minted by
        # ``new_approval_id``: the approval reads, the gate's 202, an "Approve all" item (found rows
        # only), and the six references whose column is a foreign key to ``dw_approvals.id``.
        CodeSet(
            "src.services.approval_service.APPROVAL_ID_PATTERN",
            (approval_service.APPROVAL_ID_PATTERN,),
            "format",
            lambda: minted_format(
                approval_service.APPROVAL_ID_PATTERN, approval_service.new_approval_id
            ),
            key="pattern",
        ),
        # ROLE-SET-WIDENING (operator, 2026-12-13): ``WspMarkOut.role`` and ``WspPartitionOut.role`` send a
        # ``WspRole``; consumers refuse a role they do not know (FR-021.34), so the set is a role set.
        CodeSet(
            "src.schemas.dataset_version.WspRole",
            tuple(typing.get_args(WspRole)),
            "Literal",
            lambda: literal_values(WspRole),
            role=True,
        ),
        # 027 FR-027.10: ``CalibrationGateStatus.verdict`` sends what ``decide_calibration``
        # returns, held to this ``Literal`` by MyPy (the manifest's ``CalibrationGate.verdict``).
        CodeSet(
            "src.services.calibration.verdict.CalibrationGateVerdict",
            tuple(typing.get_args(CalibrationGateVerdict)),
            "Literal",
            lambda: literal_values(CalibrationGateVerdict),
        ),
    )
    return {entry.name: entry for entry in entries}


_SETS: dict[str, CodeSet] = {}


def code_sets() -> dict[str, CodeSet]:
    """name -> the set (revision 3: three entries)."""
    if not _SETS:
        _SETS.update(_build())
    return _SETS


def registry(sets: dict[str, CodeSet] | None = None) -> dict[str, dict[str, Any]]:
    """name -> the constraint the model renders (what ``code_set_problems`` checks against)."""
    return {name: e.constraint() for name, e in (code_sets() if sets is None else sets).items()}


def live_registry(sets: dict[str, CodeSet] | None = None) -> dict[str, dict[str, Any]]:
    """name -> the constraint as each authority reads it NOW (the evidence test's side)."""
    out: dict[str, dict[str, Any]] = {}
    for name, entry in (code_sets() if sets is None else sets).items():
        read = entry.read()
        if entry.key == "enum":
            out[name] = {"enum": sorted(read, key=repr)}
        else:
            out[name] = {entry.key: next(iter(read))}
        if entry.role:
            out[name][ROLE_CODE_SET] = True
    return out


def _declare(name: str) -> Callable[[dict[str, Any]], None]:
    def extra(schema: dict[str, Any]) -> None:
        schema.update(code_sets()[name].constraint())
        schema[CODE_SET] = name

    return extra


def code_set(name: str, **kwargs: Any) -> Any:
    """A field (or, inside ``Annotated``, a union member) that publishes registry entry ``name``
    as its set, declared beside it. The set is read when the schema is generated."""
    return Field(json_schema_extra=_declare(name), **kwargs)


def code_set_item(key: str, name: str) -> Any:
    """For an open ``dict`` item (``list[Annotated[dict[str, Any], code_set_item(...)]]``): the
    item stays open (``additionalProperties: true``) and gains one always-sent property ``key``
    whose set is registry entry ``name``."""

    def extra(schema: dict[str, Any]) -> None:
        prop: dict[str, Any] = {"type": "string"}
        _declare(name)(prop)
        schema.setdefault("properties", {})[key] = prop
        schema["required"] = sorted({*schema.get("required", []), key})

    return Field(json_schema_extra=extra)
