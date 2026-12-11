"""Recipe request and response models (FR-002.10–002.18; FTDD 002 section 5.3).

``RecipeBody`` and ``RecipeStep`` forbid unknown fields: a field Pydantic silently dropped would be
missing from the hash while present in the file, so the hash would not describe the recipe.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from .behaviour import BehaviourKey
from .jlens import JlensDeclaration

RECIPE_FORMAT = "dw.recipe/v1"
RECIPE_FILE_FORMAT = "dw.recipe-file/v1"
#: Recipe import files are capped at 1 MB (FTASKS 4.5, 18.8).
RECIPE_FILE_MAX_BYTES = 1_000_000
#: A recipe holds at most this many steps; chain recipes (version -> version) for more. Stated
#: in every validation answer (e2e run G4: the cap was learned only from a refused save).
MAX_STEPS = 64


class RecipeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]{0,63}$")
    version: str = Field(min_length=1, max_length=64)
    #: Validated by feature 003 against the operator's schema; never executed (FTDD 5.8).
    params: dict[str, Any] = Field(default_factory=dict)


class RecipeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["dw.recipe/v1"]
    steps: list[RecipeStep] = Field(min_length=1, max_length=MAX_STEPS)
    #: 017 FR-017.48 (TD-017.31): a declared visibility floor. Omitted from the body (and so from
    #: the recipe hash) when absent: every recipe saved before 017 keeps its hash.
    visibility_floor: Literal["private_only"] | None = None
    #: 021 FR-021.17: the declared sensitivity of the data the recipe builds. Omitted when absent,
    #: so every recipe saved before 021 keeps its hash. ``not_sensitive`` LOWERS only with the
    #: operator's approval when an agent builds (P42, ``sensitivity_declare``).
    sensitivity: Literal["sensitive", "not_sensitive"] | None = None
    #: 026 FR-026.9 (FTDD §4.4): the J-Lens declaration, the kind of set this recipe builds.
    #: Omitted when absent, so every recipe saved before 026 keeps its hash.
    jlens: JlensDeclaration | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_floor(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            for key in RECIPE_LEVEL_KEYS:
                if data.get(key) is None:
                    data.pop(key, None)
        return data


#: Recipe-level declarations (not steps): every field of the body but ``format`` and ``steps``,
#: omitted from a body when absent (021 FTID I9). Derived from the model, never a hand-kept list
#: (train D4, 2026-11-29): a declaration added to ``RecipeBody`` is carried by a guided-draft save
#: (``draft_service``), named in ``dropped_declarations`` and omitted when absent without another edit.
RECIPE_LEVEL_KEYS: tuple[str, ...] = tuple(
    k for k in RecipeBody.model_fields if k not in ("format", "steps")
)


class StepError(BaseModel):
    code: str
    message: str
    #: The rule that failed, when one is named (Data Designer's ``too_deep``, ``max_steps`` ...).
    rule: str | None = None


class StepValidation(BaseModel):
    index: int
    operator: str | None = None
    version: str | None = None
    errors: list[StepError]
    #: Findings that do not make the recipe invalid: the build MAY be refused for them (MCP gap
    #: G-c: generated rows that may be assigned to a ``wsp_heldout`` split, P43). Each names the
    #: code the build would be refused with.
    warnings: list[StepError] = Field(default_factory=list)


class ValidationOut(BaseModel):
    valid: bool
    #: Problems with the body as a whole (format, shape), before any step is examined.
    body_errors: list[StepError] = Field(default_factory=list)
    steps: list[StepValidation] = Field(default_factory=list)
    #: The limits a recipe is checked against, stated up front: ``max_steps`` always; Data
    #: Designer's ``max_depth``, ``max_nodes`` and ``filters`` once a designer step was checked.
    limits: dict[str, Any] = Field(default_factory=lambda: {"max_steps": MAX_STEPS})
    #: Whether column references were checked: against the real input columns (``inputs``),
    #: the columns given (``given``), or not at all (``none``).
    columns_checked: str = "none"
    #: MCP gap G-c (2026-11-25): whether finalize's ``wsp_heldout_contains_generated`` (P43) was
    #: checked ahead of the build, for a recipe with a ``wsp_heldout`` mark: from its steps alone
    #: (``steps``: the validate route; the inputs' rows are not known) or from its steps and its
    #: inputs' rows (``steps_and_inputs``: a build plan). ``none``: no step marks ``wsp_heldout``.
    wsp_heldout_checked: Literal["none", "steps", "steps_and_inputs"] = "none"


class ValidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The body to check, or ``recipe_revision_id`` to check a saved revision by reference.
    body: dict[str, Any] | None = None
    recipe_revision_id: str | None = None
    #: The input columns the recipe will run on: every step's column references and every Data
    #: Designer template are then checked against what that step will really see.
    columns: list[str] | None = Field(default=None, max_length=5000)


class RecipeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    #: The body inline (steps may be ``{include: <revision id>, from?, to?}`` blocks), or
    #: ``recipe_revision_id`` to start from a saved revision's body by reference.
    body: dict[str, Any] | None = None
    recipe_revision_id: str | None = None
    step_labels: list[str] = Field(default_factory=list, max_length=64)
    #: 017 FR-017.9: on the named recipe (head row), never the body: the hash is unchanged.
    behaviour_key: BehaviourKey | None = None


class RevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: dict[str, Any] | None = None
    recipe_revision_id: str | None = None
    step_labels: list[str] = Field(default_factory=list, max_length=64)


class RecipeSaved(BaseModel):
    """A save's short answer (``?view=summary``): no body echoed back (e2e run G6)."""

    recipe_id: str
    name: str
    revision_id: str
    revision_number: int
    recipe_hash: str
    step_count: int
    operators: dict[str, int]
    body_bytes: int
    note: str
    #: 021 FR-021.30: recipe-level declarations the previous head had and this body does not (a
    #: note, never a refusal: the editor used to drop them silently).
    dropped_declarations: list[str] = Field(default_factory=list)
    #: MCP gap W3-c (2026-11-26): on a save or clone answer, each step parameter naming a run or
    #: source that is not there, or a run that has not completed ({step, param, kind, id, code,
    #: message}): a note, never a refusal (a draft may wait on a run), and ``dataworks_plan_build``
    #: and the build refuse them. Empty on every other read.
    reference_warnings: list[dict[str, Any]] = Field(default_factory=list)


class Substitution(BaseModel):
    """One change a clone makes to the copied document (017 FR-017.59): an RFC 6901 JSON
    Pointer to an existing member and its new value."""

    model_config = ConfigDict(extra="forbid")

    pointer: str = Field(max_length=500, pattern=r"^(/.*)?$")
    value: Any


class CloneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    revision_id: str | None = None
    #: The clone keeps the source's description unless the request names one (``null`` clears it).
    description: str | None = Field(default=None, max_length=2000)
    #: 017 FR-017.9: the clone keeps the source's key unless the request names one (``null``
    #: clears it).
    behaviour_key: BehaviourKey | None = None
    #: 017 FR-017.59: JSON Pointer substitutions into the copied body, applied in order.
    substitutions: list[Substitution] = Field(default_factory=list, max_length=200)


class RevisionOut(BaseModel):
    id: str
    recipe_id: str
    revision_number: int
    recipe_hash: str
    body: dict[str, Any]
    step_labels: list[str]
    cloned_from_revision_id: str | None
    imported: bool
    created_by: str
    created_by_origin: str
    created_at: datetime
    versions_built: int = 0
    #: 021 FR-021.30: see ``RecipeSaved.dropped_declarations``. Read against the revision before
    #: this one on every read, not only on the revise answer (train D4).
    dropped_declarations: list[str] = Field(default_factory=list)
    #: W3-c: see ``RecipeSaved.reference_warnings``.
    reference_warnings: list[dict[str, Any]] = Field(default_factory=list)
    #: Train D4 (2026-11-29; ENH-011 DW-1 3.1), on a guided draft's save answer (``POST
    #: /recipe-drafts/{id}/save``): the recipe-level declarations (``visibility_floor``,
    #: ``sensitivity``, ...) the draft's body lacked and the save took from the recipe's head
    #: revision, so the new revision keeps them (a browser tab older than the DW-1 fix had dropped
    #: the floor from the draft). Empty on every other answer. A declaration is removed on purpose
    #: only through ``POST /recipes/{id}/revisions``, whose answer names it in
    #: ``dropped_declarations``.
    carried_declarations: list[str] = Field(default_factory=list)


class RecipeSummary(BaseModel):
    id: str
    name: str
    description: str | None
    archived: bool
    head_revision_id: str | None
    head_hash: str | None
    step_count: int
    providers: list[str]
    revision_count: int
    versions_built: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    behaviour_key: str | None = None


class RecipeOut(RecipeSummary):
    revisions: list[RevisionOut]
    archived_at: datetime | None = None
    archived_by: str | None = None
    #: W3-c: see ``RecipeSaved.reference_warnings`` (the head revision's).
    reference_warnings: list[dict[str, Any]] = Field(default_factory=list)


class RecipeList(BaseModel):
    items: list[RecipeSummary]
    total: int
    page: int
    limit: int


class ImportOut(BaseModel):
    outcome: Literal["created", "already_present", "refused"]
    hash: str | None = None
    recipe: RecipeOut | None = None
    reasons: list[StepError] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
