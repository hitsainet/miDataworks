"""ENH-011 DW-2 review (train D1, 2026-11-28): what the override route refuses to grant.

Review controls D35 (the "nothing marked" half of ``OVERRIDE_NOT_NEEDED`` removed) and D28 (an
approved filing whose approval names no operator) survived the DW-2 suite; these pin them.
Recorded in ``0xcc/reviews/train_d1_review_2026-11-28.md``.
"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select

from src.core.agent_origin import EXECUTORS, Actor
from src.core.clock import utc_now
from src.core.database import async_session_factory, sync_session_factory
from src.core.errors import AppError
from src.models.approval import Approval
from src.models.endpoint_override import EndpointOverride
from src.schemas.endpoint_overrides import EndpointOverrideRequest
from tests.integration.endpoint_locality.helpers import error_of, make_version
from tests.support.labeling_fixtures import Labeling, set_operator, set_role

AGENT = {"X-Dataworks-Agent": "agent:claude"}


def _counts() -> tuple[int, int]:
    with sync_session_factory()() as db:
        return (
            int(db.execute(select(func.count()).select_from(EndpointOverride)).scalar_one()),
            int(db.execute(select(func.count()).select_from(Approval)).scalar_one()),
        )


def _args(version_id: str) -> dict:
    return {
        "entry": "label_run",
        "role": "classifier",
        "version_ids": [version_id],
        "source_ids": [],
        "declared": [],
        "request": {"input_version_id": version_id},
        "reason": "review: nothing here is marked",
    }


@pytest.mark.parametrize("headers", [{}, AGENT], ids=["operator", "agent"])
async def test_an_override_for_unmarked_data_on_an_external_endpoint_is_not_needed(
    client: httpx.AsyncClient, labeling: Labeling, headers: dict[str, str]
) -> None:
    """D35: the endpoint is external, but nothing the run reads is marked, so the run would not be
    refused: the operator is never asked (no approval) and nothing is granted."""
    set_operator()
    set_role("classifier")  # millm.test: external with the default empty allow-list
    for kw in ({"sensitivity": "not_sensitive"}, {}):
        version_id = make_version(labeling.data_dir, ["a", "b"], **kw)  # type: ignore[arg-type]
        filed = await client.post(
            "/api/v1/endpoint-overrides", json=_args(version_id), headers=headers
        )
        assert filed.status_code == 409, filed.text
        error = error_of(filed)
        assert error["code"] == "OVERRIDE_NOT_NEEDED" and error["details"]["locality"] == "external"
    assert _counts() == (0, 0)


async def test_an_approved_filing_whose_approval_names_no_operator_grants_nothing(
    labeling: Labeling,
) -> None:
    """D28: the approval executor's call names its approval; one with no decider (or none at all)
    is refused ``approval_mismatch`` and writes no override."""
    set_operator()
    set_role("classifier")
    version_id = make_version(labeling.data_dir, ["a", "b"], floor="private_only")
    # by its key: other tests register executors of their own for the same action
    executor = EXECUTORS["src.api.v1.endpoints.endpoint_overrides.request_endpoint_override"]
    body = EndpointOverrideRequest.model_validate(_args(version_id))
    async with async_session_factory()() as db:
        undecided = Approval(
            id="ap_review_undecided",
            action="external_endpoint_override",
            target="endpoint-overrides",
            status="pending",
            requested_by="agent:claude",
            summary="review fixture",
            payload={},
            request_digest="sha256:" + "0" * 64,
            expires_at=utc_now() + timedelta(hours=1),
        )
        db.add(undecided)
        await db.commit()
        for approval_id in ("ap_review_missing", "ap_review_undecided"):
            actor = Actor(origin="agent", agent="agent:claude", approval_id=approval_id)
            with pytest.raises(AppError) as caught:
                await executor.fn(body=body, db=db, actor=actor)
            assert caught.value.code == "approval_mismatch"
            await db.rollback()
    assert _counts()[0] == 0
