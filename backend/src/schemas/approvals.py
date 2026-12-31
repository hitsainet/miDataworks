"""Approval request and response models. ``secret_payload`` is never part of any of them."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ..models.approval import APPROVAL_STATUSES
from .answers_code_sets import code_set
from .answers_common import closed_enum
from .archive import ArchiveFields

#: An approve-batch item's status: the request's, or ``unknown`` when it vanished meanwhile
#: (``services/approval_service.py`` ``approve_batch``).
BATCH_ITEM_STATUSES: tuple[str, ...] = (*APPROVAL_STATUSES, "unknown")


class ApprovalOut(ArchiveFields):
    model_config = ConfigDict(from_attributes=True)

    id: str = code_set("src.services.approval_service.APPROVAL_ID_PATTERN")
    action: str
    target: str
    summary: str
    payload: dict[str, Any]
    request_digest: str
    requested_by: str
    status: str = closed_enum(APPROVAL_STATUSES)
    expires_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    reason: str | None
    result_kind: str | None
    result_id: str | None
    error: dict[str, Any] | None
    created_at: datetime
    #: ENH-006 D79: set when the operator approved this request in one decision with others.
    batch_id: str | None = None
    #: ENH-006 D79: a Settings change (a request whose route is behind the Settings PIN), so it
    #: may be approved with the other waiting settings changes in one decision.
    settings_change: bool = False
    #: ENH-015 FR-7: a client-connection request (``mcp_client_connect``) in the suite contract's
    #: ``ClientConnectionApproval`` shape (its status reads ``approved``, ``denied`` or ``expired``);
    #: null for every other action. Never a token, code, PKCE challenge or the client's state.
    client_connection: dict[str, Any] | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def approval(self) -> dict[str, Any]:
        """022 FR-022.4: the suite's shared approval object (mistudio.result-language/v1),
        computed from this row; nothing is stored."""
        from ..core.clock import utc_now
        from ..services.result_language import approval_view

        return approval_view(self, utc_now())


class ApprovalList(BaseModel):
    approvals: list[ApprovalOut]
    #: 017 FR-017.53: set when the caller asked for a page.
    total: int | None = None
    page: int | None = None
    limit: int | None = None


class RejectRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=1000)


class ApprovalActionsOut(BaseModel):
    actions: dict[str, str]


#: What one batch approves (ENH-006 D79 settings changes, D81 code rules); never mixed.
BatchKind = Literal["settings", "code_rules"]


class ApproveBatchRequest(BaseModel):
    """ENH-006 D79/D81: the waiting requests of ONE kind the operator approves in one decision."""

    approval_ids: list[str] = Field(..., min_length=1, max_length=500)
    kind: BatchKind = "settings"


class ApproveBatchItem(BaseModel):
    approval_id: str = code_set("src.services.approval_service.APPROVAL_ID_PATTERN")
    #: The request's status after this decision: ``executed``, ``failed``, or the status that
    #: refused it when another decision got there first.
    status: str = closed_enum(BATCH_ITEM_STATUSES)
    result_kind: str | None = None
    result_id: str | None = None
    error: dict[str, Any] | None = None


class ApproveBatchOut(BaseModel):
    batch_id: str
    kind: BatchKind
    results: list[ApproveBatchItem]
