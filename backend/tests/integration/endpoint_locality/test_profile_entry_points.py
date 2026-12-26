"""ENH-011 DW-2 (2.4; AC-1): a profile's embedding near duplicates never send a marked version's
rows to an external embeddings endpoint: the figure is ``not_computed`` with the refusal's code
and its ``next``, and the endpoint gets no call; a local endpoint computes it."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from src.clients import endpoint_caller
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.operators import endpoint_port
from src.services.curation import report_service
from src.services.curation.codes import ReportInput
from src.services.curation.kinds import compute_for
from src.services.curation.profile_service import embedding_identity
from tests.integration.endpoint_locality.helpers import make_version
from tests.support.generation_fixtures import set_role
from tests.unit.curation.test_dedup_embedding import KEY, FakeEmbeddings, Resolver

BASE = "http://embed.test/v1"
SECRET = "profile-row-private"
TEXTS = [f"{('alpha', 'bravo', 'charlie')[i % 3]} {SECRET} w{i}a w{i}b" for i in range(9)]


@pytest.fixture
def embeddings(clean_db: None, data_dir: Path) -> Iterator[FakeEmbeddings]:
    fake = FakeEmbeddings()
    previous = endpoint_caller.install_transport(lambda origin: httpx.MockTransport(fake.handle))
    # As test_profile_embedding.py: the lease lookup's port is a fake (the figure's first resolve,
    # through 005's real resolver and the stored role, is the one that decides)
    old_resolver = endpoint_port.install_resolver(Resolver())
    old_leases = endpoint_port.install_lease_manager(endpoint_port.NoLeaseManager())
    set_role("embeddings", BASE, "embed-1", protocol="openai_embeddings", api_key=KEY)
    yield fake
    endpoint_caller.install_transport(previous)
    endpoint_port.install_resolver(old_resolver)
    endpoint_port.install_lease_manager(old_leases)


def _figure(version_id: str) -> dict:
    with sync_session_factory()() as db:
        identity = embedding_identity(db)
    _, report = report_service.find_or_run_inline(
        "profile",
        [ReportInput(version_id)],
        {"sample_size": None, "embeddings": identity},
        7,
        compute_for("profile"),
        started_by="t",
        origin="operator",
    )
    return dict(report.result["figures"]["near_duplicates_embedding"])


def test_a_marked_versions_profile_embeds_nothing_externally(
    embeddings: FakeEmbeddings, data_dir: Path
) -> None:
    version_id = make_version(data_dir, TEXTS, floor="private_only")
    figure = _figure(version_id)
    assert figure["status"] == "not_computed", figure
    assert figure["code"] == "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
    assert figure["details"]["version_id"] == version_id
    assert figure["details"]["entry"] == "profile" and figure["details"]["host"] == "embed.test"
    assert figure["details"]["next"]["tool"] == "dataworks_request_endpoint_override"
    assert embeddings.calls == []
    assert SECRET not in str(figure)


def test_a_local_embeddings_endpoint_computes_the_figure(
    embeddings: FakeEmbeddings, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "embed.test")
    version_id = make_version(data_dir, TEXTS, sensitivity="sensitive")
    figure = _figure(version_id)
    assert figure["status"] == "computed", figure
    sent = sorted(t for c in embeddings.calls for t in c["body"]["input"])
    assert sent == sorted(TEXTS)
