"""What every tool module is handed besides the client (010 FTID section 3.4).

``SECRET_PARAMS`` names, per tool, the arguments that carry a credential. The audit wrapper
replaces them with ``"<redacted>"`` BEFORE it digests the arguments, so a log line never carries a
value from which the secret could be recovered (FR-010.5, FR-010.42). Only ``settings`` tools take
a secret; ``tests/unit/mcp/test_secret_params.py`` fails if any credential-like parameter is
missing from this map or if a listed tool lives outside that category.

``GATED_TOOLS`` names the tools whose REST route waits for the operator when an agent calls it,
and the approval action. It is a statement for descriptions and the generated contract, never a
control: the gate lives in REST (C6). ``tests/unit/test_mcp_parity.py`` checks every entry against
the ``x-approval-action`` marker the live OpenAPI document carries for the route the tool calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import Field

from .config import MCPSettings
from .health_gate import HealthGate

#: Dependency sets a tool declares (FR-010.13). Every route reads PostgreSQL; a route that starts
#: a job also needs Redis; a route that reads or writes Parquet needs the data volume.
READ = ("backend", "postgres")
JOB = ("backend", "postgres", "redis")
FILES = ("backend", "postgres", "data_volume")
JOB_FILES = ("backend", "postgres", "redis", "data_volume")


@dataclass(frozen=True)
class ToolContext:
    settings: MCPSettings
    gate: HealthGate


SECRET_PARAMS: dict[str, frozenset[str]] = {}
"""Tools that take a secret argument. Empty since ENH-014 D1b (2026-11-30): no tool takes a token
or an API key. ``server.redact`` still redacts :data:`ALWAYS_REDACTED` names on every tool, so a
token sent to a tool that refuses it never reaches the audit digest in the clear."""

#: Argument names redacted on every tool's audit line, declared or not (ENH-014 D1b).
ALWAYS_REDACTED: frozenset[str] = frozenset({"access_token", "token", "api_key", "hf_token"})

#: Tools outside `settings` that may take a secret, with the reason. None since ENH-014 D1b.
SECRET_PARAMS_OUTSIDE_SETTINGS: dict[str, str] = {}

#: tool name -> approval action (010 FTID section 3.8 "The 15 gated tools", as far as served).
GATED_TOOLS: dict[str, str] = {
    # MCP gap G-a (2026-11-25): an agent proposes a keyless role change; the operator decides it
    "dataworks_propose_endpoint_role": "config_write",
    "dataworks_set_environment": "config_write",
    "dataworks_reset_environment": "config_write",
    "dataworks_delete_version": "version_delete",
    "dataworks_build_version": "agent_label_rows",
    "dataworks_start_label_run": "agent_label_rows",
    # 017 FR-017.40, FR-017.41: a run on a paid classifier waits whatever its size (start: the
    # route's second action), and so does a resume of one.
    "dataworks_resume_label_run": "paid_classifier_run",
    "dataworks_annotate_source": "source_annotate",
    "dataworks_publish_version": "hub_push",
    "dataworks_push_card": "hub_push",
    "dataworks_set_calibration_target": "gate_target_write",
    "dataworks_create_reproduction_link": "gate_target_write",
    "dataworks_send_detector_set": "hub_push",
    # 017 TD-017.29: several sets, one approval
    "dataworks_send_detector_sets": "hub_push",
    # 018 FR-018.28: an agent's save of a hash the operator has not approved
    "dataworks_save_code_rule": "code_rule_save",
    # ENH-006 G30 (P-09 as amended 2026-11-07): an agent asks; the operator decides each change
    "dataworks_request_warning_level": "warning_level_write",
    "dataworks_request_warning_level_clear": "warning_level_write",
    "dataworks_request_global_warning_level": "warning_level_write",
    # TD-027-1 (operator decision 2026-12-18): an agent asks; the operator decides each alias
    "dataworks_request_model_family_alias": "family_alias_write",
    "dataworks_request_model_family_alias_clear": "family_alias_write",
    # ENH-011 DW-2 (Q2b): an agent asks for a one-run override; only the operator decides it
    "dataworks_request_endpoint_override": "external_endpoint_override",
}

# --- argument shapes, validated by the MCP SDK BEFORE the gate or any request -----------------

#: An identifier that goes into a URL path: no slash, no "..", so an argument cannot re-route a
#: request to another endpoint.
ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
#: 015: the suite behaviour slug; equal to ``src.schemas.behaviour.BEHAVIOUR_KEY_PATTERN`` (pinned by
#: ``tests/unit/test_behaviour_key.py``; the MCP server does not import backend modules).
BEHAVIOUR_KEY_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$"
#: 017 FR-017.9: an optional behaviour key on a save or start tool.
BehaviourKeyArg = Annotated[
    str | None,
    Field(
        description="The behaviour this object is for: a key (slug) shared with miWorkbench's "
        "behaviour catalogue. Recorded as a plain string; never part of a content hash.",
        pattern=BEHAVIOUR_KEY_PATTERN,
    ),
]
#: A Hugging Face model or repository ID, which carries one slash (``owner/name``).
REPO_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$"
#: A model ID as 008's model-terms routes take it (an HF ID, or a bare local name).
MODEL_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}(/[A-Za-z0-9][A-Za-z0-9_.-]{0,95})?$"

#: Page and page size as the backend's list routes take them (1-based; at most 200 per page).
Page = Annotated[int, Field(ge=1, le=1_000_000, description="Page number, from 1.")]
Limit = Annotated[int, Field(ge=1, le=200, description="Items per page, at most 200.")]
#: 017 FR-017.59: changes a clone makes to the copied document, applied in order.
Substitutions = Annotated[
    list[dict[str, Any]] | None,
    Field(
        description="[{pointer: an RFC 6901 JSON Pointer into the copied body, value: its new "
        "value}], applied in order; read the result with dataworks_get_clone_difference.",
        max_length=200,
    ),
]
#: 017 FR-017.53: every list over objects that carry a behaviour key takes this filter.
BehaviourFilter = Annotated[
    str | None,
    Field(
        description="Only this behaviour's objects (a behaviour key).",
        pattern=BEHAVIOUR_KEY_PATTERN,
    ),
]
#: ENH-019 addition (2026-12-29): every combined list of linear and non-linear probes takes this
#: filter. The backend applies it and refuses a value it does not know, listing the accepted ones.
ArchitectureFilter = Annotated[
    str | None,
    Field(
        description="Probe head type: all (the default when omitted), linear, nonlinear (any known "
        "type but linear), unknown (the sibling did not say), or one type such as mlp or "
        "barrier_mlp. An unknown value is refused, listing the accepted ones.",
        max_length=48,
    ),
]
#: Archive (2026-10-20): archived items are left out of lists unless asked for.
IncludeArchived = Annotated[
    bool, Field(description="Also list archived items; they are left out by default.")
]
ArchiveReason = Annotated[
    str | None, Field(description="Why, kept in the archive trail.", max_length=500)
]


def archive_body(reason: str | None) -> dict[str, str]:
    """The archive/unarchive body: a reason only when one was given."""
    return {"reason": reason} if reason else {}
