"""Bodies and answers of the model-family alias routes (TD-027-1; ``endpoints/model_families.py``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FamilyAliasSet(_Body):
    family: str
    reason: str | None = None


class FamilyAliasClear(_Body):
    reason: str | None = None


class FamilyAliasRow(BaseModel):
    """One alias row (``services/generation/family_aliases.py`` ``_as_dict``)."""

    key: str
    action: Literal["set", "clear"]
    family: str | None
    reason: str
    set_by: str
    origin: str
    created_at: str | None


class FamilyPreview(BaseModel):
    """What a model id gives: its stripped ``key``, its ``family`` after the aliases, and every
    family it belongs to (a distilled model is its teacher's and its student's)."""

    model_id: str
    key: str
    family: str
    families: list[str]


class ModelFamilies(BaseModel):
    """The alias table (``family_aliases.view``)."""

    aliases: list[FamilyAliasRow]
    history: list[FamilyAliasRow]
    preview: FamilyPreview | None
