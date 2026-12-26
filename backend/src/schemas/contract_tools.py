"""Pure transforms behind the published answer contract (feature 023, FTID §3.1). STANDARD LIBRARY ONLY.

``answers_contract.py`` builds ``docs/schemas/midataworks-answers-v1.json`` from the live OpenAPI
document with these functions; ``scripts/generate_output_schemas.py`` uses the reference and
reachability helpers; the test validator (``tests/support/answer_validator.py``) derives its strict
form with ``strict_form``; and the classifier decides whether a new contract is additive.

The design follows miServer feature 044 (``miserver/api/schemas/contract_tools.py``, read at
``a8ff9281``; DW8, DT8): the ``required`` rule, the open and strict forms, and the classifier's row
names are the same, so one reader serves every app's contract and the cross-repo parity test
(``tests/unit/contract/test_answers_contract_consumers.py``) can hold the two classifiers to the same
answer on shared pairs. The code is miDataworks' own and imports nothing from miServer (ADR-001).
It imports only the standard library (``tests/unit/contract/test_contract_tools.py`` holds that), so
the parity test can load it in any interpreter.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

#: JSON Schema's key for "what other keys an object may carry".
OPEN_KEY = "additionalProperties"
#: A field some answers leave out (``answers_common.may_be_absent()``); never ``required`` here.
MAY_BE_ABSENT = "x-may-be-absent"
#: A field whose value is a published ``docs/schemas`` document (``answers_common.external_ref()``).
EXTERNAL = "x-external-ref"
#: Where the OpenAPI document keeps its models, and where the contract keeps them.
OPENAPI_REF = "#/components/schemas/"
DEFS_REF = "#/$defs/"
#: The two top-level keys the digest leaves out; the writer sets both (FR-023.21).
UNDIGESTED = ("revision", "content_sha256")


def render(doc: dict[str, Any]) -> str:
    """The committed byte form: sorted keys, two-space indent, UTF-8 text, a trailing newline."""
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def walk(node: Any) -> Iterator[dict[str, Any]]:
    """Every dict at or below ``node``, depth first."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def rewrite_refs(node: Any, prefix: str = OPENAPI_REF) -> Any:
    """A copy of ``node`` whose ``<prefix>X`` references read ``#/$defs/X``."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str) and value.startswith(prefix):
                out[key] = DEFS_REF + value[len(prefix) :]
            else:
                out[key] = rewrite_refs(value, prefix)
        return out
    if isinstance(node, list):
        return [rewrite_refs(item, prefix) for item in node]
    return node


def refs(node: Any) -> set[str]:
    """The names of every ``#/$defs/<name>`` reference at or below ``node``."""
    return {
        s["$ref"][len(DEFS_REF) :]
        for s in walk(node)
        if isinstance(s.get("$ref"), str) and s["$ref"].startswith(DEFS_REF)
    }


def reachable_defs(roots: list[Any], defs: dict[str, Any]) -> dict[str, Any]:
    """Only the definitions a ``#/$defs/`` reference reaches from ``roots``, sorted by name
    (FR-023.18). A reference to a definition ``defs`` lacks raises ``KeyError``: a dangling
    reference is a generator bug, never something to drop quietly."""
    seen: dict[str, Any] = {}
    todo = sorted(refs(roots))
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen[name] = defs[name]
        todo.extend(sorted(refs(defs[name]) - set(seen)))
    return dict(sorted(seen.items()))


def always_sent_required(node: Any) -> None:
    """In place: every object schema with ``properties`` requires each property not marked
    ``x-may-be-absent``, and the marker is removed. "Required" means "always sent" (DW4); an object
    whose list comes out empty carries no ``required``."""
    for schema in list(walk(node)):
        props = schema.get("properties")
        if not isinstance(props, dict):
            continue
        required = sorted(
            name
            for name, prop in props.items()
            if not (isinstance(prop, dict) and prop.pop(MAY_BE_ABSENT, False))
        )
        if required:
            schema["required"] = required
        else:
            schema.pop("required", None)


def open_objects(node: Any) -> Any:
    """In place: delete every ``additionalProperties: false``, so extra keys never break a client
    (D3). A schema-valued ``additionalProperties`` (a map) stays."""
    for schema in walk(node):
        if schema.get(OPEN_KEY) is False:
            del schema[OPEN_KEY]
    return node


def strict_form(node: Any) -> Any:
    """A COPY in which every object with named ``properties`` refuses keys it does not declare
    (DW5). A map (only ``additionalProperties``) still accepts any key, and a model that declares
    its extras (``additionalProperties: true``) keeps them. The members of ``allOf`` and the
    branches of ``if``/``then``/``else`` are views of one object, so they are not closed
    themselves; the objects nested inside them are."""
    out = copy.deepcopy(node)

    def close(value: Any, view: bool) -> None:
        if isinstance(value, dict):
            if not view and isinstance(value.get("properties"), dict) and OPEN_KEY not in value:
                value[OPEN_KEY] = False
            for key, sub in value.items():
                if key == "properties" and isinstance(sub, dict):
                    for prop in sub.values():
                        close(prop, False)
                elif key == "allOf" and isinstance(sub, list):
                    for member in sub:
                        close(member, True)
                else:
                    close(sub, key in ("if", "then", "else"))
        elif isinstance(value, list):
            for item in value:
                close(item, False)

    close(out, False)
    return out


def deref(schema: Any, defs: dict[str, Any]) -> Any:
    """Follow ``#/$defs/`` references until a schema that is not one (an unknown name is ``{}``)."""
    hops = 0
    while (
        isinstance(schema, dict)
        and isinstance(schema.get("$ref"), str)
        and schema["$ref"].startswith(DEFS_REF)
        and hops <= 50
    ):
        schema = defs.get(schema["$ref"][len(DEFS_REF) :], {})
        hops += 1
    return schema


def _is_null(schema: Any, defs: dict[str, Any]) -> bool:
    resolved = deref(schema, defs)
    return isinstance(resolved, dict) and resolved.get("type") == "null"


def is_typed(
    schema: Any,
    defs: dict[str, Any],
    external: frozenset[str] | set[str] = frozenset(),
    _depth: int = 0,
) -> bool:
    """FR-023.4. Typed: an object with named properties; an array of typed items; a ``oneOf`` or
    ``anyOf`` whose non-null members are all typed; a ``$ref`` to a document listed in
    ``external``. Not typed: ``{}``, ``Any``, an object without properties (``dict[str, Any]`` or
    any other map at the top), an array of untyped items, anything else."""
    if _depth > 40 or not isinstance(schema, dict) or not schema:
        return False
    ref = schema.get("$ref")
    if isinstance(ref, str) and not ref.startswith(DEFS_REF):
        return ref in external
    schema = deref(schema, defs)
    if not isinstance(schema, dict) or not schema:
        return False
    for key in ("anyOf", "oneOf"):
        if key in schema:
            members = [m for m in schema[key] if not _is_null(m, defs)]
            return bool(members) and all(is_typed(m, defs, external, _depth + 1) for m in members)
    props = schema.get("properties")
    if isinstance(props, dict) and props:
        return True
    if schema.get("type") == "array":
        return is_typed(schema.get("items") or {}, defs, external, _depth + 1)
    return False


def members(schema: Any, defs: dict[str, Any]) -> list[Any]:
    """The non-null alternatives of a schema: itself, or its ``anyOf``/``oneOf`` members,
    flattened through references."""
    resolved = deref(schema, defs)
    for key in ("anyOf", "oneOf"):
        if isinstance(resolved, dict) and key in resolved:
            return [m for member in resolved[key] for m in members(member, defs)]
    return [] if _is_null(resolved, defs) else [schema]


def content_digest(doc: dict[str, Any]) -> str:
    """FR-023.21: SHA-256 of the rendered document with ``revision`` and ``content_sha256`` left
    out, so the pin recomputes it anywhere, the mirror included."""
    body = {k: v for k, v in doc.items() if k not in UNDIGESTED}
    return hashlib.sha256(render(body).encode("utf-8")).hexdigest()


# -- the classifier (FR-023.19; miServer FR-044.16's table: D6 plus SH12) ----------------------------

#: ENH014-CLASSIFIER-GATING's two rows (operator, 2026-11-30, about 12:30 AM ET; see `ADDITIVE_ROWS`).
NEWLY_GATED = "newly gated"
CONDITIONAL_FORM_ADDED = "conditional form added"
#: ENH014-D10-ROW3 (operator, 2026-11-30, about 6:00 AM ET): a route leaving `excluded` because it gained a gate.
NEWLY_COVERED_WITH_GATE = "newly covered with its gate"
#: ENH016-APPROVAL-RESULT-UNION (suite D62): an approval action's result union gains a member.
APPROVAL_RESULT_MEMBER_ADDED = "approval result member added"
#: Where that row applies: the `result` of one action's conditional member of `ApprovalRead`.
_APPROVAL_RESULT_PATH = re.compile(
    r"^\$defs\.ApprovalRead\.allOf\[\d+\]\.then\.properties\.result$"
)
#: RESPONSE-UNION-MEMBER-ADDED (operator, Sean McIntyre, 2026-12-18; ENH-018 049-C). See
#: `ADDITIVE_ROWS`.
RESPONSE_UNION_MEMBER_ADDED = "response union member added"
#: Where that row applies: one status code's answer schema in `responses`.
_RESPONSE_ANSWER_PATH = re.compile(r"^responses\.[^.]+ [^.]+(?:\.[^.]+)*?\.[1-5]\d\d$")
#: ROLE-SET-WIDENING (operator, 2026-12-13, ET): a producer-declared role code set gains values. See `ADDITIVE_ROWS`.
ROLE_SET_WIDENED = "role code set widened"
#: The declaration that a code set (``x-code-set``) is a ROLE set: a consumer must refuse a role it does not know
#: (miDataworks FR-021.34), so a reader of the old set is never misled by a new value. Valid only beside ``x-code-set``
#: (``code_set_problems`` refuses it alone); the producer renders it from its code-set registry, never by hand.
ROLE_CODE_SET = "x-role-code-set"
#: The route annotation a gated route carries in the contract (`x-approval-action`).
APPROVAL_MARKER = "x-approval-action"
#: APPROVAL-MARKER-MOVED-TO-NEW-ACTION (operator, Sean McIntyre, 2026-12-25, option A; miForge's save-base route
#: leaving `gpu_start` for a new `base_save`). See `ADDITIVE_ROWS` and `_marker_moved`.
MARKER_MOVED_TO_NEW_ACTION = "approval marker moved to a new action"
#: ENH016-DW-ANS1 (operator, 2026-12-09, option (a)): a published schema THIS repository produces, revised within its
#: own version. See `ADDITIVE_ROWS` and `_own_revision`.
OWN_SCHEMA_REVISED = "own schema revised within its version"
#: What an own schema's revision never absorbs: each makes a document written before it invalid, or a field its
#: reader relied on absent or of another type. These are what the producer's added-within-v1 tests forbid (fields
#: added within a version are optional; every earlier field stays, required as before), so the row holds them
#: breaking in the classifier itself rather than trusting a test it cannot run.
NOT_WITHIN_VERSION = (
    "removed",
    "made required",
    "retyped",
    "sometimes absent",
    # ENH016-DW-ANS1 tightening (tracked, 026 FTASKS 8.x hand-off): three narrowings of what an EXISTING node accepts,
    # each of which can make a document written before the revision invalid. The rest of the classifier rates them
    # "enum widened", "constraint introduced" (or the additive "code set introduced") or unlisted, rows the own
    # revision would otherwise absorb; ``_tightenings`` names them for this check only.
    "enum value removed",
    "constraint added",
    "closed",
)
#: ``_tightenings``: keys that narrow an existing value when added or changed.
_TIGHTENING_KEYS = (
    "pattern",
    "maxLength",
    "minLength",
    "maximum",
    "minimum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "maxItems",
    "minItems",
    "multipleOf",
    "maxProperties",
    "minProperties",
    "uniqueItems",
)

#: The rows that are additive. Every other row is breaking, and so is a change no row names.
ADDITIVE_ROWS = frozenset(
    {
        "new route",
        "new status code",
        "new optional field",
        "new always-sent field",
        "descriptive",
        "vendored schema revised (additive)",
        # CLASSIFIER-EVIDENCE-ROW (operator, 2026-11-29; train CL): a free value gains an ``enum``,
        # ``const`` or ``pattern`` that the node declares as the producer's code set
        # (``x-code-set``). The writer refuses an unproven declaration (``code_set_problems``), and
        # the evidence test keeps the committed one equal to the code's set.
        "code set introduced",
        # ENH014-CLASSIFIER-GATING (operator, 2026-11-30, about 12:30 AM ET; proposed by train PW1-S, accepted). A
        # covered route that becomes gated gains its `x-approval-action` marker ONLY together with its pending 202
        # (itself "new status code"): "newly gated". A new action's stored result gains its history form, an `allOf`
        # member keyed on an action value the old document never named: "conditional form added". Every other change
        # of a marker or of an `allOf`'s length stays unlisted. Every copy of this classifier (miWorkbench,
        # miDataworks, miForge) carries the same rows, as CLASSIFIER-EVIDENCE-ROW's did.
        NEWLY_GATED,
        CONDITIONAL_FORM_ADDED,
        # ENH014-D10-ROW3 (operator, 2026-11-30, about 6:00 AM ET): a route moving from `excluded` to the typed
        # `responses` section is additive ONLY when it arrives with its gate in the same change: the marker, a pending
        # 202 as its only JSON answer, and the media type it answered before still answered (`x-variants`). See
        # `_gate_arrival`. Every other move between the two sections stays breaking.
        NEWLY_COVERED_WITH_GATE,
        # ENH016-DW-ANS1 (operator, 2026-12-09, option (a); found at miDataworks 026's build, FTASKS 4.9). A schema
        # this repository produces (its file is in this repository's `docs/schemas/`, under the name its `$id`
        # publishes), revised within its own version, is additive when its byte-sync test and its added-within-v1
        # tests pass and its `$id` is unchanged. The writer passes the `$id`s whose conditions it has just proven
        # (`classify(..., own=...)`; miDataworks: `answers_contract.own_schemas()`); with none passed the row never
        # fires. A change in `NOT_WITHIN_VERSION` stays breaking under it. Every copy of this classifier (miServer,
        # miWorkbench, miForge) carries the same row, as the earlier operator rows did.
        OWN_SCHEMA_REVISED,
        # ENH016-APPROVAL-RESULT-UNION (suite D62, operator, 2026-12-10): an approval action's stored-result union
        # (`$defs.ApprovalRead.allOf[i].then.properties.result.anyOf`) GAINS a member while keeping every old one: a
        # reader of the old union still reads every old result. A member removed (or changed) stays breaking. Every
        # copy of this classifier (miServer, miWorkbench, miForge) carries the same row (miServer `9a0f18ab`).
        APPROVAL_RESULT_MEMBER_ADDED,
        # ROLE-SET-WIDENING (operator, 2026-12-13, ET): an ``enum`` that GAINS values while keeping every old one is
        # additive ONLY on a node the producer declares a role code set (``x-code-set`` with ``x-role-code-set:
        # true``, proven against the code's set by ``code_set_problems``), because consumers must refuse a role they
        # do not know (miDataworks FR-021.34). Any other enum widened stays breaking ("enum widened"), and so does a
        # role value removed. Every copy of this classifier (miServer, miWorkbench, miForge) carries the same row.
        ROLE_SET_WIDENED,
        # RESPONSE-UNION-MEMBER-ADDED (operator, Sean McIntyre, 2026-12-18; ENH-018 049-C): a
        # route's answer schema (`responses.<route>.<status>`) that was one schema X, or a
        # `oneOf`/`anyOf` union, becomes a `oneOf`/`anyOf` union that keeps every old member
        # UNCHANGED (X itself, or each old member, by its text) and gains members. A reader of the
        # old answer still reads every answer it read before. An old member changed or dropped,
        # any other key changed beside the union, or the same shape anywhere but a route's answer
        # stays breaking. Every copy of this classifier in the suite carries the same row.
        RESPONSE_UNION_MEMBER_ADDED,
        # APPROVAL-MARKER-MOVED-TO-NEW-ACTION (operator, Sean McIntyre, 2026-12-25, option A; miServer 1a00116b):
        # a route's `x-approval-action` marker that changes from action X to action Y is additive ONLY when (1) Y is
        # new in this change (the old document never names it), (2) every approval definition that kept a result form
        # for X holding members for this route (the `__history` forms of the definitions the route's old answers reach)
        # now has a form for Y holding every one of them, and (3) X's form still holds them, so an approval row filed
        # before (action X, a result of this route) still validates. At least one such member must exist. A marker
        # removed, moved to an action the old document named, moved without the result takeover, or X losing a member
        # stays breaking. Every copy of this classifier (miServer, miWorkbench, miDataworks, miForge) carries the row.
        MARKER_MOVED_TO_NEW_ACTION,
    }
)
#: The fail-closed row.
UNLISTED = "unlisted change"
#: The same narrowing without the declaration: breaking (train CL; debt F3-2, it read "enum
#: widened").
INTRODUCED = "constraint introduced"
CODE_SET_INTRODUCED = "code set introduced"
#: The declaration that a node's ``enum``, ``const`` or ``pattern`` is the producer's code set
#: (miServer ``0xcc/reviews/train_cl_2026-11-29.md`` §2.1); its value names an entry of
#: ``schemas/answers_code_sets.py``.
CODE_SET = "x-code-set"
#: The keys that narrow a value to a set (or a shape).
CONSTRAINTS = ("enum", "const", "pattern")
#: Keys that validate nothing; a change to one is descriptive.
_DESCRIPTIVE = ("description", "title", "$comment", CODE_SET, ROLE_CODE_SET)
#: Keys whose change retypes a value.
_RETYPING = ("type", "format")
#: Top-level keys derived from others, never compared on their own.
_DERIVED_TOP = ("coverage", *UNDIGESTED)


@dataclass(frozen=True)
class Change:
    """One difference between two contract documents, and the row of the table it falls under."""

    path: str
    row: str

    @property
    def breaking(self) -> bool:
        return self.row not in ADDITIVE_ROWS

    def __str__(self) -> str:
        return f"{self.path}: {self.row}"


#: ``resolve($id, sha256)`` -> the document with that ``$id`` whose bytes hash to that sha256, or None.
Resolver = Callable[[str, str], "dict[str, Any] | None"]


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


class _Classify:
    """One comparison of an old and a new document; ``changes`` collects what it finds."""

    def __init__(
        self,
        old: dict[str, Any],
        new: dict[str, Any],
        resolve: Resolver | None,
        own: frozenset[str] = frozenset(),
    ) -> None:
        self.old_defs: dict[str, Any] = old.get("$defs") or {}
        self.new_defs: dict[str, Any] = new.get("$defs") or {}
        #: RESPONSE-UNION-MEMBER-ADDED (049 review F1): where a `oneOf` member's `$ref` resolves.
        self.old_external: dict[str, Any] = old.get("external") or {}
        self.new_external: dict[str, Any] = new.get("external") or {}
        self.resolve = resolve
        #: ENH016-DW-ANS1: the `$id`s of the published schemas this repository produces, proven by the writer.
        self.own = own
        self.changes: list[Change] = []
        self.compared: set[str] = set()
        #: Every string the old document holds, for the "conditional form added" row's evidence.
        self.old_strings: set[str] = set(_strings(old))

    def add(self, path: str, row: str) -> None:
        self.changes.append(Change(path, row))

    # definitions ---------------------------------------------------------------------------------

    def definition(self, name: str) -> None:
        """Compare definition ``name`` once, old against new."""
        if name in self.compared:
            return
        self.compared.add(name)
        if name not in self.new_defs:
            self.add(f"$defs.{name}", "removed")
        elif name in self.old_defs:
            self.schema(self.old_defs[name], self.new_defs[name], f"$defs.{name}")

    def follow(self, node: Any) -> None:
        """Equal text can still reference a definition whose content changed: compare those."""
        for name in sorted(refs(node)):
            self.definition(name)

    # schemas -------------------------------------------------------------------------------------

    def schema(self, old: Any, new: Any, path: str) -> None:
        if old != new and self._response_union_widened(old, new, path):
            return
        if old == new:
            self.follow(new)
            return
        if not isinstance(old, dict) or not isinstance(new, dict):
            self.add(path, UNLISTED)
            return
        old_ref, new_ref = old.get("$ref"), new.get("$ref")
        if old_ref != new_ref:
            self.add(f"{path}.$ref", "retyped")
        elif isinstance(old_ref, str) and old_ref.startswith(DEFS_REF):
            self.definition(old_ref[len(DEFS_REF) :])
        for key in sorted(set(old) | set(new)):
            if key == "$ref":
                continue
            a, b = old.get(key), new.get(key)
            sub = f"{path}.{key}"
            if a == b and not (key in CONSTRAINTS and (key in old) != (key in new)):
                # (A ``const: null`` added or dropped equals the absent key: train CL counts it.)
                self.follow(b)
            elif key in _DESCRIPTIVE:
                self.add(sub, "descriptive")
            elif key in _RETYPING:
                self.add(sub, "retyped")
            elif key == "properties":
                open_before = old.get(OPEN_KEY) is not False
                self.properties(a or {}, b or {}, set(new.get("required") or ()), sub, open_before)
            elif key == "required":
                self.required(
                    set(a or ()),
                    set(b or ()),
                    old.get("properties") or {},
                    new.get("properties") or {},
                    path,
                )
            elif key in CONSTRAINTS and key not in old:
                # Train CL: a free value narrowed; additive only with the producer's declaration.
                self.add(sub, _introduced(new))
            elif key == "enum":
                # Dropped, or a value added: wider. Only values removed: narrowed, unlisted.
                widened = {_canonical(v) for v in b or ()} - {_canonical(v) for v in a or ()}
                kept = {_canonical(v) for v in a or ()} <= {_canonical(v) for v in b or ()}
                if key in new and widened and kept and _role_set(old) and _role_set(new):
                    self.add(sub, ROLE_SET_WIDENED)
                else:
                    self.add(sub, "enum widened" if key not in new or widened else UNLISTED)
            elif key == "const":
                self.add(sub, "enum widened")
            elif self._descend(key, a, b):
                self.schema(a, b, sub)
            elif key == "allOf" and isinstance(a, list) and isinstance(b, list) and len(b) > len(a):
                self.conditional_members(a, b, sub)
            elif (
                key == "anyOf"
                and isinstance(a, list)
                and isinstance(b, list)
                and len(b) > len(a)
                and _APPROVAL_RESULT_PATH.match(path)
            ):
                self.result_members(a, b, sub)
            elif (
                key in ("anyOf", "oneOf", "allOf")
                and isinstance(a, list)
                and isinstance(b, list)
                and len(a) == len(b)
            ):
                for i, (x, y) in enumerate(zip(a, b, strict=True)):
                    self.schema(x, y, f"{sub}[{i}]")
            else:
                self.add(sub, UNLISTED)

    def _response_union_widened(self, old: Any, new: Any, path: str) -> bool:
        """RESPONSE-UNION-MEMBER-ADDED: True (and the row recorded) only when `new` is
        `{oneOf|anyOf: [...]}` and nothing else, at a route's answer path, holding every old member
        unchanged and at least one new member. miServer's rule, unchanged."""
        if not (
            isinstance(old, dict) and isinstance(new, dict) and _RESPONSE_ANSWER_PATH.match(path)
        ):
            return False
        keys = [k for k in ("oneOf", "anyOf") if k in new]
        if len(keys) != 1 or set(new) != {keys[0]} or not isinstance(new[keys[0]], list):
            return False
        key = keys[0]
        if set(old) == {key} and isinstance(old[key], list):
            old_members = old[key]
        elif "oneOf" in old or "anyOf" in old:
            return False
        else:
            old_members = [old]
        new_keys = [_key(m) for m in new[key]]
        if len(set(new_keys)) != len(new_keys):
            return False  # F1: a value matching two equal members fails `oneOf`
        if any(_key(m) not in new_keys for m in old_members):
            return False
        if len(new[key]) <= len(old_members):
            return False
        old_keys = {_key(m) for m in old_members}
        added = [m for m in new[key] if _key(m) not in old_keys]
        if key == "oneOf" and not self._versions_disjoint(old_members, added):
            return False  # F1: `oneOf` rejects a value two members accept
        for i, member in enumerate(new[key]):
            if _key(member) not in old_keys:
                self.add(f"{path}.{key}[{i}]", RESPONSE_UNION_MEMBER_ADDED)
            self.follow(member)
        return True

    def _versions_disjoint(self, old_members: list[Any], added: list[Any]) -> bool:
        """F1 (miServer 049 review): under `oneOf` every added member must be a bare `$ref`,
        disjoint from every old member and from every other added member, so no value can match two
        members. Two members are disjoint when every pair of their branches has a discriminator
        key both declare (`schema_version` or `kind` const) whose consts differ. A branch that
        cannot be read, or a pair sharing no discriminator key, fails closed."""
        if not all(isinstance(m, dict) and set(m) == {"$ref"} for m in added):
            return False
        old_b = [self._branches(m, old=True) for m in old_members]
        new_b = [self._branches(m, old=False) for m in added]
        old_l = [b for b in old_b if b is not None]
        new_l = [b for b in new_b if b is not None]
        if len(old_l) != len(old_b) or len(new_l) != len(new_b):
            return False
        for i, mine in enumerate(new_l):
            others = old_l + new_l[i + 1 :]
            if not all(_disjoint(mine, other) for other in others):
                return False
        return True

    def _branches(self, member: Any, old: bool) -> list[dict[str, Any]] | None:
        """The discriminator consts of each branch `member` names: a branch that is itself a
        `oneOf`/`anyOf` contributes each of its branches. References are followed through local
        `$defs` and at most one `external` document (read through the resolver)."""
        defs: Any = self.old_defs if old else self.new_defs
        external: Any = self.old_external if old else self.new_external
        return self._walk_branches(member, defs, external, 0)

    def _walk_branches(
        self, node: Any, defs: Any, external: Any, depth: int
    ) -> list[dict[str, Any]] | None:
        """miServer 8be04fad's `_branches`, unchanged in effect."""
        if depth > 16 or not isinstance(node, dict):
            return None
        ref = node.get("$ref")
        if isinstance(ref, str):
            if ref.startswith("#/$defs/"):
                target = defs.get(ref[len("#/$defs/") :]) if isinstance(defs, dict) else None
                if target is None:
                    return None
                return self._walk_branches(target, defs, external, depth + 1)
            # Only a bare-path external `$ref` is resolved.
            row = None if "#" in ref or not isinstance(external, dict) else external.get(ref)
            if not (isinstance(row, dict) and self.resolve and isinstance(row.get("sha256"), str)):
                return None
            doc = self.resolve(ref, row["sha256"])
            if not isinstance(doc, dict):
                return None
            top = {k: v for k, v in doc.items() if k != "$defs"}
            return self._walk_branches(top, doc.get("$defs") or {}, {}, depth + 1)
        for key in ("oneOf", "anyOf"):
            if isinstance(node.get(key), list) and node[key]:
                out: list[dict[str, Any]] = []
                for sub in node[key]:
                    got = self._walk_branches(sub, defs, external, depth + 1)
                    if got is None:
                        return None
                    out.extend(got)
                return out
        props = node.get("properties")
        marks: dict[str, Any] = {}
        for name in DISCRIMINATORS:
            spec = props.get(name) if isinstance(props, dict) else None
            if isinstance(spec, dict) and "const" in spec:
                marks[name] = spec["const"]
        return [marks]

    def conditional_members(self, a: list[Any], b: list[Any], path: str) -> None:
        """ENH014-CLASSIFIER-GATING row 2 ("conditional form added"): an `allOf` that GAINS members. Each old member must be found in
        the new list by its `if` (then compared as usual), and each added member must be a condition on one
        discriminator value the old document never named (`{"if": {"properties": {P: {"const": V}}, "required":
        [P]}, "then": ...}`): it constrains only objects that could not have existed before. Anything else is
        unlisted (breaking)."""
        old_by_if = {_key(m.get("if")) if isinstance(m, dict) else _key(m): m for m in a}
        seen: set[str] = set()
        for i, member in enumerate(b):
            ident = _key(member.get("if")) if isinstance(member, dict) else _key(member)
            if ident in old_by_if and ident not in seen:
                seen.add(ident)
                self.schema(old_by_if[ident], member, f"{path}[{i}]")
                continue
            value = _discriminator(member)
            if value is None or value in self.old_strings:
                self.add(f"{path}[{i}]", UNLISTED)
            else:
                self.add(f"{path}[{i}]", CONDITIONAL_FORM_ADDED)
                self.follow(member)
        if len(seen) != len(old_by_if) or len(old_by_if) != len(a):
            self.add(path, UNLISTED)

    def result_members(self, a: list[Any], b: list[Any], path: str) -> None:
        """ENH016-APPROVAL-RESULT-UNION (D62): every old member must still be in the new union (found by its text;
        a definition it references that changed is still classified by `sweep`); each new member is "approval result
        member added". An old member missing is unlisted (breaking)."""
        new_keys = [_key(m) for m in b]
        for i, member in enumerate(a):
            if _key(member) not in new_keys:
                self.add(f"{path}[{i}]", UNLISTED)
        old_keys = {_key(m) for m in a}
        for i, member in enumerate(b):
            if _key(member) not in old_keys:
                # no `follow` here: the sweep already compares every definition old against new
                # (control D62follow survived with it; `test_a_new_members_definition_is_followed`)
                self.add(f"{path}[{i}]", APPROVAL_RESULT_MEMBER_ADDED)

    @staticmethod
    def _descend(key: str, a: Any, b: Any) -> bool:
        """Keys whose two values are compared as schemas of their own."""
        if key == "items":
            return True
        both = isinstance(a, dict) and isinstance(b, dict)
        return both and key in (OPEN_KEY, "if", "then", "else")

    def properties(
        self,
        a: dict[str, Any],
        b: dict[str, Any],
        new_required: set[str],
        path: str,
        open_before: bool = True,
    ) -> None:
        for name in sorted(set(a) | set(b)):
            sub = f"{path}.{name}"
            if name not in b:
                self.add(sub, "removed")
            elif name not in a:
                row = "new always-sent field" if name in new_required else "new optional field"
                self.add(sub, row)
                if open_before:
                    # Gap 1 (train CL): in an open object the key could already be sent with any
                    # value, so each set the new field's schema imposes is a narrowing.
                    self.narrowed(b[name], sub, set())
                self.follow(b[name])
            else:
                self.schema(a[name], b[name], sub)

    def narrowed(self, node: Any, path: str, seen: set[str]) -> None:
        """Rate every ``enum``, ``const`` and ``pattern`` in a new field's schema (train CL, gap 1),
        following references into definitions the old document lacks. A definition the old
        document holds was published already; an ``if`` is a condition and constrains nothing."""
        if isinstance(node, list):
            for i, item in enumerate(node):
                self.narrowed(item, f"{path}[{i}]", seen)
            return
        if not isinstance(node, dict):
            return
        for key in CONSTRAINTS:
            if key in node:
                self.add(f"{path}.{key}", _introduced(node))
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(DEFS_REF):
            name = ref[len(DEFS_REF) :]
            if name not in self.old_defs and name in self.new_defs and name not in seen:
                seen.add(name)
                self.narrowed(self.new_defs[name], f"$defs.{name}", seen)
        for key, sub in sorted(node.items()):
            if key in _NOT_NARROWING:
                continue
            if key == "properties" and isinstance(sub, dict):
                for prop, schema in sorted(sub.items()):
                    self.narrowed(schema, f"{path}.properties.{prop}", seen)
            elif isinstance(sub, dict | list):
                self.narrowed(sub, f"{path}.{key}", seen)

    def required(
        self,
        a: set[str],
        b: set[str],
        old_props: dict[str, Any],
        new_props: dict[str, Any],
        path: str,
    ) -> None:
        # A name new to ``properties`` is classified there; here only an existing field changes.
        for name in sorted(b - a):
            if name in old_props:
                self.add(f"{path}.required.{name}", "made required")
        for name in sorted(a - b):
            if name in new_props:
                self.add(f"{path}.required.{name}", "sometimes absent")

    # the document ----------------------------------------------------------------------------------

    def routes(self, old: dict[str, Any], new: dict[str, Any]) -> None:
        old_r, new_r = old.get("responses") or {}, new.get("responses") or {}
        old_x, new_x = old.get("excluded") or {}, new.get("excluded") or {}
        for key in sorted(set(old_r) | set(new_r) | set(old_x) | set(new_x)):
            was = "responses" if key in old_r else "excluded" if key in old_x else None
            now = "responses" if key in new_r else "excluded" if key in new_x else None
            if was and now and was != now:
                if (
                    was == "excluded"
                    and now == "responses"
                    and _gate_arrival(old_x[key], new_r[key])
                ):
                    # ENH014-D10-ROW3: the only JSON the route now answers is the gate's pending 202, and the body it
                    # sent before is still sent in the same media type, so a consumer that read it loses nothing.
                    self.add(f"responses.{key}", NEWLY_COVERED_WITH_GATE)
                    self.follow(new_r[key])
                else:
                    self.add(f"{now}.{key}", "moved between responses and excluded")
            elif was is None:
                self.add(f"{now}.{key}", "new route")
            elif now is None:
                self.add(f"{was}.{key}", "removed")
            elif now == "excluded":
                if old_x[key] != new_x[key]:
                    self.add(f"excluded.{key}", UNLISTED)
            else:
                self.statuses(old_r[key], new_r[key], f"responses.{key}")

    def statuses(self, a: dict[str, Any], b: dict[str, Any], path: str) -> None:
        for status in sorted(set(a) | set(b)):
            sub = f"{path}.{status}"
            if not status[:1].isdigit():
                # ``x-approval-action`` and any other annotation of the entry.
                if a.get(status) == b.get(status):
                    continue
                if (
                    status == APPROVAL_MARKER
                    and status not in a
                    and isinstance(b.get(status), str)
                    and "202" in b
                    and "202" not in a
                ):
                    # ENH014-CLASSIFIER-GATING row 1 ("newly gated"): the route became gated, and its pending 202 is
                    # new in the same change (rated "new status code" on its own). Its 2xx answers only grew.
                    self.add(sub, NEWLY_GATED)
                elif status == APPROVAL_MARKER and _marker_moved(
                    a, b, self.old_defs, self.new_defs, self.old_strings
                ):
                    self.add(sub, MARKER_MOVED_TO_NEW_ACTION)
                else:
                    self.add(sub, UNLISTED)
            elif status not in b:
                self.add(sub, "removed")
            elif status not in a:
                self.add(sub, "new status code")
                self.follow(b[status])
            else:
                self.schema(a[status], b[status], sub)

    def external(self, a: dict[str, Any], b: dict[str, Any]) -> None:
        """A referenced document removed is breaking; a new one is descriptive (its ``$ref`` site
        is classified where it appears); a moved file is unlisted. The same ``$id`` and file with a
        new sha256 is classified by comparing the two documents themselves: all additive is one
        ``vendored schema revised (additive)`` change; anything else is breaking, unless the document
        is one this repository produces, revised within its version (ENH016-DW-ANS1, ``_own_revision``):
        then one ``own schema revised within its version`` change. A document that cannot be read (no
        resolver, or no bytes with that sha256) fails closed."""
        for sid in sorted(set(a) | set(b)):
            path = f"external.{sid}"
            if sid not in b:
                self.add(path, "removed")
            elif sid not in a:
                self.add(path, "descriptive")
            elif a[sid] != b[sid]:
                if a[sid].get("file") != b[sid].get("file"):
                    self.add(f"{path}.file", UNLISTED)
                    continue
                old_doc = self.resolve(sid, a[sid]["sha256"]) if self.resolve else None
                new_doc = self.resolve(sid, b[sid]["sha256"]) if self.resolve else None
                if old_doc is None or new_doc is None:
                    self.add(f"{path}.sha256", UNLISTED)
                    continue
                inner = _Classify(old_doc, new_doc, None)
                inner.schema(_without_defs(old_doc), _without_defs(new_doc), path)
                inner.sweep()
                bad = [c for c in inner.changes if c.breaking]
                if not bad:
                    self.add(f"{path}.sha256", "vendored schema revised (additive)")
                elif _own_revision(sid, b[sid], old_doc, new_doc, self.own):
                    held = [*bad, *_tightenings(old_doc, new_doc, path)]
                    if not any(c.row in NOT_WITHIN_VERSION for c in held):
                        self.add(f"{path}.sha256", OWN_SCHEMA_REVISED)
                    else:
                        self.changes.extend(held)
                else:
                    self.changes.extend(bad)

    def errors(self, a: dict[str, Any], b: dict[str, Any]) -> None:
        for name in sorted(set(a) | set(b)):
            if name not in b:
                self.add(f"errors.{name}", "removed")
            elif name not in a:
                self.add(f"errors.{name}", UNLISTED)
            else:
                self.schema(a[name], b[name], f"errors.{name}")

    def sweep(self) -> None:
        """Compare every definition both sides hold that no path above reached."""
        for name in sorted(set(self.old_defs) & set(self.new_defs)):
            self.definition(name)

    def top(self, old: dict[str, Any], new: dict[str, Any]) -> None:
        self.routes(old, new)
        for key in sorted(set(old) | set(new)):
            if key in ("responses", "excluded", "$defs", *_DERIVED_TOP):
                continue
            a, b = old.get(key), new.get(key)
            if a == b:
                if key == "errors":
                    self.follow(b)
            elif key in _DESCRIPTIVE:
                self.add(key, "descriptive")
            elif key == "external" and isinstance(a, dict) and isinstance(b, dict):
                self.external(a, b)
            elif key == "errors" and isinstance(a, dict) and isinstance(b, dict):
                self.errors(a, b)
            else:
                self.add(key, UNLISTED)
        self.sweep()
        for name in sorted(set(self.new_defs) - set(self.old_defs)):
            self.add(f"$defs.{name}", "descriptive")
        for name in sorted(set(self.old_defs) - set(self.new_defs)):
            if not any(c.path == f"$defs.{name}" for c in self.changes):
                self.add(f"$defs.{name}", "removed")


#: Keys ``narrowed`` does not descend into: the reference (followed), a condition (``if``,
#: ``not``), example data, and keys that hold no schema.
_NOT_NARROWING = ("$ref", "if", "not", "default", "examples", *CONSTRAINTS, *_DESCRIPTIVE)


def _gate_arrival(was: Any, now: Any) -> bool:
    """ENH014-D10-ROW3: does an `excluded` row's move into `responses` arrive with its gate, and only with it?

    `now` must carry the `x-approval-action` marker (a string) and a JSON `202`, and no other JSON status: a typed body
    for an answer the route already sent would be a retyping, not a gate. The media type `was` named must still be
    answered (a key of `now`'s `x-variants`), so the answer every old caller read is unchanged."""
    if not isinstance(was, dict) or not isinstance(now, dict):
        return False
    if not isinstance(now.get(APPROVAL_MARKER), str):
        return False
    if {k for k in now if k[:1].isdigit()} != {"202"}:
        return False
    media = was.get("media_type")
    variants = now.get("x-variants")
    return isinstance(media, str) and isinstance(variants, dict) and media in variants


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def _discriminator(member: Any) -> str | None:
    """`V` when `member` is `{"if": {"properties": {P: {"const": V}}, "required": [P]}, "then": {...}}` with a
    string `V`; else None."""
    if not isinstance(member, dict) or set(member) != {"if", "then"}:
        return None
    cond = member["if"]
    if not isinstance(cond, dict) or set(cond) != {"properties", "required"}:
        return None
    props, req = cond["properties"], cond["required"]
    if not isinstance(props, dict) or len(props) != 1 or req != list(props):
        return None
    (only,) = props.values()
    if not isinstance(only, dict) or set(only) != {"const"} or not isinstance(only["const"], str):
        return None
    return only["const"]


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _action_results(defs: dict[str, Any]) -> dict[str, dict[str, set[str]]]:
    """Per definition, per approval action: the members (by text) of the stored-result union of that action's
    conditional form (`allOf[i] = {"if": <action const>, "then": {"properties": {"result": {"anyOf": [...]}}}}`).
    """
    out: dict[str, dict[str, set[str]]] = {}
    for name, node in defs.items():
        members = node.get("allOf") if isinstance(node, dict) else None
        if not isinstance(members, list):
            continue
        for member in members:
            action = _discriminator(member)
            if action is None:
                continue
            result = ((member["then"] or {}).get("properties") or {}).get("result")
            union = result.get("anyOf") if isinstance(result, dict) else None
            if isinstance(union, list):
                out.setdefault(name, {})[action] = {_key(m) for m in union}
    return out


def _route_history_members(entry: dict[str, Any], defs: dict[str, Any]) -> set[str]:
    """The history-form references (`#/$defs/<N>__history`, by text) of every definition N the route's answers reach."""
    reached: set[str] = set()
    pending = [n for status, ans in entry.items() if status[:1].isdigit() for n in refs(ans)]
    while pending:
        name = pending.pop()
        if name in reached or name not in defs:
            continue
        reached.add(name)
        pending.extend(refs(defs[name]))
    return {_key({"$ref": f"{DEFS_REF}{n}__history"}) for n in reached}


def _marker_moved(
    a: dict[str, Any],
    b: dict[str, Any],
    old_defs: dict[str, Any],
    new_defs: dict[str, Any],
    old_strings: set[str],
) -> bool:
    """APPROVAL-MARKER-MOVED-TO-NEW-ACTION (see `ADDITIVE_ROWS`): the route's marker moved from X to a NEW action Y
    that takes over every result member X's form held for this route, while X keeps them."""
    x, y = a.get(APPROVAL_MARKER), b.get(APPROVAL_MARKER)
    if not isinstance(x, str) or not isinstance(y, str) or x == y or y in old_strings:
        return False
    route = _route_history_members(a, old_defs)
    new_forms = _action_results(new_defs)
    found = False
    for name, forms in _action_results(old_defs).items():
        held = route & forms.get(x, set())
        if not held:
            continue
        now = new_forms.get(name, {})
        if not held <= now.get(x, set()) or not held <= now.get(y, set()):
            return False
        found = True
    return found


def _introduced(node: dict[str, Any]) -> str:
    """The row for a constraint ``node`` newly carries: additive only when it declares it the
    producer's code set."""
    declared = node.get(CODE_SET)
    return CODE_SET_INTRODUCED if isinstance(declared, str) and declared else INTRODUCED


def _role_set(node: dict[str, Any]) -> bool:
    """ROLE-SET-WIDENING: ``node`` is a producer-declared role code set (both markers, the code set named)."""
    declared = node.get(CODE_SET)
    return isinstance(declared, str) and bool(declared) and node.get(ROLE_CODE_SET) is True


def code_set_problems(doc: Any, registry: dict[str, dict[str, Any]]) -> list[str]:
    """What is unproven about ``doc``'s ``x-code-set`` declarations against ``registry`` (train
    CL): name -> the one constraint the producer's code proves, ``{"enum": [...]}``,
    ``{"const": v}`` or ``{"pattern": p}``. Empty when every declaration names an entry and
    carries exactly its constraint (an ``enum`` compared as a set), and every entry is named. The
    writer refuses a body with problems; the evidence test runs this on the committed file with the
    registry read from its authorities live."""
    out: list[str] = []
    named: set[str] = set()

    def visit(node: Any, path: str) -> None:
        if isinstance(node, list):
            for i, item in enumerate(node):
                visit(item, f"{path}[{i}]")
            return
        if not isinstance(node, dict):
            return
        if ROLE_CODE_SET in node and (CODE_SET not in node or node[ROLE_CODE_SET] is not True):
            out.append(f"{path}: {ROLE_CODE_SET} is valid only as true beside {CODE_SET}")
        if CODE_SET in node:
            name = node[CODE_SET]
            held = [k for k in CONSTRAINTS if k in node]
            if not isinstance(name, str) or not name:
                out.append(f"{path}: {CODE_SET} {name!r} is not a registry name")
            elif name not in registry:
                out.append(
                    f"{path}: {CODE_SET} {name!r} names no registry entry (answers_code_sets)"
                )
            elif len(held) != 1:
                named.add(name)
                listed = ", ".join(CONSTRAINTS)
                out.append(f"{path}: {CODE_SET} {name!r} needs exactly one of {listed}, has {held}")
            else:
                named.add(name)
                key = held[0]
                proven = registry[name]
                if (node.get(ROLE_CODE_SET) is True) != (proven.get(ROLE_CODE_SET) is True):
                    # ROLE-SET-WIDENING: the role marker is the registry's, never typed in by hand.
                    out.append(f"{path}: {ROLE_CODE_SET} differs from registry entry {name!r}")
                if set(proven) - {ROLE_CODE_SET} != {key}:
                    out.append(
                        f"{path}: carries {key}, its registry entry {name!r} "
                        f"proves {sorted(proven)}"
                    )
                elif key == "enum":
                    have = node["enum"]
                    if not isinstance(have, list) or {_canonical(v) for v in have} != {
                        _canonical(v) for v in proven["enum"]
                    }:
                        out.append(
                            f"{path}.enum: {have!r} is not the code's set "
                            f"{sorted(proven['enum'])!r} ({name})"
                        )
                elif node[key] != proven[key]:
                    out.append(
                        f"{path}.{key}: {node[key]!r} is not the code's {proven[key]!r} ({name})"
                    )
        for key, sub in sorted(node.items()):
            visit(sub, f"{path}.{key}" if path else key)

    visit(doc, "")
    for name in sorted(set(registry) - named):
        out.append(f"registry entry {name!r} is declared by no node of the document")
    return out


def _own_revision(
    sid: str, entry: dict[str, Any], old_doc: Any, new_doc: Any, own: frozenset[str]
) -> bool:
    """ENH016-DW-ANS1's conditions on one ``external`` entry whose bytes changed: the writer proved
    ``sid`` is its own (byte-sync and added-within-v1 hold now), the file is in this repository's
    ``docs/schemas/`` under the name the ``$id`` publishes, and both documents state that same
    ``$id`` (a changed ``$id`` is another key of ``external``: removed plus new, breaking)."""
    if sid not in own or not isinstance(old_doc, dict) or not isinstance(new_doc, dict):
        return False
    return (
        entry.get("file") == "docs/schemas/" + sid.rsplit("/", 1)[-1]
        and old_doc.get("$id") == sid
        and new_doc.get("$id") == sid
    )


def _tightenings(old_doc: dict[str, Any], new_doc: dict[str, Any], path: str) -> list[Change]:
    """ENH016-DW-ANS1 tightening: the narrowings of EXISTING nodes an own revision never absorbs (the last three rows
    of ``NOT_WITHIN_VERSION``). Walks the two documents in step (the root, then each definition both hold), through
    the properties both hold, ``items``, the conditional keys and the members of equal-length ``allOf``/``anyOf``/
    ``oneOf`` lists: an ``enum`` (or ``const``) that lost a value, a narrowing key of ``_TIGHTENING_KEYS`` added or
    changed, and an object closed (``additionalProperties: false`` where it was open). A field new in the revision is
    not walked: a document written before it does not hold it."""
    out: list[Change] = []

    def walk(a: Any, b: Any, at: str) -> None:
        if isinstance(a, list) and isinstance(b, list):
            if len(a) == len(b):
                for i, (x, y) in enumerate(zip(a, b, strict=True)):
                    walk(x, y, f"{at}[{i}]")
            return
        if not isinstance(a, dict) or not isinstance(b, dict) or a == b:
            return
        if "enum" in a and "enum" in b:
            if {_canonical(v) for v in a["enum"]} - {_canonical(v) for v in b["enum"]}:
                out.append(Change(f"{at}.enum", "enum value removed"))
        elif "const" in a and "const" in b and a["const"] != b["const"]:
            out.append(Change(f"{at}.const", "enum value removed"))
        elif (
            "const" in a
            and "enum" in b
            and _canonical(a["const"]) not in {_canonical(v) for v in b["enum"]}
        ):
            out.append(Change(f"{at}.enum", "enum value removed"))
        for key in _TIGHTENING_KEYS:
            if key in b and a.get(key) != b[key]:
                out.append(Change(f"{at}.{key}", "constraint added"))
        if b.get(OPEN_KEY) is False and a.get(OPEN_KEY) is not False:
            out.append(Change(f"{at}.{OPEN_KEY}", "closed"))
        old_props, new_props = a.get("properties") or {}, b.get("properties") or {}
        for name in sorted(set(old_props) & set(new_props)):
            walk(old_props[name], new_props[name], f"{at}.properties.{name}")
        for key in ("items", "if", "then", "else", "allOf", "anyOf", "oneOf"):
            if key in a and key in b:
                walk(a[key], b[key], f"{at}.{key}")
        if isinstance(a.get(OPEN_KEY), dict) and isinstance(b.get(OPEN_KEY), dict):
            walk(a[OPEN_KEY], b[OPEN_KEY], f"{at}.{OPEN_KEY}")

    walk(_without_defs(old_doc), _without_defs(new_doc), path)
    old_defs, new_defs = old_doc.get("$defs") or {}, new_doc.get("$defs") or {}
    for name in sorted(set(old_defs) & set(new_defs)):
        walk(old_defs[name], new_defs[name], f"$defs.{name}")
    return out


def _without_defs(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k != "$defs"}


#: RESPONSE-UNION-MEMBER-ADDED (049 review F1): the consts that tell two `oneOf` branches apart.
DISCRIMINATORS = ("schema_version", "kind")


def _disjoint(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    """Every pair of branches across `a` and `b` declares a discriminator key both carry, with
    different consts."""
    return all(any(k in y and x[k] != y[k] for k in x) for x in a for y in b)


def classify(
    old: dict[str, Any],
    new: dict[str, Any],
    resolve: Resolver | None = None,
    own: frozenset[str] = frozenset(),
) -> list[Change]:
    """Every difference between two contract documents, each mapped onto a row of the table. A
    difference no row names is ``unlisted change``, which is breaking (fail closed). A rename is a
    removal plus an addition. ``resolve`` reads a referenced document by ``$id`` and sha256, for an
    ``external`` entry whose bytes changed. ``own`` holds the ``$id``s of the published schemas the
    caller's repository produces and has just proven (ENH016-DW-ANS1); empty, the row never fires.
    """
    run = _Classify(old, new, resolve, own)
    run.top(old, new)
    return run.changes


def breaking(changes: list[Change]) -> list[Change]:
    """The breaking subset of ``changes``."""
    return [c for c in changes if c.breaking]


def git_resolver(root: Any, files: dict[str, str]) -> Resolver:
    """A ``Resolver`` over a git checkout: ``files`` maps each ``$id`` to its path under ``root``;
    the bytes are looked for in the working tree, then in every commit that touched the file, by
    sha256. It runs the ``git`` command (standard library only)."""
    import subprocess
    from pathlib import Path

    def resolve(sid: str, sha: str) -> dict[str, Any] | None:
        rel = files.get(sid)
        if rel is None:
            return None
        here = Path(root) / rel
        if here.is_file():
            raw = here.read_bytes()
            if hashlib.sha256(raw).hexdigest() == sha:
                found: dict[str, Any] = json.loads(raw)
                return found
        try:
            revs = subprocess.run(  # noqa: S603
                ["git", "rev-list", "--all", "--", rel],  # noqa: S607
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            ).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return None
        for rev in revs:
            shown = subprocess.run(  # noqa: S603
                ["git", "show", f"{rev}:{rel}"],  # noqa: S607
                cwd=root,
                capture_output=True,
                timeout=60,
            )
            if shown.returncode == 0 and hashlib.sha256(shown.stdout).hexdigest() == sha:
                parsed: dict[str, Any] = json.loads(shown.stdout)
                return parsed
        return None

    return resolve
