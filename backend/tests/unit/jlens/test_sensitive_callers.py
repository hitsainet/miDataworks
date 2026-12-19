"""``refuse_sensitive_fit_corpus`` at its five points (feature 026, FR-026.13; FTID I8;
FTASKS 6.4). Each caller is pinned by AST: file, enclosing function, call count and the ``when``
it names. Controls: M-10 (the publish-time call removed → red), M-31 (the send-route call removed
→ red, from 9.4).
"""

from __future__ import annotations

from tests.support.ast_calls import calls

TARGET = "services.jlens.sensitive.refuse_sensitive_fit_corpus"

#: (file, function) -> the ``when`` of each call there
EXPECTED = {
    ("services/jlens/declaration.py", "check_request"): ["<when>"],
    ("services/publishing/publish_job.py", "run_publish"): ["publish"],
    ("services/exports/export_service.py", "request_export"): ["export"],
    # the send route's service (FTASKS 9.4; control M-31)
    ("services/jlens/sets.py", "send"): ["send"],
}


def _when(args: dict) -> object:
    return args.get(1, args.get("when"))


def test_every_point_calls_it_once_naming_itself() -> None:
    found = calls(TARGET)
    got = {
        key: ["<when>" if _when(a) is None else _when(a) for a in arglist]
        for key, arglist in found.items()
    }
    assert got == EXPECTED


def test_request_build_and_finalize_reach_check_request_once() -> None:
    found = calls("services.jlens.declaration.check_request")
    assert {k: [a.get("when", "request_build") for a in v] for k, v in found.items()} == {
        ("services/version_build_service.py", "check_jlens_declaration.check"): ["request_build"],
        # the finalize point (FTID I6): re-checked over a lineage that may have turned sensitive
        ("services/jlens/finalize.py", "check"): ["finalize"],
    }
    # request_build -> check_jlens_declaration is a same-module call: its removal is caught by
    # tests/integration/jlens/test_declaration_request_build.py (control M-DECL).
