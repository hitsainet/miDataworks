"""The exact-identity judge rule is gone (027 FR-027.7; ENH-018 F03).

``judge_conflicts`` compared (model, steering) and let two revisions differ; it is replaced by
``rules.judge_family_conflicts`` at every call site. The scan reads the parsed source (names and
attributes, not comment text), so a call through any alias or module path is caught.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
REMOVED = {"judge_conflicts"}


def _uses(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        name = None
        if isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            name = node.name
        elif isinstance(node, ast.alias):
            name = node.name
        if name in REMOVED:
            out.append(f"{path.relative_to(SRC)}:{getattr(node, 'lineno', '?')}")
    return out


def test_no_code_uses_the_identity_rule() -> None:
    found = [hit for path in sorted(SRC.rglob("*.py")) for hit in _uses(path)]
    assert found == []


def test_the_family_rule_is_what_the_rules_module_offers() -> None:
    from src.services.generation import rules

    assert not hasattr(rules, "judge_conflicts")
    assert callable(rules.judge_family_conflicts)
