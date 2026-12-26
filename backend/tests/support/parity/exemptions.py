"""Code-backed exemptions of the UI/MCP parity guard (ENH-014 PW0 Q-B1 (a), Q-B2 (a), FR-11 to FR-15).

Each record says why ONE side of ONE write route need not exist, and its backing is CHECKED by
behaviour in ``tests/unit/test_ui_mcp_parity_guard.py``:

- ``OPERATOR_ONLY``: driven through the live app with ``X-Dataworks-Agent``: the 403 and its code,
  the service function never called, no row changed (``TestOperatorOnlyIsDriven``).
- ``INTERNAL``: the caller is shown making the call: a mounted entry of the UI call index, or an AST
  resolution of a Python caller, in this repository or a sibling (``TestInternalCallers``).
- ``COVERED``: both routes driven with the shared service function replaced by a recorder; one
  call each, equal arguments (``TestCoveredTwins``; BRD D13 keeps aliases in use as tested
  equivalents).
- ``DECISION``: resolves to a dated row of the PADR's "Parity decisions" table that names the route
  (``TestDecisionsResolve``; source-only, it skips loudly on the mirror).

**Migrated from ``tests/support/mcp_ledger.py`` ``ROUTE_EXEMPT``** (Q-B4 (a), FR-19): every
write-route entry of that dictionary is here or in ``baseline.py``; read routes stayed there. The
reason strings the sweep (``reviews/2026-11-29_ui-mcp-parity-sweep.md`` in the suite repository)
re-judged as no reason at all ("housekeeping", "stays in the UI") became baseline rows.

A sweep row is cited as ``sweep miDataworks <n>``.
"""

from __future__ import annotations

from tests.support.parity.records import (
    Covered,
    Decision,
    Exemption,
    Internal,
    OperatorOnly,
)

_APR = "apr_000000000000000000000001"
_SHA = "a" * 64
_FE = "miDataworks:frontend/src/api/drafts.ts"


def _op(method: str, path: str, backing: OperatorOnly, reason: str, source: str) -> Exemption:
    return Exemption(method, path, None, "mcp", "OPERATOR_ONLY", backing, reason, source)


_CL = "mdw_cl_AAAAAAAAAAAAAAAAAAAAAA"
_ENH015 = "ENH-015 FR-17 (BR-10): connected clients are the operator's, UI only; no MCP tool"

EXEMPTIONS: tuple[Exemption, ...] = (
    # ---- OPERATOR_ONLY: the route refuses an agent in code; its MCP side must not exist ----------
    # ENH-015 FR-17: the Connected clients page. Listing, revoking and issuing a per-client key
    # refuse the agent header (403 agent_forbidden) and have no MCP tool, by decision (BR-10).
    _op(
        "POST",
        "/api/v1/mcp-clients/{}/revoke",
        OperatorOnly(
            "agent_forbidden",
            f"/api/v1/mcp-clients/{_CL}/revoke",
            None,
            "src.services.mcp_auth.service:revoke_client",
        ),
        _ENH015 + " (revoke).",
        "BRD D3 of BRD-SUITE-MCPAUTH-001 (ENH-015 BR-10, FPRD FR-17)",
    ),
    _op(
        "POST",
        "/api/v1/mcp-clients/keys",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/mcp-clients/keys",
            {"name": "agent-made"},
            "src.services.mcp_auth.service:issue_key",
        ),
        _ENH015 + " (per-client key, D8).",
        "BRD D3 of BRD-SUITE-MCPAUTH-001 (ENH-015 BR-10, FPRD FR-17)",
    ),
    _op(
        "POST",
        "/api/v1/approvals/approve-batch",
        OperatorOnly(
            "AGENT_CANNOT_DECIDE",
            "/api/v1/approvals/approve-batch",
            {"approval_ids": [_APR], "kind": "settings"},
            "src.services.approval_service:ApprovalService.approve",
        ),
        "Agents never decide approvals (C6, ENH-006 D79); refused at REST.",
        "sweep miDataworks 2",
    ),
    _op(
        "POST",
        "/api/v1/approvals/{}/approve",
        OperatorOnly(
            "AGENT_CANNOT_DECIDE",
            f"/api/v1/approvals/{_APR}/approve",
            None,
            "src.services.approval_service:ApprovalService.approve",
        ),
        "Agents never decide approvals (C6); refused at REST.",
        "sweep miDataworks 3",
    ),
    _op(
        "POST",
        "/api/v1/approvals/{}/reject",
        OperatorOnly(
            "AGENT_CANNOT_DECIDE",
            f"/api/v1/approvals/{_APR}/reject",
            {"reason": "no"},
            "src.services.approval_service:ApprovalService.reject",
        ),
        "Agents never decide approvals (C6); refused at REST.",
        "sweep miDataworks 5",
    ),
    _op(
        "POST",
        "/api/v1/code-rules/approvals/{}/approve",
        OperatorOnly(
            "agent_forbidden",
            f"/api/v1/code-rules/approvals/{_SHA}/approve",
            {"reason": "reviewed"},
            "src.api.v1.endpoints.code_rules:_decide",
        ),
        "Approving operator code again is the operator's (P-09, FR-018.30).",
        "sweep miDataworks 14",
    ),
    _op(
        "POST",
        "/api/v1/code-rules/approvals/{}/revoke",
        OperatorOnly(
            "agent_forbidden",
            f"/api/v1/code-rules/approvals/{_SHA}/revoke",
            {"reason": "withdrawn"},
            "src.api.v1.endpoints.code_rules:_decide",
        ),
        "Revoking operator code is the operator's (P-09, FR-018.30).",
        "sweep miDataworks 15",
    ),
    _op(
        "DELETE",
        "/api/v1/endpoint-roles/{}/keys",
        OperatorOnly(
            "AGENT_FORBIDDEN",
            "/api/v1/endpoint-roles/judge/keys?origin=http%3A%2F%2Fjudge.example",
            None,
            "src.services.endpoint_role_service:EndpointRoleService.delete_key",
        ),
        "Deleting a stored API key is the operator's (operator directive 2026-10-20).",
        "sweep miDataworks 52",
    ),
    # ENH-014 D1b (Q-PW2-2 (a), FR-PW2.39): the api_key FIELD of the endpoint-role PUT is the
    # operator's alone; an agent body carrying a real key is refused 403 agent_forbidden in the
    # gate's before hook and the route body. The rest of the PUT keeps its MCP side
    # (dataworks_propose_endpoint_role files config_write).
    Exemption(
        "PUT",
        "/api/v1/endpoint-roles/{}",
        "api_key",
        "mcp",
        "OPERATOR_ONLY",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/endpoint-roles/judge",
            {
                "protocol": "openai_chat",
                "base_url": "http://judge.example:8000",
                "model_id": "m",
                "api_key": "sk-parity-dummy-not-a-key",
            },
            "src.services.endpoint_role_service:EndpointRoleService.update",
        ),
        "An agent never hands miDataworks an API key (BRD D1, D1b); the operator enters it on the "
        "Settings screen. dataworks_set_endpoint_key was retired.",
        "sweep miDataworks 138; ENH-014 D1b",
    ),
    _op(
        "POST",
        "/api/v1/model-terms/{}/notes",
        OperatorOnly(
            "agent_not_allowed",
            "/api/v1/model-terms/model-1/notes",
            {"training_on_outputs": "permits", "text": "terms read"},
            "src.api.v1.endpoints.model_terms:resolve_who",
        ),
        "A terms note can unlock a public push (008 T16, S3-08); the operator's alone.",
        "sweep miDataworks 85",
    ),
    _op(
        "POST",
        "/api/v1/operators/allowlist",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/operators/allowlist",
            {
                "distribution": "pkg",
                "distribution_version": "1.0",
                "entry_point": "pkg.op",
                "reason": "trusted",
            },
            "src.api.v1.endpoints.operators:_write_allowlist",
        ),
        "Agents are read-only on the operator allowlist (P-09).",
        "sweep miDataworks 86",
    ),
    _op(
        "POST",
        "/api/v1/operators/allowlist/revoke",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/operators/allowlist/revoke",
            {
                "distribution": "pkg",
                "distribution_version": "1.0",
                "entry_point": "pkg.op",
                "reason": "withdrawn",
            },
            "src.api.v1.endpoints.operators:_write_allowlist",
        ),
        "Agents are read-only on the operator allowlist (P-09).",
        "sweep miDataworks 87",
    ),
    _op(
        "POST",
        "/api/v1/purge",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/purge",
            {"items": [{"kind": "dataset", "id": "ds_1"}]},
            "src.services.purge_service:purge_many",
        ),
        "Permanent delete is the operator's (operator decision 2026-10-20).",
        "sweep miDataworks 95",
    ),
    _op(
        "POST",
        "/api/v1/purge/plan",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/purge/plan",
            {"items": [{"kind": "dataset", "id": "ds_1"}]},
            "src.services.purge_service:plan_many",
        ),
        "Permanent delete is the operator's (operator decision 2026-10-20).",
        "sweep miDataworks 96",
    ),
    _op(
        "POST",
        "/api/v1/purge/{}/{}",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/purge/dataset/ds_1",
            {"reason": "gone"},
            "src.services.purge_service:purge",
        ),
        "Permanent delete is the operator's (operator decision 2026-10-20).",
        "sweep miDataworks 97",
    ),
    _op(
        "PUT",
        "/api/v1/settings/pin",
        OperatorOnly(
            "AGENT_FORBIDDEN",
            "/api/v1/settings/pin",
            {"pin": "482913"},
            "src.api.v1.endpoints.settings_pin:_record",
        ),
        "The Settings PIN is the operator's lock (operator directive 2026-10-20).",
        "sweep miDataworks 129",
    ),
    _op(
        "POST",
        "/api/v1/settings/pin/remove",
        OperatorOnly(
            "AGENT_FORBIDDEN",
            "/api/v1/settings/pin/remove",
            {"current_pin": "482913"},
            "src.api.v1.endpoints.settings_pin:_record",
        ),
        "The Settings PIN is the operator's lock (operator directive 2026-10-20).",
        "sweep miDataworks 130",
    ),
    _op(
        "POST",
        "/api/v1/settings/pin/session",
        OperatorOnly(
            "AGENT_FORBIDDEN",
            "/api/v1/settings/pin/session",
            {"pin": "482913"},
            "src.core.settings_pin:stored_hash",
        ),
        "The Settings PIN is the operator's lock (operator directive 2026-10-20).",
        "sweep miDataworks 131",
    ),
    _op(
        "POST",
        "/api/v1/sources/{}/session-data",
        OperatorOnly(
            "agent_forbidden",
            "/api/v1/sources/src_1/session-data",
            {"session_data": True},
            "src.services.sources.source_service:set_session_data",
        ),
        "The session-data mark is the operator's (015 D56).",
        "sweep miDataworks 150",
    ),
    # ---- INTERNAL: called by code, not an operator action -------------------------------------
    # BRD D8: the recipe-draft routes are the guided New-dataset screen's autosave; an agent writes
    # the recipe itself with dataworks_save_recipe / dataworks_revise_recipe.
    Exemption(
        "POST",
        "/api/v1/recipe-drafts",
        None,
        "mcp",
        "INTERNAL",
        Internal(f"{_FE}:draftsApi.create", "ui-index"),
        "Autosave state of the guided New-dataset screen (FR-002.18, FR-002.48).",
        "sweep miDataworks 98; BRD D8",
    ),
    Exemption(
        "DELETE",
        "/api/v1/recipe-drafts/{}",
        None,
        "mcp",
        "INTERNAL",
        Internal(f"{_FE}:draftsApi.remove", "ui-index"),
        "Autosave state of the guided New-dataset screen (FR-002.18, FR-002.48).",
        "sweep miDataworks 99; BRD D8",
    ),
    Exemption(
        "PUT",
        "/api/v1/recipe-drafts/{}",
        None,
        "mcp",
        "INTERNAL",
        Internal(f"{_FE}:draftsApi.update", "ui-index"),
        "Autosave state of the guided New-dataset screen (FR-002.18, FR-002.48).",
        "sweep miDataworks 100; BRD D8",
    ),
    Exemption(
        "POST",
        "/api/v1/recipe-drafts/{}/save",
        None,
        "mcp",
        "INTERNAL",
        Internal(f"{_FE}:draftsApi.save", "ui-index"),
        "Turns the screen's draft into a recipe revision; agents save recipes with "
        "dataworks_save_recipe and dataworks_revise_recipe.",
        "sweep miDataworks 101; BRD D8",
    ),
    # miForge's application API (006 FTDD 5.6, R-03.41): miForge posts review candidates.
    Exemption(
        "POST",
        "/api/v1/review-queues/{}/candidates",
        None,
        "ui",
        "INTERNAL",
        Internal(
            "miForge:backend/src/clients/midataworks.py:MiDataworksClient.post_candidates", "ast"
        ),
        "Application API for miForge (R-03.41): its review binding posts the candidates.",
        "sweep miDataworks 115",
    ),
    Exemption(
        "POST",
        "/api/v1/review-queues/{}/candidates",
        None,
        "mcp",
        "INTERNAL",
        Internal(
            "miForge:backend/src/clients/midataworks.py:MiDataworksClient.post_candidates", "ast"
        ),
        "Application API for miForge (R-03.41): its review binding posts the candidates.",
        "sweep miDataworks 115",
    ),
    # ---- DECISION: BRD D10, upload URLs stay internal (PADR Parity decisions PD-1) ------------
    Exemption(
        "POST",
        "/api/v1/sources/upload-url",
        None,
        "ui",
        "DECISION",
        Decision("PD-1"),
        "Agent byte plumbing (G-3): the UI uploads the same files through POST /sources/uploads.",
        "sweep miDataworks 145; BRD D10",
    ),
    Exemption(
        "PUT",
        "/api/v1/uploads/{}",
        None,
        "ui",
        "DECISION",
        Decision("PD-1"),
        "The agent's own PUT to the signed URL from POST /sources/upload-url; the token is the "
        "authorisation.",
        "sweep miDataworks 152; BRD D10",
    ),
    Exemption(
        "PUT",
        "/api/v1/uploads/{}",
        None,
        "mcp",
        "DECISION",
        Decision("PD-1"),
        "The bytes never pass through MCP: the agent PUTs the file to the signed URL "
        "dataworks_get_upload_url returns.",
        "sweep miDataworks 152; BRD D10",
    ),
    # ---- COVERED: a twin route has the side and reaches the same service function -----------
    Exemption(
        "POST",
        "/api/v1/detector-sends/{}/cancel",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/jobs/{}/cancel",
            "src.services.job_service:JobService.cancel",
            ("job_id",),
            "send_cancel",
        ),
        "Alias of job cancel: dataworks_cancel_job reaches the same cancellation.",
        "sweep miDataworks 30; BRD D13",
    ),
    Exemption(
        "POST",
        "/api/v1/generation-runs/{}/cancel",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/jobs/{}/cancel",
            "src.services.job_service:JobService.cancel",
            ("job_id",),
            "generation_cancel",
        ),
        "Alias of job cancel: dataworks_cancel_job reaches the same cancellation.",
        "sweep miDataworks 62; BRD D13",
    ),
    Exemption(
        "POST",
        "/api/v1/label-runs/{}/cancel",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/jobs/{}/cancel",
            "src.services.job_service:JobService.cancel",
            ("job_id",),
            "label_cancel",
        ),
        "Alias of job cancel: dataworks_cancel_job reaches the same cancellation.",
        "sweep miDataworks 75; BRD D13",
    ),
    Exemption(
        "POST",
        "/api/v1/recipes/import",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/recipes",
            "src.services.recipe_service:_add_revision",
            ("digest",),
            "recipe_import",
        ),
        "Multipart file upload; dataworks_save_recipe creates the same recipe from its body.",
        "sweep miDataworks 103",
    ),
    Exemption(
        "POST",
        "/api/v1/recipes/{}/build",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/versions",
            "src.services.version_build_service:request_build",
            ("req.dataset_id", "req.recipe_revision_id", "req.seed"),
            "recipe_build",
        ),
        "Alias of POST /versions with the recipe pre-filled; dataworks_build_version carries "
        "the same gate.",
        "sweep miDataworks 106; BRD D13",
    ),
    Exemption(
        "POST",
        "/api/v1/rubrics/import",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/rubrics",
            "src.services.decision_template_service:_insert_rubric",
            ("name", "body"),
            "rubric_import",
        ),
        "File upload of an exported rubric; dataworks_save_rubric creates the same rubric.",
        "sweep miDataworks 119",
    ),
    Exemption(
        "POST",
        "/api/v1/decision-templates/import",
        None,
        "mcp",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/decision-templates",
            "src.services.decision_template_service:_insert_template",
            ("name", "body"),
            "template_import",
        ),
        "File upload of an exported template; dataworks_save_template creates the same template.",
        "sweep miDataworks 28",
    ),
    Exemption(
        "POST",
        "/api/v1/purge/{}/{}",
        None,
        "ui",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/purge",
            "src.services.purge_service:purge",
            ("kind", "entity_id"),
            "purge_one",
        ),
        "The UI purges through the batch route, which purges each item through the same path.",
        "sweep miDataworks 97",
    ),
    Exemption(
        "POST",
        "/api/v1/recipes/{}/revisions/lower-floor",
        None,
        "ui",
        "COVERED",
        Covered(
            "POST",
            "/api/v1/recipes/{}/revisions",
            "src.services.recipe_service:revise",
            ("recipe_id", "body"),
            "lower_floor",
        ),
        "The operator lowers a floor through the plain revise, which refuses only an agent "
        "(recipe_service.revise); this route is the agent's approval-gated path (train D4).",
        "sweep miDataworks 109",
    ),
)
