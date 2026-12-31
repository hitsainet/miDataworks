"""The published answer contract, DERIVED from the live route table (feature 023; BRD-MIDATAWORKS-SHAPES-001).

``docs/schemas/midataworks-answers-v1.json`` (``midataworks.answer-contract/v1``) describes every
answer miDataworks serves, in miServer 044's layout (DW1):

- ``responses``: ``"<METHOD> <path>"`` -> each declared 2xx status -> that answer's JSON body
  schema, and ``x-approval-action`` on a gated route;
- ``excluded``: each route with no JSON body, with the media type its declaration names and why
  (a ``204`` is ``no body``; a JSON body declared ``x-reason: "attachment: ..."`` is served as a
  stored file, FTDD §5);
- ``errors``: ``app``, the one error envelope (``core/errors.py``);
- ``external``: each published ``docs/schemas`` document an answer references, with its file and
  sha256 (DW7);
- ``coverage``: the counts (FR-023.17); ``$defs``: only the definitions something reaches;
- ``revision`` and ``content_sha256``, which only the writer sets (FR-023.21).

It is generated from ``fastapi_app.openapi()``, never written by hand, and pinned by
``tests/unit/contract/test_answers_contract_sync.py``. Write and check it with the existing command
(IC-2)::

    cd backend && python -m scripts.generate_output_schemas --write
    cd backend && python -m scripts.generate_output_schemas --check

The writer (``write``) refuses a breaking change (FR-023.19): that needs
``midataworks-answers-v2.json`` beside this file. Nothing at run time reads the contract, and the
backend image does not carry ``docs/`` (FTDD §1).

Transforms, in order (FTDD §6.2): references rewritten to ``#/$defs/``; ``external_ref`` fields
replaced by a reference to their document; every always-sent field ``required`` (DW4); no
``additionalProperties: false`` (D3); external references checked against ``docs/schemas``; only
reachable definitions kept; coverage counted; the digest computed by the writer.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import contract_tools as tools

CONTRACT_FILENAME = "midataworks-answers-v1.json"
#: ``backend/src/schemas/answers_contract.py`` -> the repository root is three levels up.
SCHEMAS_DIR = Path(__file__).resolve().parents[3] / "docs" / "schemas"
CONTRACT_PATH = SCHEMAS_DIR / CONTRACT_FILENAME
ID = "https://hitsai.net/schemas/" + CONTRACT_FILENAME
KIND = "midataworks.answer-contract/v1"
NEXT_MAJOR = "midataworks-answers-v2.json"
REGENERATE = "cd backend && python -m scripts.generate_output_schemas --write"

_JSON = "application/json"
_ATTACHMENT = "attachment:"
_DEFAULT_DESCRIPTION = "Successful Response"
_EXCLUDE_FLAGS = (
    "response_model_exclude_none",
    "response_model_exclude_unset",
    "response_model_exclude_defaults",
)
_DESCRIPTION = (
    "GENERATED from miDataworks' registered routes (their response declarations, through FastAPI's "
    "OpenAPI document); do not edit by hand. Regenerate with `" + REGENERATE + "`; the writer "
    "refuses a breaking change, which needs " + NEXT_MAJOR + " beside this file. Keys of "
    "`responses` are '<METHOD> <path>'; each value maps a 2xx status to that answer's JSON body "
    "schema, and `x-no-body` lists a status that answers no body beside them. `required` lists "
    "every field a route always sends; extra keys are allowed. "
    "`excluded` lists each route with no JSON body, with its media type and why. `coverage` counts "
    "the `responses` entries whose every body is typed (`typed`) or not (`untyped`), the body "
    "schemas with more than one alternative (`unions`), the entries that reference a published "
    "document (`external`), and the `excluded` routes."
)


class BreakingAnswerChange(Exception):
    """The writer met a change the classifier calls breaking (or one no row names)."""

    def __init__(self, changes: list[tools.Change], unproven: list[str] | None = None) -> None:
        self.changes = changes
        self.unproven = list(unproven or ())
        lines = "\n".join(f"  {c}" for c in changes)
        why = "".join(f"\n  own schema not proven (ENH016-DW-ANS1): {p}" for p in self.unproven)
        super().__init__(
            f"{len(changes)} breaking change(s) to {CONTRACT_FILENAME}:\n{lines}{why}\n"
            f"a breaking change needs {NEXT_MAJOR} beside v1 (D6, DW8)"
        )


# -- ENH016-DW-ANS1 (operator, 2026-12-09): the published schemas this repository produces ---------


def own_schema_problems() -> dict[str, list[str]]:
    """Each published schema this repository produces that the ENH016-DW-ANS1 row may cover, by
    ``$id``, with why its conditions do not hold now ([] when they do). A schema missing here (the
    rubric, rule-set and runner files, the vendored ones) never takes the row."""
    from . import dataset_version as dv

    return {dv.SCHEMA_ID: dv.within_version_problems(SCHEMAS_DIR)}


def own_schemas() -> frozenset[str]:
    """The ``$id``s the writer passes to the classifier as ``own``: those proven just now."""
    return frozenset(sid for sid, found in own_schema_problems().items() if not found)


def _external_files() -> dict[str, tuple[str, str]]:
    """Every published document schema under ``docs/schemas`` by its ``$id``: (file, sha256)."""
    out: dict[str, tuple[str, str]] = {}
    for path in sorted(SCHEMAS_DIR.glob("*.json")):
        if path.name == CONTRACT_FILENAME:
            continue
        raw = path.read_bytes()
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        sid = doc.get("$id") if isinstance(doc, dict) else None
        if isinstance(sid, str):
            out[sid] = (f"docs/schemas/{path.name}", hashlib.sha256(raw).hexdigest())
    return out


def _error_defs(components: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``errors.app`` and the definitions it needs, from Pydantic's serialization schema. No route
    declares the envelope, so the served components do not move; a name that collides with a
    served component fails closed."""
    from pydantic.json_schema import models_json_schema

    from .answers_common import ErrorEnvelope

    _, schema = models_json_schema(
        [(ErrorEnvelope, "serialization")], ref_template=tools.OPENAPI_REF + "{model}"
    )
    extra: dict[str, Any] = schema.get("$defs", {})
    clash = sorted(name for name in extra if name in components and components[name] != extra[name])
    if clash:
        raise ValueError(f"error-envelope definitions clash with served components: {clash}")
    return {"app": {"$ref": tools.OPENAPI_REF + "ErrorEnvelope"}}, extra


def _reason(response: dict[str, Any], media: str, content: dict[str, Any]) -> str:
    reason = content.get("x-reason")
    if isinstance(reason, str) and reason:
        return reason
    text = response.get("description")
    if isinstance(text, str) and text and text != _DEFAULT_DESCRIPTION:
        return text
    return f"the route answers {media}, not JSON"


def _resolve_external_markers(node: Any) -> None:
    """In place: a schema carrying ``x-external-ref`` becomes a ``$ref`` to that document's ``$id``
    (its description kept)."""
    for schema in list(tools.walk(node)):
        sid = schema.pop(tools.EXTERNAL, None)
        if sid is None:
            continue
        description = schema.get("description")
        schema.clear()
        schema["$ref"] = sid
        if description:
            schema["description"] = description


#: What FastAPI merges into a declared ``responses`` model from a route's inferred
#: ``dict[str, Any]`` response model (DW3 as amended 2026-11-26, F1 (a)).
_INFERRED_DICT = {"type": "object", "additionalProperties": True}


def _documented(schema: dict[str, Any]) -> dict[str, Any]:
    """The declared answer of a documented-only route. Such a route keeps its inferred
    ``dict[str, Any]`` (or ``Any``) response model, so its served bytes are unchanged; FastAPI then
    merges that model's ``type``, ``additionalProperties`` and ``title`` beside the declared ``$ref``
    or union. Those siblings describe the run-time serializer, not the answer: they are dropped."""
    if not ("$ref" in schema or "anyOf" in schema or "oneOf" in schema):
        return schema
    drop = {"title"}  # an inferred ``Any`` merges only its title
    if all(schema.get(k) == v for k, v in _INFERRED_DICT.items()):
        drop |= set(_INFERRED_DICT)
    return {k: v for k, v in schema.items() if k not in drop}


def _operation_entry(
    key: str, operation: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The ``responses`` entry, or the ``excluded`` entry, of one operation."""
    entry: dict[str, Any] = {}
    other: dict[str, str] = {}
    attachment: str | None = None
    by_extension = False
    no_body: list[str] = []
    for status, response in sorted(operation.get("responses", {}).items()):
        if not status.startswith("2"):
            continue
        content = response.get("content") or {}
        if not content:
            no_body.append(status)
        for media, body in sorted(content.items()):
            reason = body.get("x-reason")
            if media == _JSON and isinstance(reason, str) and reason.startswith(_ATTACHMENT):
                attachment = reason
            elif media == _JSON:
                entry[status] = _documented(tools.rewrite_refs(body.get("schema", {})))
            else:
                other[media] = _reason(response, media, body)
                if body.get("x-media-by-extension"):
                    by_extension = True
    if entry:
        if other or attachment:
            raise ValueError(
                f"{key} declares a JSON body beside a non-JSON 2xx answer; declare one per route "
                "or extend the contract's layout"
            )
        # A 2xx with no body beside a JSON answer (an operator's 204 where an agent's call answers
        # the pending 202): listed by status under ``x-no-body``, with no schema.
        if no_body:
            entry["x-no-body"] = sorted(no_body)
        return dict(sorted(entry.items())), None
    if attachment is not None:
        return None, {"media_type": _JSON, "reason": attachment}
    if other:
        media = sorted(other)[0]
        row: dict[str, Any] = {"media_type": media, "reason": other[media]}
        if len(other) > 1:
            row["x-media-types"] = sorted(other)
        if by_extension:
            row["x-media-by-extension"] = True
        return None, row
    if no_body:
        return None, {"media_type": None, "reason": "no body"}
    raise ValueError(f"{key} declares no 2xx answer at all")


def build(openapi: dict[str, Any], routes: Iterable[Any]) -> dict[str, Any]:
    """The contract body (no ``revision``, no ``content_sha256``: the writer sets both) of the route
    contexts ``routes`` (``fastapi.routing.iter_route_contexts(app.routes)``), read from their OpenAPI
    document ``openapi``. Routes are read from the route table, not the document, so each one's own
    flags are checked and a route the document lacks fails closed."""
    from fastapi.routing import APIRoute

    components: dict[str, Any] = copy.deepcopy(openapi.get("components", {}).get("schemas", {}))
    responses: dict[str, Any] = {}
    excluded: dict[str, Any] = {}
    for ctx in routes:
        route = ctx.original_route
        if not isinstance(route, APIRoute) or not ctx.include_in_schema:
            continue
        path = str(ctx.path_format)
        flags = [f for f in _EXCLUDE_FLAGS if getattr(route, f, False)]
        if flags:
            raise ValueError(f"{path} sets {flags}: 'always sent' would be false (FR-023.1)")
        for method in sorted(ctx.methods or ()):
            key = f"{method} {path}"
            operation = openapi["paths"][path][method.lower()]
            entry, exclusion = _operation_entry(key, operation)
            if entry is not None:
                action = operation.get("x-approval-action")
                if action:
                    entry["x-approval-action"] = action
                responses[key] = entry
            else:
                excluded[key] = exclusion

    errors, error_defs = _error_defs(components)
    defs = tools.rewrite_refs({**components, **error_defs})
    errors = tools.rewrite_refs(errors)
    _resolve_external_markers([responses, defs])
    tools.always_sent_required(defs)
    tools.always_sent_required(responses)
    tools.open_objects(defs)
    tools.open_objects(responses)

    kept = tools.reachable_defs([responses, errors], defs)
    known = _external_files()
    external: dict[str, Any] = {}
    for schema in tools.walk([responses, kept]):
        ref = schema.get("$ref")
        if not _is_external(ref):
            continue
        if ref not in known:
            raise ValueError(f"unknown external $ref {ref!r}: no docs/schemas/*.json has that $id")
        for sibling in ("type", tools.OPEN_KEY, "title"):
            schema.pop(sibling, None)
        file, sha = known[ref]
        external[ref] = {"file": file, "sha256": sha}
    referencing = sum(
        1
        for entry in responses.values()
        if any(
            _is_external(s.get("$ref"))
            for s in tools.walk([entry, tools.reachable_defs([entry], kept)])
        )
    )

    ext = frozenset(external)
    typed = sum(1 for entry in responses.values() if _entry_typed(entry, kept, ext))
    unions = sum(
        1
        for entry in responses.values()
        for status, schema in entry.items()
        if status[:1].isdigit() and len(tools.members(schema, kept)) > 1
    )
    coverage = {
        "typed": typed,
        "unions": unions,
        "external": referencing,
        "excluded": len(excluded),
        "untyped": len(responses) - typed,
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": ID,
        "kind": KIND,
        "title": "miDataworks answers",
        "description": _DESCRIPTION,
        "responses": dict(sorted(responses.items())),
        "excluded": dict(sorted(excluded.items())),
        "errors": errors,
        "external": dict(sorted(external.items())),
        "coverage": coverage,
        "$defs": kept,
    }


def _is_external(ref: Any) -> bool:
    return isinstance(ref, str) and ref.startswith("https://")


def _entry_typed(entry: dict[str, Any], defs: dict[str, Any], external: frozenset[str]) -> bool:
    return all(tools.is_typed(s, defs, external) for k, s in entry.items() if k[:1].isdigit())


def untyped_routes(doc: dict[str, Any]) -> list[str]:
    """The ``responses`` keys with a body that is not typed (FR-023.4), sorted."""
    defs = doc.get("$defs") or {}
    ext = frozenset(doc.get("external") or {})
    return sorted(k for k, e in doc["responses"].items() if not _entry_typed(e, defs, ext))


def answers_contract() -> dict[str, Any]:
    """The contract body of this process's app (``src.main.fastapi_app``)."""
    from fastapi.routing import iter_route_contexts

    from ..main import fastapi_app

    return build(fastapi_app.openapi(), iter_route_contexts(fastapi_app.routes))


def body_of(doc: dict[str, Any]) -> dict[str, Any]:
    """``doc`` without the two keys the writer sets."""
    return {k: v for k, v in doc.items() if k not in tools.UNDIGESTED}


def finished(body: dict[str, Any], revision: int) -> dict[str, Any]:
    """``body`` with its ``revision`` and ``content_sha256`` (FR-023.21)."""
    doc = dict(body_of(body))
    doc["revision"] = revision
    doc["content_sha256"] = tools.content_digest(doc)
    return doc


def resolver(*docs: dict[str, Any]) -> tools.Resolver:
    """Reads each document the contracts' ``external`` names, by sha256, from this checkout's
    working tree and git history (the re-vendor row)."""
    files = {sid: row["file"] for doc in docs for sid, row in (doc.get("external") or {}).items()}
    return tools.git_resolver(SCHEMAS_DIR.parents[1], files)


def render(doc: dict[str, Any]) -> str:
    """The committed byte form (``contract_tools.render``)."""
    return tools.render(doc)


class UnprovenCodeSet(Exception):  # noqa: N818 - named as miServer's writer names it
    """The body declares an ``x-code-set`` that ``answers_code_sets`` does not prove (train CL):
    refused before classifying, so ``code set introduced`` is only rated on a proven one."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        lines = "\n".join(f"  {p}" for p in problems)
        super().__init__(
            f"{len(problems)} unproven code set(s) in {CONTRACT_PATH.name}:\n{lines}\n"
            "declare a set through answers_code_sets.code_set(name), from an entry whose "
            "authority is the code's"
        )


@dataclass(frozen=True)
class ApprovedWidening:
    """One enum widening the operator approved by name: at ``step`` (revision before, after), the
    enum at each of ``paths`` may gain exactly ``added`` and nothing else. Any other widening, or
    the same paths gaining another value, stays breaking."""

    step: tuple[int, int]
    paths: frozenset[str]
    added: frozenset[str]
    approved_by: str
    approved_on: str
    why: str


#: Operator-approved widenings (precedent ee3a56f5, rev 16's role widening). Each is narrow:
#: one revision step, named paths, named values.
APPROVED_WIDENINGS: tuple[ApprovedWidening, ...] = (
    ApprovedWidening(
        step=(19, 20),
        paths=frozenset(
            {
                "$defs.CalibrationStatus.properties.rule.anyOf[0].enum",
                # the same rule on the record's verdict: without it every paired-rule record read
                # answered 500 (027-P2)
                "$defs.VerdictOut.properties.rule.anyOf[0].enum",
            }
        ),
        added=frozenset({"paired_rater"}),
        approved_by="Sean McIntyre (operator)",
        approved_on="2026-12-18",
        why="027 FR-027.11: the paired rater rule; already in dataset-version v1's CalibrationRef",
    ),
    ApprovedWidening(
        step=(21, 22),
        paths=frozenset({"$defs.ApprovalPending.properties.action.enum"}),
        added=frozenset({"family_alias_write"}),
        approved_by="operator, Sean McIntyre, 2026-12-18; TD-027-1",
        approved_on="2026-12-18",
        why="TD-027-1 (027 FR-027.28): an agent's request to set or clear a model-family alias "
        "waits for the operator",
    ),
)


def _at(body: Any, path: str) -> Any:
    """The node at a classifier path such as ``$defs.X.properties.rule.anyOf[0].enum``."""
    node = body
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            node = node[int(part[1:-1])]
        else:
            node = node[part]
    return node


def without_approved_widenings(
    breaking: list[Any],
    old_body: dict[str, Any],
    new_body: dict[str, Any],
    before_revision: int,
    after_revision: int,
) -> list[Any]:
    """``breaking`` less the rows an :data:`APPROVED_WIDENINGS` entry covers for this comparison:
    an ``enum widened`` row on a named path, in a comparison crossing the named step, whose enum
    gained exactly the named values and lost none."""
    out = []
    for change in breaking:
        covered = False
        for w in APPROVED_WIDENINGS:
            if not (before_revision <= w.step[0] and after_revision >= w.step[1]):
                continue
            if change.row != "enum widened" or change.path not in w.paths:
                continue
            try:
                before = {str(v) for v in _at(old_body, change.path)}
                after = {str(v) for v in _at(new_body, change.path)}
            except (KeyError, IndexError, TypeError):
                continue
            if before <= after and after - before == set(w.added):
                covered = True
        if not covered:
            out.append(change)
    return out


def write(
    body: dict[str, Any] | None = None,
    path: Path = CONTRACT_PATH,
    code_sets: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write ``path`` from ``body`` (default: this process's contract), refusing a breaking change.

    Equal bodies: nothing is written. All changes additive: ``revision`` + 1. No committed file:
    revision 1. Any breaking change: ``BreakingAnswerChange``, and the committed bytes stay as
    they were. A declared code set the registry (``code_sets``, default
    ``answers_code_sets.registry()``) does not prove: ``UnprovenCodeSet``, nothing written
    (train CL)."""
    from . import answers_code_sets

    new = answers_contract() if body is None else body_of(body)
    unproven = tools.code_set_problems(
        new, answers_code_sets.registry() if code_sets is None else code_sets
    )
    if unproven:
        raise UnprovenCodeSet(unproven)
    if path.is_file():
        old: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if body_of(old) == new and not problems(old):
            return old
        proofs = own_schema_problems()
        own = frozenset(sid for sid, found in proofs.items() if not found)
        before_revision = int(old.get("revision", 0))
        bad = without_approved_widenings(
            tools.breaking(tools.classify(body_of(old), new, resolver(old, new), own)),
            body_of(old),
            new,
            before_revision,
            before_revision + 1,
        )
        if bad:
            raise BreakingAnswerChange(bad, [f"{s}: {p}" for s, f in proofs.items() for p in f])
        doc = finished(new, int(old.get("revision", 0)) + 1)
    else:
        doc = finished(new, 1)
    path.write_text(render(doc), encoding="utf-8")
    return doc


def problems(doc: dict[str, Any]) -> list[str]:
    """What is wrong with a committed contract on its own: a hand edit leaves ``content_sha256``
    stale, because only the writer sets it (FR-023.21)."""
    out = []
    revision = doc.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        out.append(f"revision {revision!r} is not a positive integer")
    if doc.get("content_sha256") != tools.content_digest(doc):
        out.append(
            "content_sha256 does not match the content: was the file edited by hand? "
            f"Regenerate it with `{REGENERATE}`"
        )
    return out


def stale(committed_text: str, body: dict[str, Any]) -> list[str]:
    """Why the committed contract text is not the generated one, or [] when it is."""
    if not committed_text:
        return [f"{CONTRACT_PATH} is missing: run `{REGENERATE}`"]
    old = json.loads(committed_text)
    out = problems(old)
    if body_of(old) != body:
        out.append(f"{CONTRACT_PATH} is stale against the live routes: run `{REGENERATE}`")
    elif committed_text != render(finished(body, int(old.get("revision", 0)))):
        out.append(f"{CONTRACT_PATH} is not in the writer's byte form: run `{REGENERATE}`")
    return out
