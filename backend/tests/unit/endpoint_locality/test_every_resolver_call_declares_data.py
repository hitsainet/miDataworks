"""ENH-011 DW-2 (2.3; AC-2): no caller can resolve an endpoint without declaring what it sends.

The resolver's entry points take ``data=`` as a REQUIRED keyword, so a call without it raises
``TypeError`` when it runs. A call that never runs in a test would not, so this walks
``backend/src`` and requires the keyword on every call of the three entry points:

- ``resolve(...)`` and ``resolve_async(...)`` from ``services/endpoint_resolver`` (by name, or as
  ``endpoint_resolver.resolve``);
- the operator port's ``resolver().resolve(...)`` (``operators/endpoint_port``).

It must find at least the call sites ENH-011's validation named (20, 2026-11-26), so a walk that
matches nothing, because the files moved or the names changed, fails instead of passing empty.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"
#: Where the entry points are defined; their own definitions are not calls.
DEFINED_IN = {"services/endpoint_resolver.py"}
#: Modules whose ``resolve`` is another function entirely (validators, label columns, ...).
RESOLVER_IMPORT = ("endpoint_resolver",)


def _imports_resolver_names(tree: ast.Module) -> set[str]:
    """Names bound to the resolver's ``resolve``/``resolve_async`` in this module (anywhere)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.endswith(RESOLVER_IMPORT)
        ):
            for alias in node.names:
                if alias.name in ("resolve", "resolve_async"):
                    names.add(alias.asname or alias.name)
    return names


def _is_port_call(func: ast.expr) -> bool:
    """``<anything>.resolver().resolve`` (the operator port)."""
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "resolve"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Attribute | ast.Name)
        and getattr(func.value.func, "attr", getattr(func.value.func, "id", None)) == "resolver"
    )


def _resolver_calls() -> list[tuple[str, int, ast.Call]]:
    found: list[tuple[str, int, ast.Call]] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in DEFINED_IN:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        local = _imports_resolver_names(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in local:
                found.append((rel, node.lineno, node))
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in ("resolve", "resolve_async")
                and isinstance(func.value, ast.Name)
                and func.value.id == "endpoint_resolver"
            ):
                found.append((rel, node.lineno, node))
            elif _is_port_call(func):
                found.append((rel, node.lineno, node))
    return found


def test_every_resolver_call_passes_data() -> None:
    calls = _resolver_calls()
    assert len(calls) >= 20, (
        f"found {len(calls)} resolver calls; ENH-011's validation named at least 20, so the walk "
        "no longer sees them (moved files or renamed entry points)"
    )
    missing = [
        f"{rel}:{line}"
        for rel, line, call in calls
        if not any(k.arg == "data" for k in call.keywords)
    ]
    assert missing == [], f"resolver calls without data=: {missing}"


def test_the_walk_sees_the_named_call_sites() -> None:
    """The walk reaches each module the validation named (one line each would be brittle)."""
    modules = {rel for rel, _, _ in _resolver_calls()}
    for expected in (
        "services/label_run_service.py",
        "services/label_run_engine.py",
        "api/v1/endpoints/labeling.py",
        "workers/label_run_tasks.py",
        "services/generation/run_service.py",
        "services/generation/run_engine.py",
        "services/curation/profile_service.py",
        "services/generation/diversity_service.py",
        "operators/executor.py",
        "operators/context.py",
        "api/v1/endpoints/operators.py",
        "services/labeling_ports.py",
    ):
        assert expected in modules, expected


def test_the_entry_points_require_the_keyword() -> None:
    """The keyword is REQUIRED (keyword-only, no default) on all three entry points."""
    import inspect

    from src.operators.endpoint_port import EndpointResolver, UnconfiguredResolver
    from src.services import endpoint_resolver
    from src.services.labeling_ports import PortResolver

    for fn in (
        endpoint_resolver.resolve,
        endpoint_resolver.resolve_async,
        EndpointResolver.resolve,
        UnconfiguredResolver.resolve,
        PortResolver.resolve,
    ):
        param = inspect.signature(fn).parameters["data"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY, fn
        assert param.default is inspect.Parameter.empty, fn
