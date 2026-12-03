"""ENH-011 DW-2 review (train D1, 2026-11-28): the bounds of one override, held at the guard itself.

An override lets exactly ONE run through, to the host and role the operator saw. Four lines hold
that, and the DW-2 suite stayed green with each of them broken (review controls D10 to D13,
``0xcc/reviews/train_d1_review_2026-11-28.md``):

- ``spend``'s conditional UPDATE (``status == "granted"``): a used override cannot be spent again,
  so two starts racing on one plan cannot both pass (D10);
- a run's later check passes by the override it used only for the SAME host and role: a run whose
  role is repointed at another external host after its start is refused at execution (D11, D12);
- an entry that does not defer (a sample, a preview) spends the override at once, so a second
  identical call is refused (D13).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.database import sync_session_factory
from src.core.ids import new_id
from src.models.endpoint_override import EndpointOverride
from src.services.endpoint_data_guard import (
    RowsOf,
    SensitiveDataExternalEndpoint,
    request_digest,
    require_local_for,
    spend,
)
from src.services.endpoint_resolver import ResolvedRoleEndpoint
from tests.integration.endpoint_locality.helpers import make_version

EXTERNAL = ResolvedRoleEndpoint("classifier", "openai_scoring", "https://api.example.test/v1", "m")
OTHER_HOST = ResolvedRoleEndpoint(
    "classifier", "openai_scoring", "https://other.example.test/v1", "m"
)
OTHER_ROLE = ResolvedRoleEndpoint("judge", "openai_chat", "https://api.example.test/v1", "m")


@pytest.fixture
def marked(clean_db: None, data_dir: Path) -> str:
    return make_version(data_dir, ["a", "b"], floor="private_only")


def _override(
    version_id: str,
    *,
    entry: str,
    request: dict,
    status: str = "granted",
    used_ref: str | None = None,
    role: str = "classifier",
    host: str = "api.example.test",
) -> str:
    from src.core.clock import utc_now

    row_id = new_id("eo")
    with sync_session_factory()() as db:
        db.add(
            EndpointOverride(
                id=row_id,
                status=status,
                entry=entry,
                role=role,
                host=host,
                base_url=f"https://{host}/v1",
                locality_basis="not_allow_listed",
                version_ids=[version_id],
                source_ids=[],
                markings=[{"version_id": version_id, "marking": "private_only"}],
                request=request,
                request_digest=request_digest(entry, role, host, [version_id], [], [], request),
                reason="review fixture",
                requested_by="operator",
                approved_by="operator",
                used_ref=used_ref,
                used_at=utc_now() if status == "used" else None,
            )
        )
        db.commit()
    return row_id


def _status(row_id: str) -> tuple[str, str | None]:
    with sync_session_factory()() as db:
        row = db.get(EndpointOverride, row_id)
        assert row is not None
        return row.status, row.used_ref


def test_an_override_is_spent_once_and_never_again(marked: str) -> None:
    """D10: the second spend of one override answers False and leaves the first run's reference."""
    row_id = _override(marked, entry="label_run", request={"input_version_id": marked})
    assert spend(row_id, "label_run:first") is True
    assert _status(row_id) == ("used", "label_run:first")
    assert spend(row_id, "label_run:second") is False
    assert _status(row_id) == ("used", "label_run:first")


def test_a_run_passes_by_its_used_override_only_to_the_host_and_role_it_was_granted(
    marked: str,
) -> None:
    """D11, D12: the run's execution check, after its start spent the override."""
    _override(
        marked,
        entry="label_run",
        request={"input_version_id": marked},
        status="used",
        used_ref="label_run:r1",
    )
    data = RowsOf("label_run", (marked,), run_ref="label_run:r1")
    # positive control: the same run, host and role pass by the override it used
    assert require_local_for(data, EXTERNAL).override is not None
    # the role repointed at another external host after the start: refused
    with pytest.raises(SensitiveDataExternalEndpoint):
        require_local_for(data, OTHER_HOST)
    # another role reading the same run's rows: refused
    with pytest.raises(SensitiveDataExternalEndpoint):
        require_local_for(data, OTHER_ROLE)
    # another run: refused
    with pytest.raises(SensitiveDataExternalEndpoint):
        require_local_for(RowsOf("label_run", (marked,), run_ref="label_run:r2"), EXTERNAL)


def test_an_entry_that_does_not_defer_spends_at_once_and_a_second_call_is_refused(
    marked: str,
) -> None:
    """D13: "Try it on a sample" is its own run; its override is used by the call that passes."""
    request = {"input_version_id": marked, "rows": 5}
    row_id = _override(marked, entry="label_sample", request=request)
    data = RowsOf("label_sample", (marked,), request=request)
    assert require_local_for(data, EXTERNAL).override is not None
    assert _status(row_id)[0] == "used"
    with pytest.raises(SensitiveDataExternalEndpoint):
        require_local_for(data, EXTERNAL)


def test_a_deferred_plan_passes_unspent(marked: str) -> None:
    """The other side of D13: a plan (``defer_spend``) leaves the override for its start."""
    request = {"input_version_id": marked}
    row_id = _override(marked, entry="label_run", request=request)
    data = RowsOf("label_run", (marked,), request=request, defer_spend=True)
    assert require_local_for(data, EXTERNAL).override is not None
    assert require_local_for(data, EXTERNAL).override is not None
    assert _status(row_id) == ("granted", None)


def test_a_build_step_reads_the_versions_its_bound_runs_read(
    clean_db: None, data_dir: Path
) -> None:
    """D34: a build bound to a label run reads that run's input version; a marked one is refused
    for an external endpoint although the build's own input is not marked."""
    from src.models.version import Version, VersionBuild
    from src.services.endpoint_data_guard import data_for_build
    from tests.support import db_factories
    from tests.support.calibration_fixtures import make_run

    plain = make_version(data_dir, ["p1", "p2"], sensitivity="not_sensitive")
    marked = make_version(data_dir, ["m1", "m2"], floor="private_only")
    run = make_run(marked, {})
    with sync_session_factory()() as db:
        version = db.get(Version, plain)
        assert version is not None
        job = db_factories.job(db, kind="version_build", status="running")
        db.add(
            VersionBuild(
                job_id=job.id,
                dataset_id=version.dataset_id,
                request_digest="c" * 64,
                request={
                    "inputs": [{"kind": "version", "version_id": plain}],
                    "bindings": [{"kind": "label_run", "id": run.id}],
                },
            )
        )
        db.commit()
        job_id = str(job.id)
    with pytest.raises(SensitiveDataExternalEndpoint) as caught:
        require_local_for(data_for_build(job_id), OTHER_ROLE)
    assert caught.value.details["version_id"] == marked
    assert [m["version_id"] for m in caught.value.details["marked"]] == [marked]
