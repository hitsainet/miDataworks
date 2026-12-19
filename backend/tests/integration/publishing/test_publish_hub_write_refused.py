"""A Hub 403 during the push itself is recorded as C-2's refusal (train D4, debt plan item 2).

C-2 reads the token's scope before anything is pushed; the Hub can still refuse the write (a
fine-grained token without this repository, an organisation's policy). Before, that 403 was stored
bare as ``failed`` (``{"code": "token_cannot_write", "message", "status": 403}``), so miAssist's
``needs_hub_credential`` (which needs ``refused`` and C-2 refused among the checks) never fired and
the operator was not asked for a token. Now it is the gate's refusal shape (train D-3,
``gate_refusal``). The real job runs against the fake Hub; the stored row is read back through
``GET /publishes/{id}`` and the database.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.database import sync_session_factory
from src.models import Publish
from tests.support import miassist_predicates
from tests.support.publish_fixtures import (
    REPO,
    PublishDriver,
    built_version,
    completed_build,
    publish_and_run,
    publisher,
    store_token,
)
from tests.support.siblings import absent, sibling_repo
from tests.support.version_fixtures import BuildDriver, driver

__all__ = ["driver", "publisher"]

C2_REFUSED = [{"check": "C-2", "code": "token_cannot_write"}]


async def _refused_at(
    client: httpx.AsyncClient,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    write: str,
    **kw: Any,
) -> dict[str, Any]:
    await store_token(client)
    version_id = await built_version(client, driver, data_dir)
    build = await completed_build(client, publisher, version_id)
    publisher.hub.forbid_writes = {write}
    return await publish_and_run(client, publisher, version_id, build["id"], **kw)


def _assert_c2_shape(pub: dict[str, Any], stage: str, *, public: bool = False) -> None:
    assert pub["status"] == "refused", pub
    error = pub["error"]
    assert error["code"] == "token_cannot_write"
    assert error["details"]["refused"] == C2_REFUSED
    # The repository's state when the Hub refused the write (review survivors H3, H4, H6).
    assert error["details"]["repository_public"] is public
    checks = error["details"]["checks"]
    assert [(c["check"], c["outcome"]) for c in checks] == [("C-2", "refused")]
    assert checks[0]["evidence"] == {
        "code": "token_cannot_write",
        "scope": "refused_by_hub",
        "stage": stage,
        "status": 403,
    }
    assert f"The Hub refused the {stage} of {REPO} (HTTP 403)" in error["message"]
    assert "Settings" in error["message"]


async def test_a_403_on_the_commit_is_c2s_refusal_in_the_gates_shape(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
) -> None:
    pub = await _refused_at(client, driver, publisher, data_dir, "create_commit")
    _assert_c2_shape(pub, "commit")
    assert pub["commit"] is None
    # The stored row itself, as every reader gets it.
    with sync_session_factory()() as db:
        row = db.get(Publish, pub["id"])
        assert row is not None
        assert row.status == "refused"
        assert row.error == pub["error"]
    # Exactly one commit was tried: a token refusal is not retried as a lost response.
    assert [name for name, _ in publisher.hub.calls].count("create_commit") == 1


async def test_a_403_creating_the_repository_is_refused_the_same_way(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
) -> None:
    pub = await _refused_at(client, driver, publisher, data_dir, "create_repo")
    _assert_c2_shape(pub, "repository creation")
    assert "create_commit" not in [name for name, _ in publisher.hub.calls]


async def test_a_hub_failure_other_than_403_stays_a_failure(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the token's refusal is C-2's: a 400 on the commit is recorded as before."""
    from huggingface_hub.utils import HfHubHTTPError

    from tests.support import fake_hub

    def bad_request(self: Any, *a: Any, **k: Any) -> Any:
        raise HfHubHTTPError("Bad Request", response=fake_hub._response(400))

    monkeypatch.setattr(fake_hub.FakeApi, "create_commit", bad_request)
    await store_token(client)
    version_id = await built_version(client, driver, data_dir)
    build = await completed_build(client, publisher, version_id)
    pub = await publish_and_run(client, publisher, version_id, build["id"])
    assert pub["status"] == "failed"
    assert pub["error"] == {
        "code": "hub_error",
        "message": "commit: the Hub answered 400.",
        "status": 400,
    }


async def test_miassists_needs_hub_credential_fires_on_the_stored_row(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
) -> None:
    """Cross-repo: miAssist's own predicate (its ``origin/main``), run over this stored row."""
    repo = sibling_repo("miAssist")
    if not repo.is_dir():
        absent(f"miAssist is not checked out at {repo}; set MIASSIST_REPO")
    pub = await _refused_at(client, driver, publisher, data_dir, "create_commit")
    assert miassist_predicates.run(repo, "needs_hub_credential", pub) is True
    # And the shape before this fix did not fire it (the control's record, kept as a pin).
    bare = {**pub, "status": "failed", "error": {"code": "token_cannot_write", "status": 403}}
    assert miassist_predicates.run(repo, "needs_hub_credential", bare) is False


async def test_a_403_making_it_public_is_refused_the_same_way_and_stays_private(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.support.publish_fixtures import owners_report_green

    owners_report_green(monkeypatch)
    pub = await _refused_at(
        client, driver, publisher, data_dir, "update_repo_settings", visibility="public"
    )
    _assert_c2_shape(pub, "visibility change")
    assert publisher.hub.repos[REPO].private is True


# -- review of trains CL, D-4 and D-5 (2026-11-29): survivors H2, H3, H4 and H6 -----------------


@pytest.mark.parametrize(
    ("api_name", "visibility", "status", "code"),
    [
        ("create_repo", "private", 400, "hub_error"),
        ("update_repo_settings", "public", 400, "hub_error"),
    ],
)
async def test_a_non_token_failure_on_the_other_writes_stays_a_failure(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    api_name: str,
    visibility: str,
    status: int,
    code: str,
) -> None:
    """H2: the commit's 400 above never reaches ``_hub_write`` as a ``HubError`` (``_commit_once``
    records it first), so it cannot show that ``_hub_write`` turns ONLY the token's refusals into
    C-2's. A 400 on the repository creation and on the visibility change reaches it directly, and
    stays a failure with the Hub's code. (Until ENH015-HUB401 a 401 stayed a failure here too.)"""
    from huggingface_hub.utils import HfHubHTTPError

    from tests.support import fake_hub
    from tests.support.publish_fixtures import owners_report_green

    def bad_request(self: Any, *a: Any, **k: Any) -> Any:
        raise HfHubHTTPError("Hub error", response=fake_hub._response(status))

    owners_report_green(monkeypatch)
    monkeypatch.setattr(fake_hub.FakeApi, api_name, bad_request)
    await store_token(client)
    version_id = await built_version(client, driver, data_dir)
    build = await completed_build(client, publisher, version_id)
    pub = await publish_and_run(client, publisher, version_id, build["id"], visibility=visibility)
    assert pub["status"] == "failed", pub
    assert pub["error"]["code"] == code, pub["error"]
    assert "refused" not in (pub["error"].get("details") or {}), pub["error"]


async def test_a_403_on_the_commit_to_a_public_repository_says_it_is_public(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H4, H6: ``details.repository_public`` is the repository's state when the Hub refused the
    write, as the gate's own refusal records it: true for a repository that is already public."""
    from tests.support.fake_hub import GITATTRIBUTES, Repo
    from tests.support.publish_fixtures import owners_report_green

    owners_report_green(monkeypatch)
    repo = Repo(private=False)
    publisher.hub.repos[REPO] = repo
    publisher.hub._append(repo, {".gitattributes": GITATTRIBUTES}, "initial")
    pub = await _refused_at(
        client, driver, publisher, data_dir, "create_commit", visibility="public"
    )
    _assert_c2_shape(pub, "commit", public=True)


# -- ENH015-HUB401 (operator decision, 2026-12-01): a 401 on a Hub write is C-2's refusal too ------


def _assert_c2_rejected(pub: dict[str, Any], stage: str) -> None:
    """The 403's record (``_assert_c2_shape``), with the 401's scope, status and reason."""
    assert pub["status"] == "refused", pub
    error = pub["error"]
    assert error["code"] == "token_cannot_write"
    assert error["details"]["refused"] == C2_REFUSED
    checks = error["details"]["checks"]
    assert [(c["check"], c["outcome"]) for c in checks] == [("C-2", "refused")]
    assert checks[0]["evidence"] == {
        "code": "token_cannot_write",
        "scope": "rejected_by_hub",
        "stage": stage,
        "status": 401,
    }
    assert "rejected the stored Hugging Face token" in error["message"]
    assert "invalid, expired or revoked" in error["message"]
    assert "Settings" in error["message"]


async def _rejected_at(
    client: httpx.AsyncClient,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    api_name: str,
    visibility: str = "private",
) -> dict[str, Any]:
    from huggingface_hub.utils import HfHubHTTPError

    from tests.support import fake_hub
    from tests.support.publish_fixtures import owners_report_green

    def unauthorized(self: Any, *a: Any, **k: Any) -> Any:
        raise HfHubHTTPError("Unauthorized", response=fake_hub._response(401))

    owners_report_green(monkeypatch)
    await store_token(client)
    version_id = await built_version(client, driver, data_dir)
    build = await completed_build(client, publisher, version_id)
    monkeypatch.setattr(fake_hub.FakeApi, api_name, unauthorized)
    return await publish_and_run(client, publisher, version_id, build["id"], visibility=visibility)


@pytest.mark.parametrize(
    ("api_name", "visibility", "stage"),
    [
        ("create_commit", "private", "commit"),
        ("create_repo", "private", "repository creation"),
        ("update_repo_settings", "public", "visibility change"),
    ],
)
async def test_a_401_on_any_hub_write_is_c2s_refusal(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    api_name: str,
    visibility: str,
    stage: str,
) -> None:
    """ENH015-HUB401: the token was rejected (invalid, expired, revoked), so the publish is C-2's
    refusal in the gate's shape, exactly as a 403, and no longer a plain failed publish. Controls:
    ``token_rejected`` out of ``TOKEN_REFUSALS`` (all three red), and out of ``_commit_once``'s
    re-raise only (the commit red)."""
    pub = await _rejected_at(client, driver, publisher, data_dir, monkeypatch, api_name, visibility)
    _assert_c2_rejected(pub, stage)
    with sync_session_factory()() as db:
        row = db.get(Publish, pub["id"])
        assert row is not None and row.status == "refused" and row.error == pub["error"]


async def test_miassists_needs_hub_credential_fires_on_a_401_row(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cross-repo: miAssist's own predicate (its ``origin/main``) asks for a token on the 401 row."""
    repo = sibling_repo("miAssist")
    if not repo.is_dir():
        absent(f"miAssist is not checked out at {repo}; set MIASSIST_REPO")
    pub = await _rejected_at(client, driver, publisher, data_dir, monkeypatch, "create_commit")
    assert miassist_predicates.run(repo, "needs_hub_credential", pub) is True
