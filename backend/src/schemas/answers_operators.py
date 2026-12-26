"""Answer models of the operator routes (feature 023 P3, ``api/v1/endpoints/operators.py``).

Documented only (DW3): each route declares its model in ``responses`` with ``response_model=None``,
so nothing here changes what a route serves. Every field is always sent unless it is marked
``may_be_absent()`` (DW4). An operator's ``params``, its parameter JSON Schema, a step's computed
values and an operator's own report are maps or documents keyed by data (``dict[str, X]``); every
fixed-key object is a model. A manifest is the exact dump of ``operators.manifest.OperatorManifest``
(``endpoints/operators.py:78``), so that model is reused rather than copied.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from ..models.operator_allowlist import ALLOWLIST_ACTIONS
from ..operators.manifest import EndpointRole, Kind, OperatorManifest, Queue, Scope
from ..operators.registry import STATES
from .answers_common import literal_of, may_be_absent
from .answers_rules import RuleSetDifferenceItem, RulesNextStep

#: The two answers an entry point's allowlist state takes (``endpoints/operators.py:132,174``).
ALLOWLIST_STATES = ("allowed", "not_allowed")


# --- registry entries ---------------------------------------------------------------------------


class OperatorConformant(BaseModel):
    """``conformance`` of a conformant operator: ``rules/conformance.py:101``."""

    conformant: Literal[True]
    scope: str


class OperatorNotConformant(BaseModel):
    """``conformance`` of an operator not held to the contract: ``rules/conformance.py:103``."""

    conformant: Literal[False]
    reason: str


class OperatorEntryAnswer(BaseModel):
    """One registry entry: ``endpoints/operators.py:51`` ``entry_out`` (``full=False``)."""

    name: str
    version: str
    ref: str
    state: literal_of(STATES)  # type: ignore[valid-type]
    origin: str
    provider: str
    error: str | None
    manifest_hash: str | None
    #: The allowlist triple ``[distribution, distribution_version, entry_point]``.
    entry_point: list[str] | None
    conformance: OperatorConformant | OperatorNotConformant | None
    kind: Kind | None
    description: str | None
    provider_version: str | None
    scope: Scope | None
    has_thresholds: bool
    check: bool
    queue: Queue = may_be_absent(description="Absent when the entry has no usable manifest.")
    endpoint_role: EndpointRole | None = may_be_absent(
        description="Absent when the entry has no usable manifest."
    )


class OperatorDetailAnswer(OperatorEntryAnswer):
    """``GET /operators/{name}/{version}``: ``entry_out(..., full=True)``."""

    manifest: OperatorManifest = may_be_absent(
        description="The manifest's JSON dump; absent when the entry has no usable manifest."
    )


class OperatorStateCounts(BaseModel):
    """``summary``: one count per state of ``operators/registry.py:44`` ``STATES``
    (``OperatorRegistry.summary``, ``:301``)."""

    allowed: int
    not_allowed: int
    invalid_manifest: int
    failed_to_load: int
    duplicate: int


class OperatorListAnswer(BaseModel):
    """``GET /operators``: ``endpoints/operators.py:86``."""

    items: list[OperatorEntryAnswer]
    total: int
    page: int
    limit: int
    summary: OperatorStateCounts


class OperatorVersionsAnswer(BaseModel):
    """``GET /operators/{name}``: ``endpoints/operators.py:272``."""

    name: str
    current_version: str | None
    versions: list[OperatorEntryAnswer]
    total: int = may_be_absent(description="Sent when the request asks for a page.")
    page: int = may_be_absent(description="Sent when the request asks for a page.")
    limit: int = may_be_absent(description="Sent when the request asks for a page.")


# --- the parameter-schema subset ----------------------------------------------------------------


class OperatorSchemaSubsetByType(BaseModel):
    """``by_type``: ``operators/schema_subset.py:34`` ``BY_TYPE``, one list per property type."""

    array: list[str]
    boolean: list[str]
    integer: list[str]
    number: list[str]
    string: list[str]


class OperatorSchemaSubsetAnswer(BaseModel):
    """``GET /operators/schema-subset``: ``operators/schema_subset.py:77`` ``SUBSET``."""

    draft: str
    top_level: list[str]
    property_types: list[str]
    common: list[str]
    by_type: OperatorSchemaSubsetByType
    items: list[str]
    extensions: list[str]
    widgets: list[str]
    refused: list[str]


# --- the allowlist ------------------------------------------------------------------------------


class OperatorAllowlistChange(BaseModel):
    """One allowlist history row: ``endpoints/operators.py:135-140``."""

    action: literal_of(ALLOWLIST_ACTIONS)  # type: ignore[valid-type]
    reason: str
    changed_by: str
    created_at: str


class OperatorAllowlistItem(BaseModel):
    """One installed entry point: ``endpoints/operators.py:127-144``."""

    distribution: str
    distribution_version: str
    entry_point: str
    value: str
    state: literal_of(ALLOWLIST_STATES)  # type: ignore[valid-type]
    operators: list[str]
    history: list[OperatorAllowlistChange]


class OperatorAllowlistAnswer(BaseModel):
    """``GET /operators/allowlist``: ``endpoints/operators.py:116``."""

    items: list[OperatorAllowlistItem]


class OperatorAllowlistWriteAnswer(BaseModel):
    """``POST /operators/allowlist`` and ``/revoke`` 201: ``endpoints/operators.py:151``."""

    distribution: str
    distribution_version: str
    entry_point: str
    action: literal_of(ALLOWLIST_ACTIONS)  # type: ignore[valid-type]
    state: literal_of(ALLOWLIST_STATES)  # type: ignore[valid-type]
    changed_by: str
    operators: list[str]


# --- the upgrade plan ---------------------------------------------------------------------------


class OperatorParamError(BaseModel):
    """One parameter error: ``operators/schema_subset.py:178``, ``registry.py:390`` and
    ``endpoints/operators.py:229,231``."""

    pointer: str
    message: str
    code: str = may_be_absent(description="Sent when a pinned rule set could not be resolved.")


class OperatorRuleSetPin(BaseModel):
    """A rule-set pin: ``services/rules/rule_set_service.py:1063-1065``."""

    name: str
    version: int
    sha256: str


class OperatorRuleSetMove(BaseModel):
    """A pinning step's planned move: ``rule_set_service.py:1028`` ``planned_moves``."""

    from_: OperatorRuleSetPin = Field(alias="from")
    to: OperatorRuleSetPin | None
    archived: bool
    difference: list[RuleSetDifferenceItem]


class OperatorUpgradeStep(BaseModel):
    """One step of the plan: ``endpoints/operators.py:234-251``."""

    index: int
    operator: str
    from_: str = Field(alias="from")
    to: str | None
    changes: bool
    params_valid: bool
    errors: list[OperatorParamError]
    conformance_note: str | None
    rule_set: OperatorRuleSetMove = may_be_absent(
        description="Sent for a step that pins a rule set (feature 016, FR-016.23)."
    )


class OperatorUpgradePlanAnswer(BaseModel):
    """``POST /operators/upgrade-plan``: ``endpoints/operators.py:204``."""

    steps: list[OperatorUpgradeStep]


# --- validate -----------------------------------------------------------------------------------


class OperatorTemplateLimits(BaseModel):
    """The Data Designer template limits: ``operators/data_designer/runner.py:527-531``."""

    max_nodes: int
    max_depth: int
    filters: list[str]


class OperatorValidateAnswer(BaseModel):
    """``POST /operators/{name}/{version}/validate``: ``endpoints/operators.py:305``."""

    valid: Literal[True]
    template_rules: str = may_be_absent(description="Sent for a Data Designer operator.")
    #: Keyed by template field name: the columns each template references.
    references: dict[str, list[str]] = may_be_absent(
        description="Sent for a Data Designer operator."
    )
    limits: OperatorTemplateLimits | None = may_be_absent(
        description="Sent for a Data Designer operator."
    )


# --- previews -----------------------------------------------------------------------------------


class OperatorPreviewRunning(BaseModel):
    """A preview still running: ``endpoints/operators.py:514`` (202) and
    ``operators/preview.py:82``."""

    preview_id: str
    status: Literal["running"]


class OperatorPreviewCounts(BaseModel):
    """``counts``: ``operators/preview.py:322-329`` and ``_zero`` (``:343``)."""

    in_: int = Field(alias="in")
    kept: int
    changed: int
    dropped: int
    added: int
    split_assigned: int


class OperatorKeptExample(BaseModel):
    """A kept example: ``operators/preview.py:404-412``."""

    row_key: str
    occurrence: int
    excerpt: str
    #: Keyed by computed column; Any: a column's values are whatever the step writes.
    values: dict[str, Any]


class _OperatorEventExample(BaseModel):
    """The event fields every changed, dropped and added example carries (``preview.py:381``)."""

    row_key: str
    occurrence: int
    reason_code: str
    reason: str
    statistic_name: str | None
    statistic_value: float | None
    statistic_text: str | None
    #: JSON text ``{"value", "comparator"}`` (``operators/protocol.py:66``).
    threshold: str | None


class OperatorChangedExample(_OperatorEventExample):
    """A changed example: ``operators/preview.py:395-400``."""

    before: str
    after: str
    #: Keyed by computed column; Any: a column's values are whatever the step writes.
    values: dict[str, Any]


class OperatorDroppedExample(_OperatorEventExample):
    """A dropped example: ``operators/preview.py:391-394``."""

    excerpt: str
    kept_instead: str | None


class OperatorAddedExample(_OperatorEventExample):
    """An added example: ``operators/preview.py:401-405``."""

    excerpt: str
    #: Keyed by computed column; Any: a column's values are whatever the step writes.
    values: dict[str, Any]
    parent_keys: list[str]


class OperatorPreviewExamples(BaseModel):
    """``examples``: ``operators/preview.py:416-421``."""

    kept: list[OperatorKeptExample]
    changed: list[OperatorChangedExample]
    dropped: list[OperatorDroppedExample]
    added: list[OperatorAddedExample]


class OperatorRelayRecord(BaseModel):
    """One relay record of a Data Designer preview: ``data_designer/relay.py:321-333``."""

    row_key: str | None
    status: int
    model: str | None
    revision: str | None
    steering_header: str | None
    seed_header: str | None
    latency_ms: float
    attempts: int
    waited_s: float
    reason: str | None


class OperatorPreviewResult(BaseModel):
    """A preview's ``result``: ``operators/preview.py:271`` ``run_preview`` (and ``finish``,
    ``run_datajuicer``, ``run_designer``, ``run_request``)."""

    operator: str
    manifest_hash: str | None
    sample_size: int
    sample_requested: int
    seed: int
    empty: bool
    counts: OperatorPreviewCounts
    message: str = may_be_absent(description="Sent when the sample is empty.")
    examples: OperatorPreviewExamples = may_be_absent(
        description="Absent when the sample is empty."
    )
    drops_total: int = may_be_absent(description="Absent when the sample is empty.")
    computed_columns: list[str] = may_be_absent(description="Absent when the sample is empty.")
    note: str = may_be_absent(description="Sent for a dataset-scope operator.")
    next: RulesNextStep = may_be_absent(description="Sent for a check operator.")
    next_steps: list[RulesNextStep] = may_be_absent(description="Sent for a check operator.")
    #: Any: the operator's own report (feature 004); its fields are each report operator's own.
    report: dict[str, Any] = may_be_absent(description="Sent for a report or balancer.")
    relay_records: list[OperatorRelayRecord] = may_be_absent(
        description="Sent for a Data Designer operator."
    )
    input_note: str = may_be_absent(description="Sent for a preview of a source.")


class OperatorThresholdValue(BaseModel):
    """One row's statistic: ``operators/preview.py:470-476``."""

    row_key: str
    occurrence: int
    value: float | None
    excerpt: str


class OperatorThresholdSeries(BaseModel):
    """One threshold's statistic over the sample: ``operators/preview.py:460-478``."""

    param: str
    pair_param: str | None
    statistic: str
    unit: str
    drop_when: Literal["below", "above"]
    #: Any: the parameter's current value, typed by the operator's own parameter schema.
    current: Any
    constant: bool
    values: list[OperatorThresholdValue]


class OperatorStatisticsResult(BaseModel):
    """A statistics run's ``result``: ``operators/preview.py:427`` ``run_statistics`` (and
    ``run_datajuicer``)."""

    operator: str
    manifest_hash: str | None
    sample_size: int
    sample_requested: int
    seed: int
    empty: bool
    thresholds: list[OperatorThresholdSeries]
    input_note: str = may_be_absent(description="Sent for a statistics run over a source.")


class OperatorPreviewDone(BaseModel):
    """A finished preview: ``operators/preview.py:634``."""

    status: Literal["done"]
    preview_id: str
    result: OperatorPreviewResult


class OperatorStatisticsDone(BaseModel):
    """A finished statistics run: ``operators/preview.py:634``."""

    status: Literal["done"]
    preview_id: str
    result: OperatorStatisticsResult


class OperatorPreviewError(BaseModel):
    """A failed preview's ``error``: ``operators/preview.py:129,636-646``."""

    code: str
    message: str
    #: The refusal's free-form details.
    details: dict[str, Any] = may_be_absent(description="Absent when the worker raised unnamed.")


class OperatorPreviewFailed(BaseModel):
    """A stored failed preview: ``operators/preview.py:128-136,636-646``."""

    status: Literal["failed"]
    preview_id: str
    error: OperatorPreviewError


#: ``GET /operators/previews/{preview_id}``: whatever ``preview.fetch`` holds
#: (``endpoints/operators.py:257``; ``operators/preview.py:72``).
OperatorStoredPreview = Annotated[
    OperatorPreviewRunning | OperatorPreviewDone | OperatorStatisticsDone | OperatorPreviewFailed,
    Field(description="A preview's stored answer: running, done or failed."),
]
