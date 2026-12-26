"""Category ``settings``: masked settings, keyless endpoint-role proposals, and the runtime
environment settings (feature 012: read them; change or reset one through approval).

No tool takes, changes or clears a secret (ENH-014 D1/D1b, 2026-11-30): the Hugging Face token and
endpoint API keys are the operator's alone, on the Settings screen, and REST refuses an agent's
secret write in code. ``dataworks_set_hf_token``, ``dataworks_set_endpoint_key`` and
``dataworks_delete_setting`` were retired. The operator's own name (``operator_name``) has no tool:
it is the operator's "who" (C5), refused at REST for agents.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..client import DataworksClient, DataworksError
from ..context import READ, Page, ToolContext
from ..health_gate import gated_call

#: A Settings field name as the routes take it (lower snake case).
_SETTING_KEY = Field(
    description="The setting's key, as dataworks_get_environment lists it (for example "
    "endpoint_http_timeout_seconds).",
    min_length=1,
    max_length=128,
    pattern=r"^[a-z][a-z0-9_]*$",
)
_REASON = Field(description="Why, kept in the settings history (optional).", max_length=500)


def register(mcp: MCPServer, client: DataworksClient, ctx: ToolContext) -> None:
    gate = ctx.gate

    @mcp.tool()
    async def dataworks_get_settings() -> Any:
        """Every setting an agent may read. Secrets are masked; the operator's name is withheld."""
        return await gated_call(gate, READ, lambda: client.get("/settings"))

    @mcp.tool()
    async def dataworks_propose_endpoint_role(
        role: Annotated[
            Literal["classifier", "judge", "generation", "embeddings"],
            Field(description="The endpoint role to change."),
        ],
        model_id: Annotated[
            str | None,
            Field(
                description="The model the role should use (as its server lists it: "
                "dataworks_fetch_models). Omit to keep the current one.",
                min_length=1,
                max_length=255,
            ),
        ] = None,
        base_url: Annotated[
            str | None,
            Field(
                description="The role's server URL (http:// or https://). Omit to keep it. A "
                "stored key goes only to the server it was entered for, so a move uses the key "
                "kept for the new server, if any; no key is sent by this tool.",
                min_length=1,
                max_length=2048,
            ),
        ] = None,
        protocol: Annotated[
            str | None,
            Field(
                description="The wire protocol (dataworks_list_endpoint_roles shows the current "
                "one). Omit to keep it.",
                min_length=1,
                max_length=64,
            ),
        ] = None,
        use_mode: Annotated[
            Literal["own", "same_as_classifier", "none"] | None,
            Field(description="judge only: own endpoint, same as classifier, or none."),
        ] = None,
        inherit_from_judge: Annotated[
            bool | None,
            Field(description="generation and embeddings only: use the judge's endpoint."),
        ] = None,
        price_per_call_usd: Annotated[
            float | None,
            Field(description="US dollars per call, up to six decimals. Omit to keep it.", ge=0),
        ] = None,
        clear_price: Annotated[
            bool, Field(description="Remove the stored price (the role then counts as paid).")
        ] = False,
    ) -> Any:
        """Propose a change to an endpoint role (its model, server, protocol, Use setting or
        price) for the operator to approve: files a config_write approval and returns
        {"approval_id", "status": "pending", "approval": {...}, "next_steps": [...]}; poll
        dataworks_get_approval_status. Nothing changes until the operator approves. Fields you
        omit keep the role's current values (read first, then the whole configuration is sent,
        as the route replaces it). This tool never sends or returns an API key: stored keys are
        kept as they are (only the operator sets one, on the Settings screen). A change the route would refuse
        (an unknown protocol, a Use setting or inheritance the role does not have, a URL that is
        not http(s)) is refused at once and files nothing."""
        given = {
            "model_id": model_id,
            "base_url": base_url,
            "protocol": protocol,
            "use_mode": use_mode,
            "inherit_from_judge": inherit_from_judge,
        }
        if (
            all(v is None for v in given.values())
            and price_per_call_usd is None
            and not clear_price
        ):
            raise DataworksError(
                422,
                "NO_CHANGE_NAMED",
                "Name at least one change (model_id, base_url, protocol, use_mode, "
                "inherit_from_judge, price_per_call_usd or clear_price); nothing was filed.",
            )
        if clear_price and price_per_call_usd is not None:
            raise DataworksError(
                422,
                "PRICE_AND_CLEAR_PRICE",
                "Give price_per_call_usd or clear_price, not both; nothing was filed.",
            )

        async def propose() -> Any:
            current = await client.get(f"/endpoint-roles/{role}")
            current = current if isinstance(current, dict) else {}
            body: dict[str, Any] = {
                field: (value if value is not None else current.get(field))
                for field, value in given.items()
            }
            body["inherit_from_judge"] = bool(body["inherit_from_judge"])
            body["use_mode"] = body["use_mode"] or "own"
            # No api_key, ever: absent keeps every stored key (route: null leaves them).
            if price_per_call_usd is not None:
                body["price_per_call_usd"] = price_per_call_usd
            if clear_price:
                body["clear_price"] = True
            return await client.put(f"/endpoint-roles/{role}", json_body=body)

        return await gated_call(gate, READ, propose)

    @mcp.tool()
    async def dataworks_get_environment() -> Any:
        """Every environment setting with the value in force, the environment's value, where the
        value comes from (env or override), when a change takes effect, and whether an agent may
        change it; plus the last 50 changes. Groups: runtime (changeable while miDataworks runs),
        restart (needs the backend pod restarted), approval_rule (deployment configuration, read-
        only) and environment (read-only). Secrets are shown only as set or not set."""
        return await gated_call(gate, READ, lambda: client.get("/settings/environment"))

    @mcp.tool()
    async def dataworks_list_math_fix_reruns(
        kind: Annotated[
            str | None,
            Field(
                description="Only this kind of artifact (for example calibration_record, "
                "leakage_report, wording_figure); omit for every kind.",
                max_length=64,
            ),
        ] = None,
        page: Page = 1,
        limit: Annotated[
            int, Field(description="At most this many items on one page.", ge=1, le=200)
        ] = 50,
    ) -> Any:
        """Every stored result computed before an ENH-018 math fix (calibration records, manifest
        calibration entries, aggregate label runs, same-family judge runs, leakage, contamination
        and J-Lens overlap reports, old operator versions, wording figures, detector agreement
        reports). Each item names its fix ids, the method it was computed with and the one a
        re-run uses now, and the action that computes it again: the screen and the tool with its
        arguments. Nothing is recomputed by reading this list."""
        return await gated_call(
            gate,
            READ,
            lambda: client.get("/math-fixes/reruns", kind=kind, page=page, limit=limit),
        )

    @mcp.tool()
    async def dataworks_get_thresholds(
        module: Annotated[
            str | None,
            Field(
                description="Only the constants of this module (for example "
                "services.calibration.constants); omit for all.",
                max_length=128,
            ),
        ] = None,
    ) -> Any:
        """The threshold register: every gate constant with the value the code holds now, what it
        gates, and its source (a paper with arXiv id and page, an operator decision, derived, or
        to be measured by a named experiment). Provisional bars the operator approved carry
        source ref Q-OP-21."""
        return await gated_call(gate, READ, lambda: client.get("/thresholds", module=module))

    @mcp.tool()
    async def dataworks_set_environment(
        key: Annotated[str, _SETTING_KEY],
        value: Annotated[
            str,
            Field(
                description="The new value as text: a number, true or false, an address, or an "
                "empty string for 'not set' where the setting allows it.",
                max_length=4096,
            ),
        ],
        reason: Annotated[str | None, _REASON] = None,
    ) -> Any:
        """Change a runtime environment setting (group runtime, agent_writable true). ALWAYS waits
        for the operator's approval when called by an agent (config_write): returns
        {"approval_id", "status": "pending", ...}. The value is checked against the setting's
        bounds before anything is queued (422 INVALID_SETTING_VALUE). Operator-only settings
        (miServer and miWorkbench addresses, the steering switch) are refused (403 AGENT_FORBIDDEN);
        other groups are not writable here (422 NOT_RUNTIME_WRITABLE)."""
        body: dict[str, Any] = {"value": value}
        if reason:
            body["reason"] = reason
        return await gated_call(gate, READ, lambda: client.put(f"/settings/{key}", json_body=body))

    @mcp.tool()
    async def dataworks_reset_environment(
        key: Annotated[str, _SETTING_KEY],
        reason: Annotated[str | None, _REASON] = None,
    ) -> Any:
        """Return a runtime environment setting to its environment value (removes the
        override). ALWAYS waits for the operator's approval when called by an agent
        (config_write). A setting with no override is a 404 SETTING_NOT_SET."""
        return await gated_call(
            gate, READ, lambda: client.delete(f"/settings/{key}", reason=reason)
        )
