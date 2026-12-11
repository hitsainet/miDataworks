"""A version's logical digest keeps its bytes (026p2 review, control R-ID1).

Overlap reports and decontaminate@1.1.0 pins store this digest; a different formula would read every
stored pin as stale. The review moved the hashing into ``identity.split_digests_digest``; this pins the
bytes the original ``contamination_service.version_logical_digest`` wrote."""

from __future__ import annotations

import hashlib

from src.services.identity import split_digests_digest


def test_the_digest_is_sha256_over_name_colon_digest_lines_in_order() -> None:
    expected = hashlib.sha256(b"fit:aaa\nother:bbb\n").hexdigest()
    assert split_digests_digest([("fit", "aaa"), ("other", "bbb")]) == expected
    assert split_digests_digest([("other", "bbb"), ("fit", "aaa")]) != expected
    assert split_digests_digest([]) == hashlib.sha256(b"").hexdigest()
