"""Features' preflight checks, registered by import (FR-005.54).

Each feature appends one import line here; the imported module calls
``label_run_preflight.register(check)``. Feature 007 registers ``JUDGE_IS_GENERATOR``
(``services/generation/independence.py``); its reachability test asserts it is present in
``PREFLIGHT_CHECKS``.
"""

from __future__ import annotations

#: The modules imported for their registrations, in order (read by the reachability test).
REGISTRATION_MODULES: tuple[str, ...] = (
    # feature 007: JUDGE_IS_GENERATOR over versions holding generated rows (T-35)
    "src.services.generation.independence",
    # ENH-011 DW-2: a marked version's rows never go to an external endpoint (409, every run kind)
    "src.services.endpoint_preflight",
    # feature 026 (FR-026.33): judge_is_subject / judge_is_labeler / judge_not_reported, WARN only
    "src.services.jlens.independence",
)

for _module in REGISTRATION_MODULES:
    __import__(_module)
