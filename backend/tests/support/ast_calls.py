"""Count calls of one function at its callers, by AST, resolved through each file's imports
(FTID 026 I-Q3: never ``inspect.getsource``; suite memories ``source-scrape-guards-fail-open``,
``mutation-survivors-cluster-on-callers``).

``calls(target)`` answers ``{(caller_file, enclosing_function): [first positional/keyword
literal args ...]}`` for every call whose callee resolves to ``target`` (``"pkg.module.func"``,
relative to ``src``): ``from X import f [as g]`` then ``g(...)``, or ``from X import mod`` /
``from . import mod`` then ``mod.f(...)``. A bare name that was not imported from the target's
module is not counted, so a same-named local function cannot stand in for the real one.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2] / "src"


def _module_of(path: Path) -> str:
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def _resolve(level: int, name: str | None, here: str, is_pkg: bool) -> str:
    if level == 0:
        return (name or "").removeprefix("src.")
    parts = here.split(".")
    base = parts if is_pkg else parts[:-1]
    base = base[: len(base) - (level - 1)] if level > 1 else base
    return ".".join([*base, *(name.split(".") if name else [])])


def _literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except ValueError:
        return None


def calls(target: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    module, _, func = target.rpartition(".")
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for path in sorted(SRC.rglob("*.py")):
        here = _module_of(path)
        is_pkg = path.name == "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                origin = _resolve(node.level, node.module, here, is_pkg)
                for alias in node.names:
                    names[alias.asname or alias.name] = f"{origin}.{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    names[alias.asname or alias.name] = alias.name.removeprefix("src.")

        def visit(
            node: ast.AST, scope: str, names: dict[str, str] = names, path: Path = path
        ) -> None:
            for child in ast.iter_child_nodes(node):
                inner = scope
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
                if isinstance(child, ast.Call):
                    f = child.func
                    qualified = None
                    if isinstance(f, ast.Name):
                        qualified = names.get(f.id)
                    elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                        mod = names.get(f.value.id)
                        qualified = f"{mod}.{f.attr}" if mod else None
                    if qualified == f"{module}.{func}":
                        args = {
                            **{i: _literal(a) for i, a in enumerate(child.args)},
                            **{k.arg: _literal(k.value) for k in child.keywords if k.arg},
                        }
                        key = (str(path.relative_to(SRC)), inner)
                        out.setdefault(key, []).append(args)
                visit(child, inner)

        visit(tree, "<module>")
    return out
