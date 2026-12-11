"""Redirect addresses (contract ``redirect_uri_rules``), held at the unit level (review 2026-12-01).

miForge's review found that a presented ``http://localhost:1@evil.example/cb`` was matched as
loopback (its F-1). These pin that miDataworks refuses that class, and the control-character form
this review found (R-1): ``urlsplit`` drops tab and newline, so the address matched differed from
the one stored, shown on the approval card and redirected to.
Controls: ``redirect_allowed(presented)`` removed from ``redirect_matches`` → red; the control
character check removed → red.
"""

from __future__ import annotations

import pytest

from src.services.mcp_auth.service import redirect_allowed, redirect_matches

REGISTERED = ["http://localhost:3000/cb", "https://good.example/cb", "http://[::1]:1/cb"]


@pytest.mark.parametrize(
    "presented",
    [
        "http://localhost:1@evil.example/cb",  # userinfo: a browser goes to evil.example
        "http://localhost:1@evil.example:3000/cb",
        "http://user@localhost:3000/cb",
        "http://localhost:9/cb#frag",
        "http://localhost:9/cb#",
        "http://localhost\\@evil.example/cb",
        "http://localhost:1\\evil.example/cb",
        "http://localhost.:3000/cb",
        "http://local\thost:3000/cb",  # R-1
        "http://localhost:3000/cb\n",  # R-1
        "http://loc\nalhost:3000/cb",  # R-1
        "http://localhost:3000/c b",
        "http://localhost:65536/cb",
        "http://127.0.0.1:3000/cb",  # the three loopback hosts are distinct
        "http://localhost:3000/CB",
        "http://localhost:3000/cb?x=1",
        "https://good.example\\@evil.example/cb",
        "http://good.example/cb",
    ],
)
def test_a_presented_address_that_breaks_the_rules_never_matches(presented: str) -> None:
    assert not redirect_matches(presented, REGISTERED)


@pytest.mark.parametrize(
    "uri", ["http://local\thost:4/cb", "http://localhost:4/cb\r\n", "https://a.example/\x7f"]
)
def test_a_control_character_is_refused_at_registration(uri: str) -> None:
    assert not redirect_allowed(uri)


@pytest.mark.parametrize(
    "presented", ["http://localhost:51234/cb", "http://LOCALHOST:7/cb", "http://[::1]:9/cb"]
)
def test_a_loopback_address_matches_on_any_port(presented: str) -> None:
    assert redirect_matches(presented, REGISTERED)


def test_an_https_address_matches_only_exactly() -> None:
    assert redirect_matches("https://good.example/cb", REGISTERED)
    assert not redirect_matches("https://good.example:444/cb", REGISTERED)
