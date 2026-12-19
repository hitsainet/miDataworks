"""Where an endpoint is: on this installation's own network, or outside it (ENH-011 DW-2, #4).

:func:`locality_of` answers ``(locality, basis)`` with miForge 016's words, ``local`` or
``external``. It reads the endpoint's HOST NAME only and never looks a name up in DNS (a lookup
would make the answer depend on the resolver of whichever pod asks, and a name that resolves to a
private address can still be served from outside).

``local`` is answered only for:

- a loopback address (``127.0.0.0/8``, ``::1``) or the name ``localhost``;
- an RFC 1918 address literal (``10/8``, ``172.16/12``, ``192.168/16``);
- a host matching an entry of the runtime setting ``LOCAL_ENDPOINT_HOSTS`` (a comma list of host
  names and ``*.`` globs, empty by default; its values live in the deployment's ConfigMap, never
  in code, because the public mirror carries this file).

Everything else is ``external``: a public name, any other address, a URL with no host, and the
TypeSafe protocol whatever its URL. It fails CLOSED: an endpoint is local only when one rule says
so. A setting that would make every host local (a bare ``*``) is refused when it is set
(``core.config``), so the allow-list cannot be widened into "everything". So is a glob over a
public suffix (``*.com``, ``*.co.uk``, ``*.github.io``, ``*.trycloudflare.com``): it would make
every name anyone can register under that suffix local (train D-2, D1R-DEBT-1). A suffix is
public when the Public Suffix List lists it (``publicsuffixlist``, its bundled copy; MPL-2.0),
ICANN and private sections both, a real top-level domain included; a name the list does not
know (``svc``, ``cluster.local``, ``lan``) is not, so in-cluster globs stay accepted. A glob over
a name with a public suffix BELOW it (``*.amazonaws.com``: ``s3.amazonaws.com`` is public) is
refused too, since the glob matches at any depth (train D-2 review).
"""

from __future__ import annotations

import ipaddress
import re
from fnmatch import fnmatchcase
from functools import cache
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

from publicsuffixlist import PSLFILE, PublicSuffixList, encode_idn

Locality = Literal["local", "external"]

#: The protocol that is always external: TypeSafe's hosted API (FR-005.56, D58).
ALWAYS_EXTERNAL_PROTOCOLS: frozenset[str] = frozenset({"typesafe_systemone"})

#: RFC 1918 private address blocks; nothing else private counts (CGNAT, link-local, ULA do not).
RFC1918 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)

#: One allow-list entry: a host name, or ``*.`` followed by one (the wildcard only leftmost).
_ENTRY = re.compile(
    r"^(\*\.)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)


@cache
def _public_suffixes() -> PublicSuffixList:
    """The bundled Public Suffix List. ``accept_unknown=False``: a top-level name the list does not
    know (``svc``, ``local``) is not public, where the list's default rule would call it one."""
    return PublicSuffixList(accept_unknown=False)


def is_public_suffix(name: str) -> bool:
    """True when ``name`` (lower-cased, no trailing dot) is a public suffix: a listed top-level
    domain, a listed multi-label suffix (``co.uk``), a private-section one (``github.io``), or a
    name under a wildcard rule (``foo.ck``)."""
    return bool(_public_suffixes().is_public(name))


@cache
def _names_above_a_public_suffix() -> frozenset[str]:
    """Every name with a public suffix strictly below it, from the same bundled list: each proper
    parent of a rule (``amazonaws.com`` for ``s3.amazonaws.com``), and for a wildcard rule
    (``*.compute.amazonaws.com``) its base too. Exception rules (``!www.ck``) add nothing; their
    wildcard already does. ASCII (punycode) forms, as ``_ENTRY`` admits only those."""
    names: set[str] = set()
    with open(PSLFILE, encoding="utf-8") as source:
        for line in source:
            rule = line.strip().split(" ")[0].lower()
            if not rule or rule.startswith(("//", "!")):
                continue
            wildcard = rule.startswith("*.")
            labels = encode_idn(rule[2:] if wildcard else rule).split(".")
            names.update(".".join(labels[i:]) for i in range(0 if wildcard else 1, len(labels)))
    return frozenset(names)


def has_public_suffix_below(name: str) -> bool:
    """True when a public suffix lies strictly below ``name``: ``amazonaws.com`` (under it,
    ``s3.amazonaws.com``, where anyone can name a bucket), ``windows.net``, ``herokuapp.com``.
    A ``*.`` glob matches any depth, so a glob over such a name reaches every name registered
    under the public suffix below it (train D-2 review; the D1R-DEBT-1 residual)."""
    return name in _names_above_a_public_suffix()


class LocalityAnswer(NamedTuple):
    locality: Locality
    #: Why, in a stable word: ``loopback``, ``rfc1918``, ``allow_list:<entry>``,
    #: ``always_external_protocol``, ``public_address``, ``not_allow_listed`` or ``no_host``.
    basis: str


def parse_hosts(text: str | None) -> tuple[str, ...]:
    """The allow-list entries of ``LOCAL_ENDPOINT_HOSTS`` text, lower-cased, in order, once each.
    Raises ValueError naming an entry that is not a host name or a leftmost ``*.`` glob, or a
    glob whose suffix is a public suffix (``*.com``, ``*.co.uk``) or has one below it
    (``*.amazonaws.com``)."""
    out: list[str] = []
    for raw in re.split(r"[,\s]+", text or ""):
        entry = raw.strip().lower().rstrip(".")
        if not entry:
            continue
        if not _ENTRY.fullmatch(entry):
            raise ValueError(
                f"{raw!r} is not a host name or a '*.' glob of one (for example "
                "'*.svc.cluster.local'); a bare '*' would make every endpoint local"
            )
        if entry.startswith("*.") and is_public_suffix(entry[2:]):
            raise ValueError(
                f"{raw!r} globs a public suffix ({entry[2:]!r}): it would make every name anyone "
                "can register under it local. Name your own domain instead (for example "
                "'*.lan.example.com') or the hosts themselves"
            )
        if entry.startswith("*.") and has_public_suffix_below(entry[2:]):
            raise ValueError(
                f"{raw!r} globs a name with a public suffix below it ({entry[2:]!r}): it would make "
                "every name anyone can register under that suffix local. Name your own domain "
                "instead (for example '*.lan.example.com') or the hosts themselves"
            )
        if entry not in out:
            out.append(entry)
    return tuple(out)


def host_of(base_url: str | None) -> str | None:
    """The URL's host, lower-cased, without brackets or a trailing dot; None when it has none."""
    try:
        host = urlsplit(base_url or "").hostname
    except ValueError:
        return None
    return host.rstrip(".").lower() if host else None


def locality_of(
    base_url: str | None, protocol: str | None, *, hosts: tuple[str, ...] | None = None
) -> LocalityAnswer:
    """``(local | external, basis)`` for an endpoint. ``hosts`` is the allow-list; None reads
    ``LOCAL_ENDPOINT_HOSTS`` from the settings in force (``get_settings()``)."""
    if protocol in ALWAYS_EXTERNAL_PROTOCOLS:
        return LocalityAnswer("external", "always_external_protocol")
    host = host_of(base_url)
    if not host:
        return LocalityAnswer("external", "no_host")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if address.is_loopback:
            return LocalityAnswer("local", "loopback")
        if isinstance(address, ipaddress.IPv4Address) and any(address in n for n in RFC1918):
            return LocalityAnswer("local", "rfc1918")
        return LocalityAnswer("external", "public_address")
    if host == "localhost":
        return LocalityAnswer("local", "loopback")
    if hosts is None:
        from .config import get_settings

        hosts = parse_hosts(get_settings().local_endpoint_hosts)
    for entry in hosts:
        if fnmatchcase(host, entry):
            return LocalityAnswer("local", f"allow_list:{entry}")
    return LocalityAnswer("external", "not_allow_listed")
