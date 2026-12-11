"""The label-run preflight's marked-data check (ENH-011 DW-2), registered into 005's registry
(``label_run_preflight.PREFLIGHT_CHECKS``) by ``label_run_preflight_registrations``.

A plan refuses ``409 SENSITIVE_DATA_EXTERNAL_ENDPOINT`` before it queues when the run would send
rows of a marked version to an external endpoint, for EVERY label-run kind. For the classifier and
the judge the resolver refuses first (``endpoint_resolver.resolve_async``, ``data=``); the
probe-verdict and feature-tag plans call miServer at the deployment's address without the
resolver, so this check is their refusal. An operator override for exactly this start passes
(unspent; the start spends it). Only this module registers it, so the registration line is the
wiring a reachability test removes.
"""

from __future__ import annotations

from .endpoint_data_guard import RowsOf, SensitiveDataExternalEndpoint, require_local_for
from .label_run_preflight import PreflightContext, PreflightRefused, register


def check_endpoint_locality(context: PreflightContext) -> None:
    from .endpoint_resolver import ResolvedRoleEndpoint

    data = RowsOf(
        "label_run",
        (context.input_version_id,),
        request=context.request,
        defer_spend=True,
    )
    resolved = ResolvedRoleEndpoint(
        context.role, context.protocol, context.base_url, context.model_id
    )
    try:
        require_local_for(data, resolved)
    except SensitiveDataExternalEndpoint as refused:
        raise PreflightRefused(
            refused.code, refused.message, dict(refused.details), status_code=409
        ) from None


register(check_endpoint_locality)
