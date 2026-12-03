"""The OAuth origin table (ENH-015; contract ``origins``; P0 findings §4). STANDARD LIBRARY ONLY.

Read by the MCP pod (the PRM document and the ``401``) AND by the backend (the authorization server),
so both name the same origin for a request. It lives in this package because the MCP pod may not
import the backend (``tests/unit/test_mcp_tools_stay_on_http.py``); the backend imports it from here.

**Configuration:** ``MCP_OAUTH_ORIGINS``, entries separated by ``;``, each
``<origin>=<host>[,<host>…]``: an external origin (scheme and host, no path) and the ``Host`` header
values that reach the pods for it, as the request arrives. The public tunnel rewrites the Host of
``mcp-dataworks.hitsai.net`` to ``k8s-mcp-dataworks.hitsai.local`` (memory
``public-proxy-rewrites-host-header``), so production maps that name to the public origin.

- **Nothing is derived from ``X-Forwarded-*``** (P0 §4): a client can set those.
- **A Host the table does not map is not an OAuth origin**: its ``401`` is ``Bearer realm=...``,
  and the old token and per-client keys still work there (contract ``www_authenticate``).
- **An http origin that is not loopback is refused at start** (contract ``origins``; MCP
  2026-07-28: every authorization server endpoint MUST be served over HTTPS; P0 O-1).
"""

from __future__ import annotations

import ipaddress
import logging
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

ENV = "MCP_OAUTH_ORIGINS"
APP_ID = "midataworks"
MCP_PATH = "/mcp"
PRM_PATH = "/.well-known/oauth-protected-resource/mcp"
PRM_ALIAS_PATH = "/.well-known/oauth-protected-resource"
LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "::1")


class OriginConfigError(ValueError):
    """The origin table is malformed or names an http origin that is not loopback."""


@dataclass(frozen=True)
class Origin:
    """One OAuth origin: issuer = ``url``, resource = ``url + /mcp``."""

    url: str

    @property
    def issuer(self) -> str:
        return self.url

    @property
    def resource(self) -> str:
        return self.url + MCP_PATH

    @property
    def prm_url(self) -> str:
        return self.url + PRM_PATH

    def endpoint(self, path: str) -> str:
        return self.url + path


def _check_origin(raw: str) -> str:
    url = raw.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise OriginConfigError(f"{ENV}: {raw!r} is not an origin (scheme and host)")
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        raise OriginConfigError(f"{ENV}: {raw!r} must be scheme and host only, with no path")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise OriginConfigError(
            f"{ENV}: {raw!r} is plain http on a non-loopback host. OAuth needs https (MCP "
            "2026-07-28; ENH-015 P0 O-1): leave LAN http hosts out of the table; the static "
            "token and per-client keys still work there."
        )
    return url.lower()


def parse(text: str | None) -> dict[str, Origin]:
    """``{host (lower case, as it arrives): Origin}`` from the table text."""
    table: dict[str, Origin] = {}
    for entry in (text or "").split(";"):
        if not entry.strip():
            continue
        if "=" not in entry:
            raise OriginConfigError(f"{ENV}: entry {entry!r} needs <origin>=<host>[,<host>]")
        origin_text, hosts = entry.split("=", 1)
        origin = Origin(_check_origin(origin_text))
        names = [h.strip().lower() for h in hosts.split(",") if h.strip()]
        if not names:
            raise OriginConfigError(f"{ENV}: origin {origin.url} lists no Host")
        for host in names:
            if host in table and table[host] != origin:
                raise OriginConfigError(f"{ENV}: Host {host} maps to two origins")
            table[host] = origin
    return table


def load() -> dict[str, Origin]:
    """The table from the environment (re-read on each call: tests set it)."""
    return parse(os.environ.get(ENV))


def for_host(host: str | None, table: dict[str, Origin] | None = None) -> Origin | None:
    """The origin a request's ``Host`` header maps to, or None (not an OAuth origin)."""
    if not host:
        return None
    table = load() if table is None else table
    name = host.strip().lower()
    if name in table:
        return table[name]
    bare = name.rsplit(":", 1)[0] if not name.endswith("]") else name
    return table.get(bare)


def origins(table: dict[str, Origin] | None = None) -> list[Origin]:
    """Every distinct origin of the table."""
    table = load() if table is None else table
    return sorted(set(table.values()), key=lambda o: o.url)


def resource_matches(given: str, origin: Origin) -> bool:
    """Contract ``origins.resource_parameter``: ``{origin}/mcp`` or ``{origin}``, scheme and host
    lower-cased, one trailing slash ignored."""
    parts = urlsplit(given.strip())
    if not parts.scheme or not parts.netloc or parts.query or parts.fragment:
        return False
    path = parts.path[:-1] if parts.path.endswith("/") else parts.path
    normal = f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}"
    return normal in (origin.url, origin.resource)


TRUSTED_PROXIES_ENV = "MCP_OAUTH_TRUSTED_PROXIES"
TUNNEL_PEERS_ENV = "MCP_TUNNEL_PEERS"


def networks(
    env: str, raw: str | None = None
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """IPs or CIDRs, separated by ``,``, from ``env`` (or ``raw``). Unset: none."""
    import ipaddress

    value = os.environ.get(env) if raw is None else raw
    found = []
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            found.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            # A typo in the deployment must not turn every MCP and OAuth request into a 500: the
            # entry is skipped (fewer trusted hops: the source falls back to the peer) and said.
            logging.getLogger(__name__).warning("%s: %r is not an IP or CIDR; ignored", env, part)
    return tuple(found)


def source_address(
    peer: str | None, real_ip: str | None, cf_connecting_ip: str | None = None
) -> str | None:
    """The client's address, for the approval card, the per-source limits and the legacy counts.

    The suite rule (ENH015-F7-CFIP, operator 2026-12-02; review R-7), the same in every app:
    (a) the socket peer is in ``MCP_OAUTH_TRUSTED_PROXIES`` (the ingress controller's network) and
    (b) ``X-Real-IP`` is in ``MCP_TUNNEL_PEERS`` (the public tunnel's connector): the source is
    ``CF-Connecting-IP``. (a) without (b): ``X-Real-IP``. Not (a): the peer, both headers ignored,
    since anyone can send them. A malformed header counts as absent.
    Display and rate limiting only: no decision trusts it."""
    import ipaddress

    def ip(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        value = (value or "").strip()
        try:
            return ipaddress.ip_address(value) if value else None
        except ValueError:
            return None

    socket_peer = ip(peer)
    if socket_peer is None or not any(socket_peer in n for n in networks(TRUSTED_PROXIES_ENV)):
        return peer
    real = ip(real_ip)
    if real is None:
        return peer
    forwarded = ip(cf_connecting_ip)
    if forwarded is not None and any(real in n for n in networks(TUNNEL_PEERS_ENV)):
        return str(forwarded)
    return str(real)
