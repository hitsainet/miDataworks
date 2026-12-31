"""Fitting-corpus fixtures for feature 026 (FTID I-Q1).

Three shapes, so a rule that only works for one column name cannot pass: ``corpus_text`` (the text
in ``text``), ``corpus_body`` (the text in ``body``, the consumer's "first column" fallback) and
``wikitext_like`` (headings, blank rows, whitespace-edged rows, rows shorter and longer than a
band, and a null). Every row's content differs, so row keys never collide by construction.
"""

from __future__ import annotations

import pyarrow as pa

from tests.fixtures.humor_pool import with_system_columns

PLAIN = [
    "The river rose overnight and the ferry did not run.",
    "  A sentence with spaces at both ends.   ",
    "Short.",
    "x" * 40 + "   " + "y" * 40,  # a cut at 41..43 lands inside whitespace
    "Line one\nline two\n",
]

WIKITEXT = [
    " = Valkyria Chronicles III = \n",
    "",
    " \n",
    " Senjō no Valkyria 3 : Unrecorded Chronicles is a tactical role @-@ playing video game . \n",
    " = = Gameplay = = \n",
    "\t" + "word " * 60 + "\n",
    "ok",
    None,
]


def corpus_text(texts: list[str | None] | None = None) -> pa.Table:
    rows = [{"text": t, "note": f"n{i}"} for i, t in enumerate(texts or PLAIN)]
    return with_system_columns(rows, content=("text",))


def corpus_body(texts: list[str | None] | None = None) -> pa.Table:
    rows = [{"body": t, "note": f"n{i}"} for i, t in enumerate(texts or PLAIN)]
    return with_system_columns(rows, content=("body",))


def wikitext_like() -> pa.Table:
    return corpus_text(WIKITEXT)


TEXT_ROLES = {"text": "content", "note": "metadata"}
BODY_ROLES = {"body": "content", "note": "metadata"}
