"""ENH-011 DW-2 (2.1; AC-3): where an endpoint is, from its host name only, failing closed.

Control C1 (``locality_of`` treats an unknown host as local) turns ``test_the_table`` red on every
external row; the record is ``0xcc/reviews/ENH-011_DW-2_controls_2026-11-26.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from src.core.config import Settings
from src.core.endpoint_locality import is_public_suffix, locality_of, parse_hosts
from src.services.endpoint_resolver import resolve_from_rows

#: The allow-list the operator chose for the ConfigMap (OQ-1, 2026-11-26): cluster DNS plus the LAN
#: names. The names here are made up for the test; the deployment's value lives in its ConfigMap.
ALLOW = parse_hosts("*.svc, *.svc.cluster.local, *.lan.example")

TABLE = [
    # (base_url, protocol, hosts, locality, basis)
    ("http://127.0.0.1:8000/v1", "openai_chat", (), "local", "loopback"),
    ("http://localhost:8080", "openai_chat", (), "local", "loopback"),
    ("http://[::1]:8000", "openai_chat", (), "local", "loopback"),
    ("http://10.1.2.3:8000", "openai_chat", (), "local", "rfc1918"),
    ("http://172.20.0.5", "openai_chat", (), "local", "rfc1918"),
    ("http://192.168.244.52:30080", "openai_chat", (), "local", "rfc1918"),
    # not RFC 1918: carrier-grade NAT, link-local, a public address
    ("http://100.64.0.1", "openai_chat", (), "external", "public_address"),
    ("http://169.254.169.254", "openai_chat", (), "external", "public_address"),
    ("http://8.8.8.8", "openai_chat", (), "external", "public_address"),
    (
        "http://miserver-backend.miserver.svc.cluster.local:8000",
        "openai_chat",
        ALLOW,
        "local",
        "allow_list:*.svc.cluster.local",
    ),
    ("http://tei.embeddings.svc:80", "openai_embeddings", ALLOW, "local", "allow_list:*.svc"),
    ("http://k8s-miserver.lan.example", "openai_chat", ALLOW, "local", "allow_list:*.lan.example"),
    # the same cluster name with an EMPTY allow-list: external (the default fails closed)
    (
        "http://miserver-backend.miserver.svc.cluster.local:8000",
        "openai_chat",
        (),
        "external",
        "not_allow_listed",
    ),
    # a public name, even one that looks like ours behind a tunnel
    ("https://mcp-miserver.public.example", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("https://lan.example.evil.test", "openai_chat", ALLOW, "external", "not_allow_listed"),
    # TypeSafe is external whatever its address, even an allow-listed or loopback one
    (
        "https://api.typesafe.ai/v1/systemone",
        "typesafe_systemone",
        ALLOW,
        "external",
        "always_external_protocol",
    ),
    ("http://127.0.0.1:9", "typesafe_systemone", (), "external", "always_external_protocol"),
    # no host at all
    ("", "openai_chat", ALLOW, "external", "no_host"),
    ("not a url", "openai_chat", ALLOW, "external", "no_host"),
    # Train D1 review (2026-11-28): a glob matches whole labels only (control D05: a suffix match
    # made these local), and the apex of a glob is not under it
    ("http://evil-lan.example", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("http://lan.example", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("http://api.notsvc", "openai_chat", ALLOW, "external", "not_allow_listed"),
    # the host is what the sender calls: userinfo, a fragment or a query never moves it
    ("http://x.svc@api.evil.test/v1", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("http://api.evil.test#@x.svc/", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("http://api.evil.test?@x.svc/", "openai_chat", ALLOW, "external", "not_allow_listed"),
    ("http://api.evil.test@x.svc:8000/v1", "openai_chat", ALLOW, "local", "allow_list:*.svc"),
    ("https://X.LAN.EXAMPLE./v1", "openai_chat", ALLOW, "local", "allow_list:*.lan.example"),
    # address spellings no resolver is asked about: not a literal, so not local
    ("http://2130706433/", "openai_chat", (), "external", "not_allow_listed"),
    ("http://127.1/", "openai_chat", (), "external", "not_allow_listed"),
    ("http://10.0.0.1.nip.io/", "openai_chat", (), "external", "not_allow_listed"),
    ("http://[::ffff:10.0.0.1]/", "openai_chat", (), "external", "public_address"),
    ("http://0.0.0.0/", "openai_chat", (), "external", "public_address"),
]


@pytest.mark.parametrize("base_url", [row[0] for row in TABLE if row[0] and "://" in row[0]])
def test_the_host_checked_is_the_host_the_sender_calls(base_url: str) -> None:
    """Every sender is httpx (``clients/endpoint_caller``): the host ``locality_of`` reads must be
    the host httpx connects to, or a URL could be judged by one host and sent to another."""
    import httpx

    from src.core.endpoint_locality import host_of

    assert host_of(base_url) == httpx.URL(base_url).host.rstrip(".").lower()


@pytest.mark.parametrize(("base_url", "protocol", "hosts", "locality", "basis"), TABLE)
def test_the_table(
    base_url: str, protocol: str, hosts: tuple[str, ...], locality: str, basis: str
) -> None:
    assert tuple(locality_of(base_url, protocol, hosts=hosts)) == (locality, basis)


def test_an_empty_allow_list_is_the_default_and_reads_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.core.config import get_settings

    assert Settings.model_fields["local_endpoint_hosts"].default == ""
    url = "http://miserver-backend.miserver.svc.cluster.local:8000"
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "")
    assert locality_of(url, "openai_chat").locality == "external"
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "*.svc.cluster.local")
    assert tuple(locality_of(url, "openai_chat")) == ("local", "allow_list:*.svc.cluster.local")


@pytest.mark.parametrize("bad", ["*", "*.*", "http://x.svc", "a.*.svc", "x.svc/path", "*.", "x y?"])
def test_the_setting_refuses_what_would_widen_it_past_host_names(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_hosts(bad)
    with pytest.raises(ValueError):
        Settings(local_endpoint_hosts=bad)


#: Globs over a public suffix (train D-2, D1R-DEBT-1): each would make every name anyone can
#: register under the suffix local. A real top-level domain, a multi-label ICANN suffix, private
#: sections (hosting, tunnels), a name under a wildcard rule (``*.ck``), an IDN suffix in both
#: forms, and the case and trailing-dot spellings the normaliser accepts.
PUBLIC_SUFFIX_GLOBS = [
    "*.com",
    "*.net",
    "*.uk",
    "*.co.uk",
    "*.github.io",
    "*.trycloudflare.com",
    "*.s3.amazonaws.com",
    "*.foo.ck",
    "*.xn--p1ai",
    "*.arpa",
    "*.COM.",
]


@pytest.mark.parametrize("bad", PUBLIC_SUFFIX_GLOBS)
def test_the_setting_refuses_a_glob_over_a_public_suffix(bad: str) -> None:
    with pytest.raises(ValueError, match="public suffix"):
        parse_hosts(bad)
    with pytest.raises(ValueError, match="public suffix"):
        Settings(local_endpoint_hosts=f"*.svc.cluster.local,{bad}")
    # And through the runtime-settings path an agent or the operator writes by.
    from src.core import runtime_settings as rs

    with pytest.raises(rs.InvalidSettingValue):
        rs.validated_text("local_endpoint_hosts", bad)


#: Globs over a name that is not itself a public suffix but has one BELOW it (train D-2 review,
#: the D1R-DEBT-1 residual): a ``*.`` glob matches at any depth, so ``*.amazonaws.com`` would make
#: every bucket under the public ``s3.amazonaws.com`` local. Other hosting parents, and the case
#: and trailing-dot spellings. None is itself public, so only the new check can refuse them.
GLOBS_ABOVE_A_PUBLIC_SUFFIX = [
    "*.amazonaws.com",
    "*.ap-south-1.amazonaws.com",
    "*.windows.net",
    "*.amazoncognito.com",
    # The punycode form of an IDN parent (møre-og-romsdal.no): the list's rules are Unicode.
    "*.xn--mre-og-romsdal-qqb.no",
    "*.AmazonAWS.com.",
]


@pytest.mark.parametrize("bad", GLOBS_ABOVE_A_PUBLIC_SUFFIX)
def test_the_setting_refuses_a_glob_over_a_name_with_a_public_suffix_below(bad: str) -> None:
    from src.core import runtime_settings as rs

    host = bad.lstrip("*.").rstrip(".").lower()
    assert not is_public_suffix(host), f"precondition: {host} is itself public"
    with pytest.raises(ValueError, match="public suffix below"):
        parse_hosts(bad)
    with pytest.raises(ValueError, match="public suffix below"):
        Settings(local_endpoint_hosts=f"*.svc.cluster.local,{bad}")
    with pytest.raises(rs.InvalidSettingValue):
        rs.validated_text("local_endpoint_hosts", bad)


def test_a_stored_glob_over_a_public_suffix_is_skipped_and_the_environment_value_holds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A row written before D-2 (or by hand) that the new refusal rejects: the overlay skips it,
    logs ``setting_override_invalid``, and the ConfigMap's value stays in force, so a public host
    the row would have matched is still external (fails closed; train D-2 review)."""
    import logging

    from src.core import runtime_settings as rs
    from src.core.config import env_settings, get_settings

    try:
        with caplog.at_level(logging.WARNING, logger="src.core.runtime_settings"):
            kept = rs.apply({"local_endpoint_hosts": "*.svc,*.amazonaws.com"})
        assert kept == {}
        assert get_settings().local_endpoint_hosts == env_settings().local_endpoint_hosts
        assert "amazonaws" not in get_settings().local_endpoint_hosts
        assert locality_of("https://x.s3.amazonaws.com/v1", "openai").locality == "external"
        codes = [getattr(r, "code", None) for r in caplog.records]
        assert "setting_override_invalid" in codes, codes
    finally:
        rs.reset()


@pytest.mark.parametrize(
    "good",
    [
        # Names the list does not know, so not public: cluster DNS, LAN conventions.
        "*.svc",
        "*.svc.cluster.local",
        "*.cluster.local",
        "*.local",
        "*.lan",
        "*.internal",
        # Under a registrable domain.
        "*.example.com",
        "*.lan.example.co.uk",
        "*.example.github.io",
        # Not a glob: one exact host, whatever it is.
        "github.io",
        "com",
    ],
)
def test_a_glob_under_a_registrable_or_private_name_stays_accepted(good: str) -> None:
    assert parse_hosts(good) == (good,)


def test_the_deployed_configmap_value_is_still_accepted() -> None:
    """The ConfigMap ships its allow-list (OQ-1); a refusal here would stop the backend at start."""
    import yaml

    doc = yaml.safe_load(
        (Path(__file__).resolve().parents[4] / "k8s" / "base" / "config.yaml").read_text()
    )
    value = doc["data"]["LOCAL_ENDPOINT_HOSTS"]
    assert value, "the ConfigMap no longer sets LOCAL_ENDPOINT_HOSTS: re-read this test"
    assert Settings(local_endpoint_hosts=value).local_endpoint_hosts == ",".join(parse_hosts(value))


def test_the_setting_is_normalised() -> None:
    assert Settings(
        local_endpoint_hosts=" *.SVC ,*.svc.cluster.local,*.svc "
    ).local_endpoint_hosts == ("*.svc,*.svc.cluster.local")


@dataclass
class Row:
    role: str
    protocol: str | None
    base_url: str | None
    model_id: str | None
    api_key_ciphertext: str | None = None
    api_key_origin: str | None = None
    inherit_from_judge: bool = False
    use_mode: str = "own"


def test_inheritance_follows_the_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """``resolve_from_rows`` computes the locality of the URL a role CALLS: an inheriting role
    takes its judge's, a judge on ``same_as_classifier`` takes the classifier's (TypeSafe's)."""
    from src.core.config import get_settings

    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "*.svc.cluster.local")
    local = "http://miserver-backend.miserver.svc.cluster.local:8000/v1"
    rows = {
        "classifier": Row(
            "classifier", "typesafe_systemone", "https://api.typesafe.ai/v1/systemone", None
        ),
        "judge": Row("judge", "openai_chat", local, "qwen"),
        "generation": Row("generation", None, None, None, inherit_from_judge=True),
        "embeddings": Row("embeddings", "openai_embeddings", None, "e5", inherit_from_judge=True),
    }
    got = {role: resolve_from_rows(role, rows) for role in rows}  # type: ignore[arg-type]
    assert (got["classifier"].locality, got["classifier"].locality_basis) == (
        "external",
        "always_external_protocol",
    )
    for role in ("judge", "generation", "embeddings"):
        assert (got[role].locality, got[role].locality_basis) == (
            "local",
            "allow_list:*.svc.cluster.local",
        ), role
    # the judge now borrows the classifier's endpoint: it and everything inheriting go external
    rows["judge"] = Row("judge", "openai_chat", None, "qwen", use_mode="same_as_classifier")
    for role in ("judge", "generation", "embeddings"):
        resolved = resolve_from_rows(role, rows)  # type: ignore[arg-type]
        assert resolved.base_url.startswith("https://api.typesafe.ai")
        assert (resolved.locality, resolved.locality_basis) == (
            "external",
            "not_allow_listed",
        ), role
