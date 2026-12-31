"""J-Lens concept pairs: the latent rule (feature 026, FR-026.22; FTID I11; PD-026-13).

A concept pair is two texts that differ in the concept they express: the seed expresses concept
``a`` with answer ``a``, its counterpart concept ``b`` with answer ``b``. A *latent* set holds only
pairs whose texts never state their own concept or answer outright, so a lens readout of the
concept cannot be a copy of a token already in the prompt.

:func:`latent_drop` decides one row: its text against its own concept and its own answer,
case-insensitively, on word boundaries (``"Paris"`` is found in ``"in paris."`` but not in
``"Parisian"``). ``minimal_pair_join@1.1.0`` applies it to both rows of each verified pair and drops
BOTH rows when either is caught, with the code of the first rule that caught one
(``concept_in_prompt`` before ``answer_in_prompt``, seed before counterpart). Pure: no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

CONCEPT_IN_PROMPT = "concept_in_prompt"
ANSWER_IN_PROMPT = "answer_in_prompt"
LATENT_CODES: tuple[str, ...] = (CONCEPT_IN_PROMPT, ANSWER_IN_PROMPT)


def states(text: str | None, needle: str | None) -> bool:
    """Whether ``text`` holds ``needle`` as a whole word or phrase, ignoring case. An empty or
    missing needle is never found (nothing to state)."""
    if not text or needle is None or not str(needle).strip():
        return False
    pattern = r"(?<!\w)" + re.escape(str(needle).strip()) + r"(?!\w)"
    return re.search(pattern, str(text), flags=re.IGNORECASE) is not None


def latent_drop(text: str | None, concept: str | None, answer: str | None) -> str | None:
    """The drop code for one row, or ``None`` when its text states neither."""
    if states(text, concept):
        return CONCEPT_IN_PROMPT
    if states(text, answer):
        return ANSWER_IN_PROMPT
    return None


def pair_drop(rows: Sequence[tuple[str | None, str | None, str | None]]) -> str | None:
    """The drop code for a pair, given each row's ``(text, concept, answer)``: the first row that
    is caught decides, so both rows go with one reason."""
    for text, concept, answer in rows:
        code = latent_drop(text, concept, answer)
        if code is not None:
            return code
    return None
