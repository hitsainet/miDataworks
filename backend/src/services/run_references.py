"""Recipe steps that name a run or a source that is not there (MCP gap W3-c, 2026-11-26).

FU-7a's pass-2 draft cloned a recipe whose ``threshold_labeler`` step named ``label_run_id``
``lr_M1_PENDING``. ``dataworks_clone_recipe`` and ``dataworks_validate_recipe`` both accepted it
without a word, and ``dataworks_plan_build`` said ``valid``, while the build itself refuses: a step
reads ``runs/<id>/labels.parquet`` and fails ``label_run_not_published``, and a request that binds
the id is refused ``binding_not_found`` (``bindings.resolve_bindings``).

The reference parameters are found in the LIVE operator registry, by name: every
``params_schema`` property ending ``_run_id`` (a label run, or a generation run for
``generation_run_id``), ``_source_id`` (an imported source: a benchmark), ``calibration_set_id``
or ``_version_id`` (a version: 026's benchmark pin).
A run is looked up with the build's own binding resolvers (``bindings.BINDING_RESOLVERS``), so
"exists" and "completed" mean what the build means. Each finding names the code the build refuses
with:

- ``binding_not_found``: the id names no run. A run id is minted by miDataworks, so the step can
  never build as written. An ERROR for ``dataworks_validate_recipe`` and ``dataworks_plan_build``.
- ``binding_incomplete``: the run exists but has not completed. ``dataworks_plan_build`` is an
  ERROR (the build refuses it now); ``dataworks_validate_recipe`` a step WARNING (the run may
  complete before the build).
- ``benchmark_not_found`` (``contamination_service.load_benchmark``), ``calibration_set_not_found``
  (``calibration_labels``): the id names no source or calibration set. An ERROR for both.

Saving or cloning a recipe is never refused for them (a draft may wait on a run): the answer carries
them as ``reference_warnings``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from ..models.calibration import CalibrationSet
from ..models.source import Source
from .bindings import BINDING_RESOLVERS
from .operator_port import OperatorRefusal, registry

Kind = Literal["label_run", "generation_run", "source", "calibration_set", "version"]
Problem = Literal[
    "binding_not_found",
    "binding_incomplete",
    "benchmark_not_found",
    "calibration_set_not_found",
    "version_not_found",
]

#: The tools that list each kind, named in a finding's message.
LIST_TOOL: dict[str, str] = {
    "label_run": "dataworks_list_label_runs",
    "generation_run": "dataworks_list_generation_runs",
    "source": "dataworks_list_sources",
    "calibration_set": "dataworks_list_calibration_sets",
    "version": "dataworks_list_versions",
}
#: A missing source or calibration set: the code its step fails with.
NOT_FOUND: dict[str, Problem] = {
    "source": "benchmark_not_found",
    "calibration_set": "calibration_set_not_found",
    # 026: decontaminate@1.1.0's benchmark_version_id (contamination_service.require_version)
    "version": "version_not_found",
}


def reference_kind(param: str) -> Kind | None:
    """What a step parameter names, from its name; None when it names no run or source."""
    if param.endswith("_source_id"):
        return "source"
    if param.endswith("calibration_set_id"):
        return "calibration_set"
    if param.endswith("_version_id"):
        return "version"
    if param.endswith("generation_run_id"):
        return "generation_run"
    if param.endswith("_run_id"):
        return "label_run"
    return None


def reference_params(name: str, version: str) -> dict[str, Kind]:
    """The operator's reference parameters (from its manifest in the live registry), or {} when
    the operator is not installed (validation reports that on its own)."""
    from ..operators.errors import OperatorError
    from ..operators.registry import current

    try:
        entry = current().entry(name, version)
    except OperatorError:
        return {}
    if entry.manifest is None:
        return {}
    properties = (entry.manifest.params_schema or {}).get("properties") or {}
    out: dict[str, Kind] = {}
    for param in properties:
        kind = reference_kind(str(param))
        if kind is not None:
            out[str(param)] = kind
    return out


@dataclass(frozen=True)
class Finding:
    step: int
    param: str
    kind: Kind
    id: str
    problem: Problem

    def message(self) -> str:
        what = self.kind.replace("_", " ")
        listed = f"list them with {LIST_TOOL[self.kind]}"
        if self.problem == "binding_incomplete":
            return (
                f"Step {self.step}'s {self.param} names {what} {self.id}, which has not completed: "
                "a build binds only completed runs, so dataworks_plan_build and the build refuse "
                "it (binding_incomplete) until it does."
            )
        return (
            f"Step {self.step}'s {self.param} names no {what}: {self.id} does not exist, so "
            f"dataworks_plan_build and the build refuse this step ({self.problem}). Name an "
            f"existing {what} ({listed})."
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "param": self.param,
            "kind": self.kind,
            "id": self.id,
            "code": self.problem,
            "message": self.message(),
        }


async def find(db: AsyncSession, raw: Any) -> list[Finding]:
    """Every reference parameter of every step that names a missing or unfinished run, or a
    missing source, in step order."""
    steps = raw.get("steps") if isinstance(raw, Mapping) else None
    if not isinstance(steps, list):
        return []
    out: list[Finding] = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, Mapping):
            continue
        params = step.get("params")
        if not isinstance(params, Mapping):
            continue
        name, version = str(step.get("operator")), str(step.get("version"))
        try:
            registry().get(name, version)  # the registry validation reads: it reports a refusal
        except OperatorRefusal:
            continue
        refs = reference_params(name, version)
        for param, kind in refs.items():
            value = params.get(param)
            if not isinstance(value, str) or not value:
                continue
            problem = await _problem(db, kind, value)
            if problem is not None:
                out.append(Finding(index, param, kind, value, problem))
    return out


async def _problem(db: AsyncSession, kind: Kind, value: str) -> Problem | None:
    if kind == "source":
        # A source id is a UUID: any other text names no source (and is never sent to the query).
        try:
            uuid.UUID(value)
        except ValueError:
            return NOT_FOUND[kind]
        return None if await db.get(Source, value) is not None else NOT_FOUND[kind]
    if kind == "calibration_set":
        return None if await db.get(CalibrationSet, value) is not None else NOT_FOUND[kind]
    if kind == "version":
        from ..models import Version

        try:
            uuid.UUID(value)
        except ValueError:
            return NOT_FOUND[kind]
        return None if await db.get(Version, value) is not None else NOT_FOUND[kind]
    resolver = BINDING_RESOLVERS.get(kind)
    if resolver is None:  # a fault in miDataworks: the build refuses it the same way
        return "binding_not_found"
    record = await resolver(db, value)
    if record is None:
        return "binding_not_found"
    return None if record.get("complete", False) else "binding_incomplete"
