"""A miWorkbench watchlist document, validated before it is read (feature 026, FR-026.25, .30;
PD-026-5; FTASKS 15.1, 15.2).

The document's format is miWorkbench's ``mistudio.jspace-watchlist/v1``
(``WatchlistDocument`` in ``docs/schemas/jspace-contracts-v1.json``), vendored byte-identical at
``schemas/data/jspace-contracts-v1.json`` and pinned by
``tests/unit/contract/test_jspace_contracts_vendored.py``. :func:`validate` checks a document
against it (with the file's own ``$defs`` resolved) and refuses ``jlens_watchlist_invalid`` before
anything reads ``name``, ``scoring_definition`` or ``concepts[].token``.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from ...core.errors import AppError

VENDORED = Path(__file__).resolve().parents[2] / "schemas" / "data" / "jspace-contracts-v1.json"
KIND = "mistudio.jspace-watchlist/v1"


@lru_cache(maxsize=1)
def _validator() -> Any:
    import jsonschema

    contracts = json.loads(VENDORED.read_text(encoding="utf-8"))
    schema = {"$defs": contracts["$defs"], "$ref": "#/$defs/WatchlistDocument"}
    return jsonschema.Draft202012Validator(schema)


def validate(document: Any) -> dict[str, Any]:
    """The document, or ``jlens_watchlist_invalid`` (422) naming at most five problems."""
    if not isinstance(document, dict):
        problems = ["the watchlist document is not an object"]
    else:
        problems = [
            f"{'/'.join(str(p) for p in e.absolute_path) or '(document)'}: {e.message}"
            for e in sorted(_validator().iter_errors(document), key=lambda e: list(e.path))
        ]
        if not problems and document.get("kind", KIND) != KIND:
            problems = [f"kind: {document.get('kind')!r} is not {KIND!r}"]
    if problems:
        raise AppError(
            f"The watchlist document is not a valid {KIND}.",
            code="jlens_watchlist_invalid",
            status_code=422,
            details={"problems": problems[:5]},
        )
    return dict(document)


def tokens(document: dict[str, Any]) -> list[str]:
    """``concepts[].token`` of a validated document, in order (a concept without one is skipped;
    the control vocabulary's own checks refuse an empty or repeated result)."""
    out: list[str] = []
    for concept in document.get("concepts") or []:
        token = concept.get("token") if isinstance(concept, dict) else None
        if isinstance(token, str):
            out.append(token)
    return out
