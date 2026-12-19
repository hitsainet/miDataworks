"""The publish job records the check that refused it, by that check's own code (train D-3 item 1).

M-2 finding (miAssist's builder, 2026-11-28, ``train_m2_2026-11-28.md`` §6.1): ``run_publish``
named any refused check without its own evidence code ``token_cannot_write``, so a refusal by
another check read as a token problem, and miAssist had to require C-2 as well. Also fixed here,
in the same lines: the refusal's ``message`` came from the FIRST blocking check, which on a public
push can be an amber one (C-1, C-5) while the code named a refused one.

The job runs for real here (``run_publish``, its gate and its record), on a stub session, with the
check inputs built by the unit tests' own builder and the REAL ``evaluate_checks``; only
``assemble`` (the database reads) is replaced.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, get_args

import pytest

from src.models.publish import Publish, PublishBuild
from src.models.version import Version
from src.services.publishing import checks, publish_job
from src.services.publishing.checks import (
    CarriedCodeRuleFacts,
    CheckOutcome,
    Outcome,
    SourceLicence,
    TokenScope,
    evaluate_checks,
)
from src.services.publishing.hub_plan import RepoState
from src.services.publishing.licence_table import LicenceClass
from tests.unit.publishing.test_checks import CASES, green

PRIVATE_ONLY_SOURCE = [SourceLicence("s", "org/r", "unknown", LicenceClass.PRIVATE_ONLY, None)]


class _Session:
    def __init__(self, pub: Any) -> None:
        self.rows = {
            Publish: pub,
            PublishBuild: SimpleNamespace(id="b", files=[], projection={"label_column": "label"}),
            Version: SimpleNamespace(splits=[]),  # 026: the held-out check reads splits
        }

    def get(self, model: Any, key: Any, populate_existing: bool = False) -> Any:
        return self.rows[model]

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


class _Hub:
    def __init__(self, scope: str) -> None:
        self.scope = scope

    def whoami_scope(self, repo_id: str) -> str:
        return self.scope

    def read_state(self, repo_id: str) -> RepoState:
        return RepoState(False, None, None)


def _run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    visibility: str,
    scope: str,
    evaluate: Any = evaluate_checks,
    **inputs: Any,
) -> Any:
    """Run the publish job once; return the publish row it recorded."""
    pub = SimpleNamespace(
        id="pub_x", repo_id="o/d", requested_visibility=visibility, build_id="b", version_id="v"
    )

    def assemble(session: Any, version: Any, **kw: Any) -> Any:
        return SimpleNamespace(
            inputs=replace(
                green(**inputs), visibility=kw["visibility"], token_scope=kw["token_scope"]
            )
        )

    monkeypatch.setattr(publish_job, "assemble", assemble)
    monkeypatch.setattr(publish_job, "evaluate_checks", evaluate)
    publish_job.run_publish(
        _Session(pub),
        "pub_x",
        _Hub(scope),
        cancel_requested=lambda: False,
        progress=lambda *_: None,
    )
    return pub


def test_a_refusal_by_another_check_is_not_a_token_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The M-2 run: C-1 refused (no code of its own) and C-2 green. Before, ``token_cannot_write``."""

    def c1_refuses(inp: checks.CheckInputs) -> list[CheckOutcome]:
        return [
            replace(o, outcome=Outcome.REFUSED) if o.check == "C-1" else o
            for o in evaluate_checks(inp)
        ]

    pub = _run(monkeypatch, visibility="private", scope="write", evaluate=c1_refuses)
    assert pub.status == "refused"
    assert pub.error["code"] == publish_job.UNNAMED_REFUSAL == "publish_check_refused"
    # D-3 review (F3): its entry in details.refused names the same code, never null.
    assert pub.error["details"]["refused"] == [{"check": "C-1", "code": "publish_check_refused"}]


def test_a_token_refusal_names_the_token_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """A public push with a C-1 amber (listed first) and a read-only token: the code is C-2's, and
    so is the message. Before, the message was C-1's licence text under the token's code."""
    pub = _run(monkeypatch, visibility="public", scope="read", sources=PRIVATE_ONLY_SOURCE)
    error = pub.error
    assert [c["check"] for c in error["details"]["checks"]][:2] == ["C-1", "C-2"]
    assert error["code"] == "token_cannot_write"
    c2 = checks.c2_token(replace(green(), token_scope="read"))
    assert error["message"] == c2.reason + " " + c2.next_step
    assert error["details"]["refused"] == [{"check": "C-2", "code": "token_cannot_write"}]


def test_every_refusing_check_is_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two checks refuse (a read-only token, and a sensitive version pushed publicly): the code is
    the first's, and the record names both, each by its own code."""
    pub = _run(monkeypatch, visibility="public", scope="read", sensitivity="sensitive")
    assert pub.error["code"] == "token_cannot_write"
    assert pub.error["details"]["refused"] == [
        {"check": "C-2", "code": "token_cannot_write"},
        {"check": "C-9", "code": "sensitive_public_refused"},
    ]
    # D-3 review (F1; control R-3, the message from the LAST refused check, survived): the
    # message is the first refusing check's too, not C-9's.
    c2 = checks.c2_token(replace(green(), token_scope="read"))
    assert pub.error["message"] == c2.reason + " " + c2.next_step


def test_another_checks_own_code_is_recorded_with_a_writable_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pub = _run(monkeypatch, visibility="public", scope="write", sensitivity="sensitive")
    assert pub.error["code"] == "sensitive_public_refused"
    assert pub.error["details"]["refused"] == [{"check": "C-9", "code": "sensitive_public_refused"}]
    c9 = checks.c9_visibility_floor(replace(green(), sensitivity="sensitive"))
    assert pub.error["message"] == c9.reason + " " + c9.next_step


def test_an_amber_only_public_refusal_names_no_refusing_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pub = _run(monkeypatch, visibility="public", scope="write", sources=PRIVATE_ONLY_SOURCE)
    assert pub.error["code"] == "publish_refused_amber"
    assert pub.error["details"]["refused"] == []
    assert [c["check"] for c in pub.error["details"]["checks"]] == ["C-1"]


def test_a_private_push_with_a_writable_token_is_not_refused_at_the_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: the gate passes (the job then stops later, at the files, which is not this test's)."""
    pub = _run(monkeypatch, visibility="private", scope="write", sources=PRIVATE_ONLY_SOURCE)
    assert (pub.error or {}).get("code") not in (
        "token_cannot_write",
        "publish_refused_amber",
        publish_job.UNNAMED_REFUSAL,
    )


# -- every refused outcome a real check can produce names its own code ------------------------------

_REFUSING_INPUTS: list[tuple[str, dict[str, Any]]] = [
    *[
        (f"C-2 {scope}", {"token_scope": scope})
        for scope in get_args(TokenScope)
        if scope != "write"
    ],
    ("C-9 sensitive", {"sensitivity": "sensitive"}),
    ("C-9 declared floor", {"visibility_floor": "private_only"}),
    (
        "C-9 code-rule floor",
        {
            "carried_code_rules": [
                CarriedCodeRuleFacts("r", 1, "0" * 64, "private_only", floor_basis=({"x": "y"},))
            ]
        },
    ),
    *[(name, overrides) for name, overrides, _, outcome in CASES if outcome is Outcome.REFUSED],
]


@pytest.mark.parametrize(
    ("name", "overrides"), _REFUSING_INPUTS, ids=[n for n, _ in _REFUSING_INPUTS]
)
def test_each_refused_outcome_carries_its_code(name: str, overrides: dict[str, Any]) -> None:
    refused = [o for o in evaluate_checks(green(**overrides)) if o.outcome is Outcome.REFUSED]
    assert refused, f"{name}: the inputs refuse nothing"
    for o in refused:
        code = o.evidence.get("code")
        assert isinstance(code, str) and code in publish_job.REFUSAL_CODES, (name, o)


# -- the codes are wire values: pinned by value and named in the user page (D-3 review, F2) ---------

#: ``error.code`` and ``details.refused[].code`` are read by consumers (miAssist's
#: ``needs_hub_credential`` keys on ``token_cannot_write``), so each value is frozen here by its
#: literal: a test comparing a code with its own constant cannot see the constant change
#: (control R-6, ``UNNAMED_REFUSAL``'s value changed, survived).
WIRE_CODES = {
    "token_cannot_write",
    "sensitive_public_refused",
    "code_rule_floor_public_refused",
    "private_only_public_refused",
    "publish_refused_amber",
    "publish_check_refused",
}


def test_the_gate_codes_are_the_wire_values() -> None:
    assert set(publish_job.GATE_CODES) == WIRE_CODES
    assert len(publish_job.GATE_CODES) == len(WIRE_CODES)
    assert publish_job.AMBER_REFUSAL == "publish_refused_amber"
    assert publish_job.UNNAMED_REFUSAL == "publish_check_refused"
    assert checks.TOKEN_CANNOT_WRITE == "token_cannot_write"


def test_the_publishing_page_names_every_gate_code() -> None:
    """``docs/publishing.md`` (a published manual page) tells the operator what each code means."""
    from tests.support.source_tree import source_only

    page = source_only("docs/publishing.md").read_text(encoding="utf-8")
    missing = [c for c in publish_job.GATE_CODES if f"`{c}`" not in page]
    assert not missing, f"docs/publishing.md does not name: {missing}"


def test_every_code_a_refusal_carries_is_a_gate_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Over every refusing input and the unnamed case: ``error.code`` and every
    ``details.refused[].code`` are gate codes (a ``null`` is not)."""
    seen: list[str] = []
    for _, overrides in _REFUSING_INPUTS:
        blocking = [o for o in evaluate_checks(green(**overrides)) if o.outcome is Outcome.REFUSED]
        err = publish_job.gate_refusal(blocking, repository_public=False)
        seen += [err["code"], *(r["code"] for r in err["details"]["refused"])]
    unnamed = CheckOutcome("C-1", Outcome.REFUSED, "r", "n", {})
    err = publish_job.gate_refusal([unnamed], repository_public=False)
    seen += [err["code"], *(r["code"] for r in err["details"]["refused"])]
    assert set(seen) <= set(publish_job.GATE_CODES), seen
