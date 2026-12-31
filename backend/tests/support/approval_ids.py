"""Well-formed approval ids for fixtures (train CL).

Answer contract revision 4 publishes the approval id's ``pattern`` (``^apr_[0-9a-f]{24}$``, what
``approval_service.new_approval_id`` mints), and the strict answer checks hold every fixture answer
to it, so a hand-made ``apr_1`` is refused. ``approval_id(seed)`` is a stable, well-formed id.
"""

from __future__ import annotations

import hashlib


def approval_id(seed: int | str = 1) -> str:
    """``apr_`` and 24 lower-case hex digits: ``seed`` itself for a number, its digest for text."""
    if isinstance(seed, int):
        return f"apr_{seed:024x}"
    return "apr_" + hashlib.sha256(seed.encode()).hexdigest()[:24]
