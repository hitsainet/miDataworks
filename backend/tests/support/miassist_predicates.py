"""Run one of miAssist's predicates over an answer miDataworks really stored (train D4).

miAssist decides what its playbooks show from miDataworks' records (``needs_hub_credential`` waits
for a Hub token on a refused publish). This module runs THAT function, as committed on miAssist's
``origin/main``, over a record, in another interpreter (``python -I``): its source is read with
``git show``, the one ``def`` is compiled by itself with the standard-library names it uses, and
nothing of miAssist is imported into this process (``CLAUDE.md``: interoperation goes through
records and contracts, never one app importing another's code). A function that is not found is
an error, never a silent ``False``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ACTIONS = "src/miassist/playbooks/dataset/actions.py"
REF = "origin/main"

_RUNNER = r"""
import ast, json, sys
from collections.abc import Mapping
from typing import Any
source, name, record = sys.argv[1], sys.argv[2], json.loads(sys.stdin.read())
tree = ast.parse(source)
found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
if len(found) != 1:
    print(json.dumps({"error": f"{name} defined {len(found)} times"}))
    sys.exit(3)
module = ast.Module(body=found, type_ignores=[])
scope = {"Mapping": Mapping, "Any": Any}
exec(compile(module, "miassist:" + name, "exec"), scope)
print(json.dumps({"answer": scope[name](record)}))
"""


def run(repo: Path, name: str, record: Any) -> Any:
    """``name(record)`` as miAssist's ``origin/main`` defines it in ``ACTIONS``."""
    source = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "show", f"{REF}:{ACTIONS}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", _RUNNER, source, name],
        input=json.dumps(record),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        raise AssertionError(f"miAssist's {name} did not run: {done.stdout}{done.stderr}")
    return json.loads(done.stdout)["answer"]
