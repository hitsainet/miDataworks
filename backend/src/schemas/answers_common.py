"""Shared pieces of the answer models (feature 023, FTID §3.3).

The markers below change only what the OpenAPI document (and so the published answer contract)
says about a field; none of them changes what a route serves (DW3):

- ``may_be_absent()``: a field some answers leave out. The contract does not list it in
  ``required`` ("required" means always sent, DW4).
- ``closed_enum(values)``: a ``str`` field of an ENFORCED model whose values are a closed set in
  the code. The set is published as the field's ``enum``; Pydantic does not check it (DT2).
- ``literal_of(values)``: the same set as a ``Literal`` type, for the documented-only models,
  built from the one constant so the code keeps a single source.
- ``external_ref(schema_id)``: a field whose value is a published ``docs/schemas`` document; the
  contract references that document's ``$id`` (DW7).

``ErrorBody`` and ``ErrorEnvelope`` describe the one error shape every refusal leaves the API in
(``core/errors.py`` ``envelope``); the contract publishes it as ``errors.app``. No route declares
it, so the served OpenAPI components do not move.

``ApprovalPending`` is the approval gate's ``202`` (``core/agent_origin.py`` ``wrapper``); ``pending_or``
makes the one-of an own ``202`` answer and the pending one (FTASKS 5.1, 5.2). ``Unavailable`` is the MCP
server's answer when the backend or a dependency is down (P5). ``NextStep`` is the suite contract's
``{tool, args, why}`` (``rules/next_step.py`` ``as_next_step``).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel

from .answers_code_sets import code_set
from .contract_tools import EXTERNAL, MAY_BE_ABSENT


def may_be_absent(**kwargs: Any) -> Any:
    """A field some answers leave out: default ``None``, and never ``required`` in the contract."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[MAY_BE_ABSENT] = True
    kwargs.setdefault("default", None)
    return Field(json_schema_extra=extra, **kwargs)


def closed_enum(values: Iterable[str], **kwargs: Any) -> Any:
    """A ``str`` field whose closed value set is published as ``enum`` without being enforced."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra["enum"] = list(values)
    return Field(json_schema_extra=extra, **kwargs)


def literal_of(values: Iterable[str]) -> Any:
    """``Literal[v1, v2, ...]`` built from one constant (a documented-only model's enum)."""
    options = tuple(values)
    if not options:
        raise ValueError("literal_of needs at least one value")
    return Literal.__getitem__(options)


def external_ref(schema_id: str, **kwargs: Any) -> Any:
    """A field whose value is the published document ``schema_id`` names (a ``docs/schemas`` file's
    ``$id``); the contract replaces the field's schema with a ``$ref`` to that ``$id``."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[EXTERNAL] = schema_id
    return Field(json_schema_extra=extra, **kwargs)


class ErrorBody(BaseModel):
    """``error`` in every refusal (``core/errors.py`` ``envelope``)."""

    model_config = ConfigDict(title="ErrorBody")

    code: str = Field(description="The refusal's code, upper case (for example NOT_FOUND).")
    message: str = Field(description="One line for the person reading it.")
    details: dict[str, Any] = Field(
        description="A free-form map; a legacy `next` here carries `next_steps` beside it (022)."
    )


class ErrorEnvelope(BaseModel):
    """The one error shape: ``{"error": {"code", "message", "details"}}`` (ADR-013)."""

    model_config = ConfigDict(title="ErrorEnvelope")

    error: ErrorBody


class NextStep(BaseModel):
    """One ``{tool, args, why}`` step of the suite's result language (``rules/next_step.py``
    ``as_next_step``)."""

    model_config = ConfigDict(title="NextStep")

    tool: str
    #: The tool's arguments: a map keyed by the named tool's parameters.
    args: dict[str, Any]
    why: str


def _approval_statuses() -> Any:
    from ..models.approval import APPROVAL_STATUSES

    return literal_of(APPROVAL_STATUSES)


def _approval_actions() -> Any:
    from ..core.agent_origin import AGENT_GATED_ACTIONS

    # The pending answer of a gated route: a server-filed action (ENH-015) never appears there.
    return literal_of(AGENT_GATED_ACTIONS)


class ApprovalObject(BaseModel):
    """The suite's shared ``approval`` object (``services/result_language.py`` ``approval_view``)."""

    model_config = ConfigDict(title="ApprovalObject")

    id: str = code_set("src.services.approval_service.APPROVAL_ID_PATTERN")
    status: _approval_statuses()  # type: ignore[valid-type]
    decide_in: Literal["midataworks"]
    then: Literal["server_runs"]
    summary: str


class ApprovalPending(BaseModel):
    """An agent's gated call, waiting for the operator (``core/agent_origin.py`` ``wrapper``)."""

    model_config = ConfigDict(title="ApprovalPending")

    approval_id: str = code_set("src.services.approval_service.APPROVAL_ID_PATTERN")
    status: Literal["pending"]
    action: _approval_actions()  # type: ignore[valid-type]
    request_digest: str
    expires_at: str
    hint: str
    approval: ApprovalObject
    #: The legacy hint, when the route names one (``pending_next``); never constrained (022 A30).
    next: Any = may_be_absent()
    next_steps: list[NextStep] = may_be_absent()


class Unavailable(BaseModel):
    """The MCP server's answer when the backend or a dependency is down (``mcp_server``)."""

    model_config = ConfigDict(title="Unavailable")

    unavailable: str
    reason: str | None = may_be_absent()


def _one_of(schema: dict[str, Any]) -> None:
    """The two branches are told apart by ``approval_id`` (required in one, absent in the other),
    so exactly one matches: publish them as ``oneOf``."""
    if "anyOf" in schema:
        schema["oneOf"] = schema.pop("anyOf")


@cache
def pending_or(own: type[BaseModel]) -> type[RootModel[Any]]:
    """The ``202`` of a route whose own success is a ``202`` and which the gate can also answer
    pending: ``oneOf`` [ApprovalPending, own] (FTID §3.6)."""
    name = f"PendingOr{own.__name__}"
    model = RootModel[ApprovalPending | own]  # type: ignore[valid-type]
    return type(
        name,
        (model,),
        {
            "model_config": ConfigDict(title=name, json_schema_extra=_one_of),
            "__module__": __name__,
            "__doc__": f"An agent's call waits for the operator, or the route's own {own.__name__}.",
            "__pending_or__": True,
        },
    )


# -- declarations for routes that serve a document or a file (FTASKS 5.6, 5.7; DT4) ---------------


def document_answer(schema_id: str, description: str) -> dict[str, Any]:
    """A ``responses`` entry whose JSON body IS the published document ``schema_id`` (DW7)."""
    return {
        "description": description,
        "content": {"application/json": {"schema": {"$ref": schema_id}}},
    }


def attachment_answer(what: str) -> dict[str, Any]:
    """A ``responses`` entry for stored JSON bytes served as a file: published in ``excluded`` with
    the reason ``attachment: <what>`` (FTDD §5, the named exception to "never JSON")."""
    reason = "attachment: " + what
    return {"description": reason, "content": {"application/json": {"x-reason": reason}}}


def file_answer(
    *media_types: str, reason: str = "file download", by_extension: bool = False
) -> dict[str, Any]:
    """A ``responses`` entry for a route that streams or sends a file (``excluded``). With
    ``by_extension`` the served type is the file's own (Starlette guesses it from the name), and
    ``excluded`` says so (``x-media-by-extension``)."""
    content: dict[str, Any] = {media: {"x-reason": reason} for media in media_types}
    if by_extension:
        for value in content.values():
            value["x-media-by-extension"] = True
    return {"description": reason, "content": content}
