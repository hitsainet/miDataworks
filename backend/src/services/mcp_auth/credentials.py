"""Opaque credentials for MCP client approval (ENH-015 FR-10, FR-16; contract ``token_format``).

No signing keys and no JSON Web Tokens (BRD G3): every credential is ``mdw_<kind>_`` and 32 random
bytes in base64url (43 characters) from the standard library, stored only as the lower-case hex
SHA-256 of the whole string, looked up by that digest and compared in constant time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

#: miDataworks' prefix in the suite contract (``apps.midataworks.token_prefix``).
PREFIX = "mdw"
ACCESS = "at"
REFRESH = "rt"
KEY = "ck"
CODE = "ac"
CLIENT = "cl"

_CHARSET = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")


def mint(kind: str) -> str:
    """A new credential of ``kind`` (``at``, ``rt``, ``ck``, ``ac``): ``mdw_<kind>_`` + 43 chars."""
    return f"{PREFIX}_{kind}_{secrets.token_urlsafe(32)}"


def new_client_id() -> str:
    """``mdw_cl_`` + 22 base64url characters (16 random bytes; public, not a secret)."""
    return f"{PREFIX}_{CLIENT}_{secrets.token_urlsafe(16)}"


def new_handle() -> str:
    """The waiting page's handle: 43 base64url characters (not a credential, but unguessable)."""
    return secrets.token_urlsafe(32)


def kind_of(value: str) -> str | None:
    """``at``, ``rt``, ``ck`` or ``ac`` for one of this app's credentials, else None."""
    parts = value.split("_", 2)
    if len(parts) == 3 and parts[0] == PREFIX and parts[1] in (ACCESS, REFRESH, KEY, CODE):
        return parts[1]
    return None


def digest(value: str) -> str:
    """The stored form of a credential: SHA-256, lower-case hex."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def same(a: str | None, b: str | None) -> bool:
    """Constant-time equality of two digests (or of two challenges)."""
    if a is None or b is None:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def s256(verifier: str) -> str:
    """The PKCE ``S256`` challenge of a verifier (RFC 7636 §4.2): base64url, no padding."""
    raw = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def verifier_ok(verifier: str | None) -> bool:
    """RFC 7636 §4.1: 43 to 128 characters of ``[A-Za-z0-9-._~]``."""
    return verifier is not None and _CHARSET.fullmatch(verifier) is not None
