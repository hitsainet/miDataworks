"""The operator's one-run override of the marked-data refusal (ENH-011 DW-2, Q2b)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: The entry points a refusal names (``services/endpoint_data_guard.ENTRIES``; a unit test pins
#: the two equal).
OverrideEntry = Literal[
    "label_run",
    "label_sample",
    "keep_share",
    "generation_run",
    "profile",
    "diversity",
    "build_step",
    "operator_preview",
    "generation_preview",
]
#: The roles a refusal names: the four endpoint roles, and miServer's probe and feature reads.
OverrideRole = Literal["classifier", "judge", "generation", "embeddings", "probe", "features"]
_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"


class EndpointOverrideRequest(BaseModel):
    """Exactly what the refusal's ``details.next.args`` say, plus the reason. The server works
    out the host, the markings and the request digest itself; nothing here is taken on trust
    except which run is named."""

    model_config = ConfigDict(extra="forbid")

    entry: OverrideEntry
    role: OverrideRole
    version_ids: list[str] = Field(default_factory=list, max_length=64)
    source_ids: list[str] = Field(default_factory=list, max_length=64)
    #: A build's recipe-level declarations, ``[["visibility_floor", "private_only"], ...]``.
    declared: list[tuple[str, str]] = Field(default_factory=list, max_length=4)
    #: The run's request, as the refusal stated it (no row text).
    request: dict[str, Any]
    reason: str = Field(
        min_length=1,
        max_length=2000,
        description="Why this one run may send marked rows to an external endpoint; recorded on "
        "the override and the run.",
    )

    @field_validator("version_ids", "source_ids")
    @classmethod
    def _ids(cls, value: list[str]) -> list[str]:
        import re

        for item in value:
            if not re.fullmatch(_ID, item):
                raise ValueError(f"{item!r} is not an id")
        return value

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give the reason this run may send marked rows")
        return value.strip()


class EndpointOverrideOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: Literal["granted", "used"]
    entry: str
    role: str
    host: str
    base_url: str
    locality_basis: str
    version_ids: list[str]
    source_ids: list[str]
    markings: list[dict[str, Any]]
    request: dict[str, Any]
    request_digest: str
    reason: str
    requested_by: str
    approved_by: str
    approval_id: str | None
    used_ref: str | None
    used_at: datetime | None
    created_at: datetime
