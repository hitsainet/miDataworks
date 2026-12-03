"""Server kind, resident model, lease support and the capability check (FR-005.9; FTID 005 7.2).

- ``GET {origin}/api/health/detailed`` with an ``inference`` object → **miServer**. A ``lease`` key
  present → the lease surface is served (miServer FR-29.5.1). Queue depth comes from
  ``inference``: ``queue_pending``, ``in_flight``, ``queue_waiting``, ``batch_backlog_rows``,
  ``estimated_wait_seconds`` (miServer contract v1.11 section 3) — each copied as served, a ``null``
  kept ``null`` ("unmeasured", never 0).
- The **resident model** is the item of ``GET {origin}/api/models`` (``{success, data}``) whose
  ``status`` is ``loaded``: its integer ``id`` is the ``{model_id}`` of the lease routes, and its
  ``name``, ``repo_id``, ``revision`` and ``quantization`` identify it (miServer
  ``millm/api/routes/management/models.py``; ``ModelStatus.LOADED``). NOT from
  ``/api/health/detailed``, which names the model only inside a message string (Stage 3,
  2026-10-06).
- A listed row whose ``gguf_label`` is a non-empty string is a **GGUF model**, served by miServer's
  llama.cpp engine (miServer ``api/schemas/model.py`` ``ModelResponse.gguf_label``: "'' or null for an
  ordinary model"). llama.cpp runs no steering hooks, and miServer REFUSES every steering field on it
  (``api/request_policy.py``, ``OUTPUT_CHANGING["steering"]``, ``_STEER_LC``) — the explicit
  unsteered set ``{"features": []}`` included — and structured output too (``response_format``).
- Else ``GET {origin}/info`` with ``model_id`` → **TEI**.
- Else an **OpenAI-compatible** server.

Probe failures here never decide a kind by guessing: an unreachable server raises.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from ..clients.endpoint_caller import EndpointCaller
from ..clients.endpoint_errors import (
    EndpointCallError,
    EndpointNotJson,
    EndpointUnauthorized,
    EndpointUnreachable,
    ModelNotResident,
    ProtocolUnsupported,
    TransientError,
)
from ..schemas.labeling import EndpointTestResult
from .endpoint_resolver import ResolvedRoleEndpoint

ServerKind = Literal["millm", "tei", "openai_compatible", "typesafe"]

QUEUE_FIELDS: tuple[str, ...] = (
    "queue_pending",
    "in_flight",
    "queue_waiting",
    "batch_backlog_rows",
    "estimated_wait_seconds",
)


@dataclass(frozen=True)
class ResidentModel:
    id: int
    name: str
    repo_id: str | None
    revision: str | None
    quantization: str | None


@dataclass(frozen=True)
class ServerInfo:
    kind: ServerKind
    resident: ResidentModel | None = None
    lease_supported: bool = False
    #: miServer's ``lease`` object (no ``lease_id`` is ever served there), or None.
    lease: dict[str, Any] | None = None
    queue: dict[str, Any] | None = None
    tei_model_id: str | None = None
    tei_model_sha: str | None = None
    #: miServer serves inline steering (feature 028), read from its served OpenAPI by
    #: :func:`serves_inline_steering`; set by callers that need it (007), False otherwise.
    steering_supported: bool = False
    #: miServer: every row of ``GET /api/models`` by ``name`` → its recorded ``revision`` (None when
    #: the row has none). A model that is not resident when a run is planned is still the row
    #: miServer will load, and miServer's own ``system_fingerprint`` names that row's revision.
    listed_revisions: dict[str, str | None] = field(default_factory=dict)
    #: miServer: the names of the listed rows that are GGUF models (a non-empty ``gguf_label``),
    #: which miServer serves with its llama.cpp engine. See :func:`serves_gguf`.
    gguf_models: frozenset[str] = frozenset()
    raw_health: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_millm(self) -> bool:
        return self.kind == "millm"


def queue_depth(health: dict[str, Any]) -> dict[str, Any] | None:
    """The queue fields of ``inference`` as served (``null`` stays ``null``)."""
    inference = health.get("inference")
    if not isinstance(inference, dict):
        return None
    return {name: inference.get(name) for name in QUEUE_FIELDS}


def resident_model(models_body: Any) -> ResidentModel | None:
    """The one item of ``GET /api/models`` whose status is ``loaded``; None when none is."""
    data = models_body.get("data") if isinstance(models_body, dict) else None
    if not isinstance(data, list):
        raise ProtocolUnsupported("miServer's /api/models did not return {data: [...]}")
    for item in data:
        if isinstance(item, dict) and item.get("status") == "loaded":
            model_id = item.get("id")
            name = item.get("name")
            if not isinstance(model_id, int) or not isinstance(name, str):
                raise ProtocolUnsupported("the loaded model has no integer id or name")
            quantization = item.get("quantization")
            return ResidentModel(
                model_id,
                name,
                item.get("repo_id") if isinstance(item.get("repo_id"), str) else None,
                item.get("revision") if isinstance(item.get("revision"), str) else None,
                str(quantization) if quantization is not None else None,
            )
    return None


def gguf_models(models_body: Any) -> frozenset[str]:
    """The names of the listed rows that are GGUF models: ``gguf_label`` is a non-empty string.

    miServer decides the engine from the row's ``gguf_files`` (``request_policy.engine_of``), which
    it does not serve; ``gguf_label`` is the served column set with it on every GGUF download since
    miServer migration 014 (and the name tag of migration 015). A GGUF row that carried no label
    is read as an ordinary model here, and its first steering field is refused by miServer exactly
    as before: loudly, never served wrong."""
    data = models_body.get("data") if isinstance(models_body, dict) else None
    out: set[str] = set()
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        label = item.get("gguf_label")
        if isinstance(label, str) and label.strip():
            out.add(item["name"])
    return frozenset(out)


def serves_gguf(info: ServerInfo, model_id: str) -> bool:
    """Is ``model_id`` a GGUF model on this miServer (llama.cpp: no steering, no structured output)?"""
    return info.is_millm and model_id in info.gguf_models


def listed_revisions(models_body: Any) -> dict[str, str | None]:
    """Every listed model's recorded revision by name (``None`` when the row records none)."""
    data = models_body.get("data") if isinstance(models_body, dict) else None
    out: dict[str, str | None] = {}
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            revision = item.get("revision")
            out[item["name"]] = revision if isinstance(revision, str) and revision else None
    return out


#: Where miServer serves its OpenAPI document (``millm/main.py``: ``openapi_url="/openapi.json"``).
MILLM_OPENAPI_PATH = "/openapi.json"


def serves_inline_steering(caller: EndpointCaller) -> bool:
    """Does this miServer serve inline steering (feature 028, FR-28.1)? Read from its SERVED OpenAPI:
    ``ChatCompletionRequest`` has a ``steering`` property exactly when it does (ADR-027: build
    nothing against a route or field that is not served). Detected, not configured (suite tracker
    4.12; standalone audit 2026-10-07). An unreadable document answers False, never a guess."""
    try:
        response = caller.raw("GET", MILLM_OPENAPI_PATH)
    except (EndpointCallError, EndpointNotJson, TransientError):
        return False
    if response.status != 200 or not isinstance(response.body, dict):
        return False
    schemas = (response.body.get("components") or {}).get("schemas") or {}
    request = schemas.get("ChatCompletionRequest") or {}
    return "steering" in (request.get("properties") or {})


def detect_server(caller: EndpointCaller) -> ServerInfo:
    """Which server is behind ``caller``. Raises :class:`EndpointUnreachable` when none answers."""
    health: dict[str, Any] | None = None
    try:
        response = caller.raw("GET", "/api/health/detailed")
        if response.status == 200 and isinstance(response.body, dict):
            health = response.body
    except EndpointNotJson:
        health = None
    except TransientError:
        health = None
    if health is not None and isinstance(health.get("inference"), dict):
        models = caller.raw("GET", "/api/models")
        if models.status != 200:
            raise ProtocolUnsupported(f"miServer's /api/models answered {models.status}")
        lease = health.get("lease")
        return ServerInfo(
            "millm",
            resident=resident_model(models.body),
            listed_revisions=listed_revisions(models.body),
            gguf_models=gguf_models(models.body),
            lease_supported="lease" in health,
            lease=lease if isinstance(lease, dict) else None,
            queue=queue_depth(health),
            raw_health=health,
        )
    try:
        info = caller.raw("GET", "/info")
        if info.status == 200 and isinstance(info.body, dict):
            model_id = info.body.get("model_id")
            if isinstance(model_id, str) and model_id:
                sha = info.body.get("model_sha")
                return ServerInfo(
                    "tei",
                    tei_model_id=model_id,
                    tei_model_sha=sha if isinstance(sha, str) else None,
                )
    except (EndpointNotJson, TransientError):
        pass
    return ServerInfo("openai_compatible")


#: Where :func:`revision_of` read a revision from (MCP gap W3-b, 2026-11-26): ``resident`` (the
#: loaded row, which is the named model), ``listed`` (miServer's listed row of that name: the row it
#: will load; NOT the resident model's), ``endpoint`` (TEI's ``/info``), or None (not reported).
RevisionSource = Literal["resident", "listed", "endpoint"]


def revision_of(info: ServerInfo, model_id: str) -> tuple[str | None, RevisionSource | None]:
    """``model_id``'s own revision and where it was read, or ``(None, None)`` ("not reported",
    P-13). Never another model's: a revision is read only from a row named ``model_id``.

    miServer: the resident row's ``revision`` when the resident model is ``model_id``, else the
    revision miServer records on the listed row of that name (the row it will load; a judge on the
    same miServer is usually not resident when a generation run is planned, and read as "not
    reported" before 2026-10-21 although miServer listed its revision). TEI: ``/info``
    ``model_sha``. Anything else: not reported."""
    if info.kind == "millm":
        if info.resident is not None and info.resident.name == model_id:
            return info.resident.revision, "resident" if info.resident.revision else None
        listed = info.listed_revisions.get(model_id)
        return listed, "listed" if listed else None
    if info.kind == "tei":
        return info.tei_model_sha, "endpoint" if info.tei_model_sha else None
    return None, None


def model_revision(info: ServerInfo, model_id: str) -> str | None:
    """The revision to put in the labeler identity, or None ("revision not reported", P-13):
    :func:`revision_of` without its source."""
    return revision_of(info, model_id)[0]


def _minimal_request(caller: EndpointCaller, protocol: str, model: str) -> None:
    """One minimal request in the role's protocol (FR-005.9). Raises on failure."""
    if protocol == "tei_classification":
        caller.call("POST", "/predict", body={"inputs": "Test"}, purpose="scoring", openai=False)
        return
    if protocol == "openai_scoring":
        response = caller.call(
            "POST",
            "/v1/completions",
            body={
                "model": model,
                "prompt": "Test",
                "max_tokens": 1,
                "temperature": 1.0,
                "logprobs": 1,
                "allowed_token_ids": [0],
            },
            purpose="scoring",
            openai=True,
        )
        choices = response.body.get("choices") if isinstance(response.body, dict) else None
        if not choices or not isinstance(choices[0], dict) or not choices[0].get("logprobs"):
            raise ProtocolUnsupported(
                "The server answered without logprobs: it does not serve scoring mode."
            )
        return
    if protocol in ("openai_chat",):
        caller.call(
            "POST",
            "/v1/chat/completions",
            body={
                "model": model,
                "messages": [{"role": "user", "content": "Reply OK."}],
                "max_tokens": 1,
                "temperature": 0.0,
            },
            purpose="judge",
            openai=True,
        )
        return
    if protocol in ("openai_embeddings",):
        caller.call(
            "POST",
            "/v1/embeddings",
            body={"model": model, "input": "Test"},
            # 017 FTASKS 17.8 (d): model work, so ``X-miLLM-Load-Policy: refuse`` like every
            # other protocol here; as ``probe`` the role's Test button could swap miServer's model.
            purpose="scoring",
            openai=True,
        )
        return
    if protocol == "tei_embeddings":
        caller.call("POST", "/embed", body={"inputs": "Test"}, purpose="scoring", openai=False)
        return
    raise ProtocolUnsupported(f"No capability check is defined for {protocol}.")


def _listed(caller: EndpointCaller, info: ServerInfo, model: str) -> bool | None:
    if info.kind == "tei":
        return info.tei_model_id == model
    response = caller.raw("GET", "/v1/models", openai=True)
    if response.status in (401, 403):
        raise EndpointUnauthorized(f"{caller.origin} refused the API key ({response.status}).")
    if response.status != 200 or not isinstance(response.body, dict):
        return None
    ids = [d.get("id") for d in response.body.get("data") or [] if isinstance(d, dict)]
    return model in ids


def is_listed(caller: EndpointCaller, info: ServerInfo, model: str) -> bool | None:
    """Whether the server lists ``model`` (``/v1/models``, or TEI's served model); None when the
    listing cannot be read (017: a carrier run's generator must be served)."""
    return _listed(caller, info, model)


def probe_for(protocol: str, caller: EndpointCaller) -> ServerInfo:
    """The server behind a role. TypeSafe's API is named by its protocol and never probed with
    miServer or TEI routes (a third party; FR-005.56)."""
    if protocol == "typesafe_systemone":
        return ServerInfo("typesafe")
    return detect_server(caller)


def _check_typesafe(resolved: ResolvedRoleEndpoint, caller: EndpointCaller) -> EndpointTestResult:
    """The role test for TypeSafe: the model listing, then one tiny choice question."""
    from ..clients.labelers.typesafe import ALIASES, PATH, list_models

    common: dict[str, Any] = {
        "role": resolved.role,
        "server_kind": "typesafe",
        "resident_model": None,
        "lease_supported": False,
        "lease_state": None,
        "queue": None,
    }
    try:
        names = list_models(caller)
        caller.call(
            "POST",
            PATH,
            body={
                "state": "Test",
                "model": resolved.model_id,
                "questions": {
                    "t": {
                        "type": "choice",
                        "instructions": "Test",
                        "criteria": {"a": None, "b": None},
                    }
                },
            },
            purpose="scoring",
            openai=False,
            etiquette=False,
        )
    except EndpointCallError as exc:
        return EndpointTestResult(
            **common,
            reachable=not isinstance(exc, EndpointUnreachable),
            model_listed=None,
            protocol_ok=False if not isinstance(exc, EndpointUnreachable) else None,
            error_code=exc.code,
            message=exc.message,
        )
    # Versioned ids are accepted without being listed (``/models.md``), so only an alias that is
    # missing from the listing counts as "not listed".
    listed = resolved.model_id in names or resolved.model_id not in ALIASES
    return EndpointTestResult(
        **common,
        reachable=True,
        model_listed=listed,
        protocol_ok=True,
        error_code=None,
        message=f"{resolved.model_id} answers on {resolved.base_url} (TypeSafe).",
    )


def check(resolved: ResolvedRoleEndpoint, caller: EndpointCaller) -> EndpointTestResult:
    """The "Test endpoint" result for a role: reachable, listed, protocol, miServer and lease."""
    if resolved.protocol == "typesafe_systemone":
        return _check_typesafe(resolved, caller)
    try:
        info = detect_server(caller)
        listed = _listed(caller, info, resolved.model_id)
    except EndpointCallError as exc:
        return EndpointTestResult(
            role=resolved.role,
            reachable=not isinstance(exc, EndpointUnreachable),
            model_listed=None,
            protocol_ok=None,
            server_kind=None,
            resident_model=None,
            lease_supported=None,
            lease_state=None,
            queue=None,
            error_code=exc.code,
            message=exc.message,
        )
    resident = info.resident.name if info.resident is not None else None
    lease_state = None
    if info.is_millm:
        lease_state = (
            "not served"
            if not info.lease_supported
            else (
                f"held by {info.lease.get('holder')} until {info.lease.get('expires_at')}"
                if info.lease
                else "free"
            )
        )
    common: dict[str, Any] = {
        "role": resolved.role,
        "reachable": True,
        "model_listed": listed,
        "server_kind": info.kind,
        "resident_model": resident,
        "lease_supported": info.lease_supported if info.is_millm else False,
        "lease_state": lease_state,
        "queue": info.queue,
    }
    if info.is_millm and resident != resolved.model_id:
        return EndpointTestResult(
            **common,
            protocol_ok=None,
            error_code="MODEL_NOT_LOADED",
            message=(
                f"{resolved.model_id} is not loaded in miServer ({resident or 'nothing'} is). "
                f"Load {resolved.model_id} in miServer, then test again."
            ),
        )
    try:
        _minimal_request(caller, resolved.protocol, resolved.model_id)
    except ModelNotResident as exc:
        return EndpointTestResult(
            **common, protocol_ok=None, error_code="MODEL_NOT_LOADED", message=exc.message
        )
    except EndpointCallError as exc:
        code = (
            exc.code
            if exc.code.startswith(("ENDPOINT_", "PROTOCOL_"))
            else ("PROTOCOL_UNSUPPORTED")
        )
        return EndpointTestResult(**common, protocol_ok=False, error_code=code, message=exc.message)
    return EndpointTestResult(
        **common,
        protocol_ok=True,
        error_code=None,
        message=f"{resolved.model_id} answers on {resolved.base_url} ({info.kind}).",
    )
