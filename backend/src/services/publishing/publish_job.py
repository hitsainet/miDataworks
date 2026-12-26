"""The publish job's body (FTDD 008 section 2.2 step 4; FTID 008 sections 3.6, 7.3).

Called by ``workers/publish_tasks.py`` — the only code that decrypts the token — with a
:class:`HubClient` built from it (or ``None`` when no token is stored). Phases, in this order, each
protecting the next:

1. ``checking``: read the repository state, then re-run C-1..C-9 HERE (a prior check run is a
   preview and never trusted), snapshot them onto the publish, and refuse on any refused outcome
   or, for a public push, any amber one (``push_allowed``). An existing PUBLIC repository makes
   the push public whatever was requested (EC-1);
2. render the in-repository manifest and the card into ``publish/<publish_id>/``; plan against
   the head: oversize split or foreign file → refused, identical digests → ``no_change``;
3. ``uploading``: create the repository PRIVATE if absent; one commit (adds and stale deletes)
   with ``parent_commit``; a lost response is recovered by the commit marker, never a blind retry;
4. ``verifying``: the Hub's hash for every file and the exact path set at the new commit, and the
   card's ``configs`` read back; any failure → ``verification_failed`` and the repository stays
   private;
5. only then, for a public request with every check green, flip to public and re-read
   ``private``; record the commit, the per-file evidence and the published manifest.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.clock import utc_now
from ...core.config import get_settings
from ...core.errors import AppError
from ...core.storage import atomic_write_bytes, publish_dir
from ...models.publish import (
    FileRole,
    Publish,
    PublishBuild,
    PublishFile,
    PublishStatus,
)
from ...models.version import Version
from .. import sensitivity as sensitivity_mod
from .. import wsp_partitions
from ..behaviour.breakdown import breakdown_columns
from ..behaviour.evidence_spans import evidence_span_columns
from ..code_rules import carry as code_rule_carry
from ..jlens.calibration import refuse_heldout_unlabelled
from ..jlens.caveats import jlens_caveats
from ..jlens.sensitive import refuse_sensitive_fit_corpus
from ..rules import carry
from . import card as card_mod
from .build_service import build_file_path
from .check_inputs import any_forbids, assemble, manifest_source
from .checks import (
    REFUSAL_CODES,
    TOKEN_CANNOT_WRITE,
    CheckOutcome,
    Outcome,
    TokenScope,
    evaluate_checks,
    push_allowed,
)
from .digests import bytes_git_blob_sha1, bytes_sha256
from .held_out_caveat import held_out_caveat, split_extensions
from .hub_plan import BuiltFile, Plan, Refusal, RemoteFile, RepoState, plan
from .licence_table import TABLE
from .manifest_builder import (
    MANIFEST_FILE,
    build_document,
    manifest_bytes,
    publish_target,
    rows_content,
    timestamp,
    with_publication,
)
from .session_data import session_data_caveat, with_session_semantics
from .verify import VerificationResult, check_configs, compare, with_configs

logger = logging.getLogger(__name__)

CARD_FILE = "README.md"


class Hub(Protocol):
    def whoami_scope(self, repo_id: str) -> Any: ...
    def read_state(self, repo_id: str) -> RepoState: ...
    def siblings(self, repo_id: str, revision: str) -> tuple[RemoteFile, ...]: ...
    def download(self, repo_id: str, path: str, revision: str) -> bytes: ...
    def is_private(self, repo_id: str) -> bool: ...
    def find_commit_by_marker(self, repo_id: str, marker: str, since: str | None) -> str | None: ...
    def create_private_repo(self, repo_id: str) -> None: ...
    def commit(self, repo_id: str, plan: Plan, message: str) -> str: ...
    def set_public(self, repo_id: str) -> None: ...


def marker(publish_id: str) -> str:
    return f"[dw-publish {publish_id}]"


def prior_dw_paths(session: Session, repo_id: str, exclude: str) -> set[str]:
    """Paths miDataworks wrote to this repository in earlier publishes (FR-008.64)."""
    rows = session.execute(
        select(PublishFile.path_in_repo)
        .join(Publish, Publish.id == PublishFile.publish_id)
        .where(Publish.repo_id == repo_id, Publish.id != exclude)
    ).scalars()
    return set(rows)


def recorded_commits(session: Session, repo_id: str) -> dict[str, str]:
    """version_id -> the commit its latest successful publish to this repository made."""
    rows = session.execute(
        select(Publish.version_id, Publish.commit)
        .where(Publish.repo_id == repo_id, Publish.status == PublishStatus.PUBLISHED)
        .order_by(Publish.completed_at)
    ).all()
    return {str(v): str(c) for v, c in rows if c}


def split_files(build: PublishBuild) -> list[BuiltFile]:
    assert build.files is not None
    return [
        BuiltFile(
            path=f["path"],
            local_path=str(build_file_path(build, f["path"])),
            role=FileRole.SPLIT,
            split=f["name"],
            bytes=int(f["bytes"]),
            sha256=f["sha256"],
            git_blob_sha1=f["git_blob_sha1"],
        )
        for f in build.files
    ]


def carried_files(build: PublishBuild) -> list[BuiltFile]:
    """The rule-set documents the build wrote (feature 016): uploaded and hash-compared like a
    split (ADR-018). A build made before 016 wrote none (``rule_set_files`` is NULL)."""
    return [
        BuiltFile(
            path=f["path"],
            local_path=str(build_file_path(build, f["path"])),
            role=FileRole.RULE_SET,
            split=None,
            bytes=int(f["bytes"]),
            sha256=f["sha256"],
            git_blob_sha1=f["git_blob_sha1"],
        )
        for f in build.rule_set_files or []
    ]


def code_rule_files(build: PublishBuild) -> list[BuiltFile]:
    """The code-rule documents and cases the build wrote (feature 018): uploaded and
    hash-compared like a split (ADR-018). A build made before 018 wrote none (NULL)."""
    return [
        BuiltFile(
            path=f["path"],
            local_path=str(build_file_path(build, f["path"])),
            role=FileRole.CODE_RULE,
            split=None,
            bytes=int(f["bytes"]),
            sha256=f["sha256"],
            git_blob_sha1=f["git_blob_sha1"],
        )
        for f in build.code_rule_files or []
    ]


def _write(publish_id: str, name: str, content: bytes, role: str) -> BuiltFile:
    path = atomic_write_bytes(publish_dir(publish_id) / name, content)
    return BuiltFile(
        path=name,
        local_path=str(path),
        role=role,
        split=None,
        bytes=len(content),
        sha256=bytes_sha256(content),
        git_blob_sha1=bytes_git_blob_sha1(content),
    )


def version_identity(version: Version, dataset_name: str) -> dict[str, Any]:
    return {
        "dataset": dataset_name,
        "version_id": version.id,
        "number": version.number,
        "parent_version_id": version.parent_version_id,
        "created_at": timestamp(version.created_at),
        "created_by_origin": version.created_by_origin,
        "recipe": {"format": "dw.recipe/v1", "sha256": version.recipe_hash},
        "seed": int(version.seed),
        "row_key_scheme": version.rowkey_scheme,
    }


#: A public push refused by amber checks alone (X-02).
AMBER_REFUSAL = "publish_refused_amber"
#: A refused check that names no code of its own: never read as another check's code (train D-3).
UNNAMED_REFUSAL = "publish_check_refused"
#: Every ``error.code`` the check gate records, and every code in its ``details.refused``
#: (``docs/publishing.md`` names each; ``test_publish_refusal_code.py`` pins both).
GATE_CODES: tuple[str, ...] = (*REFUSAL_CODES, AMBER_REFUSAL, UNNAMED_REFUSAL)


def gate_refusal(blocking: list[CheckOutcome], *, repository_public: bool) -> dict[str, Any]:
    """The ``error`` of a publish its check gate refused (``push_allowed``'s ``blocking``).

    The code and the message are the FIRST REFUSED check's, by its own ``evidence["code"]``; with
    no refused check, a public push refused by ambers is ``publish_refused_amber``, its message the
    first amber's. ``details.refused`` names every refused check with its code, in check order.

    Train D-3 (M-2 finding, 2026-11-28): before, a refused check without its own code was recorded
    as ``token_cannot_write`` whatever it was, and the message was the first BLOCKING check's,
    which on a public push can be an amber listed before the refused one (C-1 before C-2).

    D-3 review (F3): a refused check without a code is ``publish_check_refused`` in
    ``details.refused`` too, so every code this answer carries is one of :data:`GATE_CODES`
    (before, its entry there was ``null`` while ``error.code`` named it)."""
    refused = [o for o in blocking if o.outcome is Outcome.REFUSED]
    named = [(o, str(o.evidence.get("code") or UNNAMED_REFUSAL)) for o in refused]
    first = refused[0] if refused else blocking[0]
    code = named[0][1] if refused else AMBER_REFUSAL
    return {
        "code": code,
        "message": first.reason + " " + first.next_step,
        "details": {
            "checks": [o.as_dict() for o in blocking],
            "refused": [{"check": o.check, "code": c} for o, c in named],
            "repository_public": repository_public,
        },
    }


#: The Hub's answers to a write that are the TOKEN's refusal, recorded as C-2's (``hub_write_refusal``):
#: ``token_cannot_write`` (403) and, by operator decision ENH015-HUB401 (2026-12-01), ``token_rejected``
#: (401). Before that decision a 401 stayed a plain failed publish, so the front door's
#: ``needs_hub_credential`` never asked for a new token.
TOKEN_REFUSALS: frozenset[str] = frozenset({TOKEN_CANNOT_WRITE, "token_rejected"})


def hub_write_refusal(
    stage: str, status: int | None, *, repo_id: str, repository_public: bool
) -> dict[str, Any]:
    """The ``error`` of a publish whose Hub WRITE answered 403 or 401 after the check gate passed
    (train D4, debt plan item 2; the 401 by operator decision ENH015-HUB401, 2026-12-01): C-2 read
    the token as able to write, the Hub refused it anyway (403: a fine-grained token without this
    repository, an organisation's policy; 401: the token itself was rejected, so it is invalid,
    expired or revoked since the check). Recorded in the gate's
    own refusal shape (:func:`gate_refusal`): ``token_cannot_write``, and C-2 refused in
    ``details.checks`` and ``details.refused``, so a consumer that waits for a token
    (the suite front door's ``needs_hub_credential``) sees the same record as a C-2 refusal before
    upload.
    Before, the write's ``HubError`` was stored bare (``{code, message, status}``) as ``failed``."""
    rejected = status == 401
    reason = (
        f"The Hub rejected the stored Hugging Face token during the {stage} of {repo_id} "
        "(HTTP 401): the token is invalid, expired or revoked."
        if rejected
        else f"The Hub refused the {stage} of {repo_id} (HTTP {status}): the stored Hugging Face "
        "token may not write to this repository."
    )
    c2 = CheckOutcome(
        "C-2",
        Outcome.REFUSED,
        reason,
        "Update the Hugging Face token in Settings with one that can write to this repository, "
        "then run checks again.",
        {
            "code": TOKEN_CANNOT_WRITE,
            "scope": "rejected_by_hub" if rejected else "refused_by_hub",
            "stage": stage,
            "status": status,
        },
    )
    return gate_refusal([c2], repository_public=repository_public)


def _hub_write(
    pub: Publish, stage: str, call: Callable[[], Any], *, repository_public: bool
) -> Any:
    """One Hub write of the push stage; a 403 or a 401 is the token's refusal
    (``hub_write_refusal``; the 401 since ENH015-HUB401)."""
    from ...hub.hub_client import HubError

    try:
        return call()
    except HubError as exc:
        if exc.code in TOKEN_REFUSALS:
            raise _Stop(
                PublishStatus.REFUSED,
                hub_write_refusal(
                    stage, exc.status, repo_id=pub.repo_id, repository_public=repository_public
                ),
            ) from None
        raise


class _Stop(Exception):
    def __init__(self, status: str, error: dict[str, Any] | None = None) -> None:
        super().__init__(status)
        self.status = status
        self.error = error


def _update(session: Session, pub: Publish, **values: Any) -> None:
    for key, value in values.items():
        setattr(pub, key, value)
    session.commit()


def run_publish(
    session: Session,
    publish_id: str,
    hub: Hub | None,
    *,
    cancel_requested: Callable[[], bool],
    progress: Callable[[str, float], None],
) -> dict[str, Any]:
    pub = session.get(Publish, publish_id)
    assert pub is not None
    build = session.get(PublishBuild, pub.build_id)
    version = session.get(Version, pub.version_id)
    assert build is not None and version is not None and build.files is not None
    timings: dict[str, float] = {}
    started = time.monotonic()
    settings = get_settings()
    try:
        _update(session, pub, status=PublishStatus.CHECKING)
        progress("checking", 5.0)
        # 026 FR-026.13 (FTID I8): a sensitive fitting corpus is refused before any Hub call.
        try:
            refuse_sensitive_fit_corpus(session, "publish", version=version)
            # 026 FR-026.27 (M-19): a calibration set's held-out rows carry human labels.
            refuse_heldout_unlabelled(version)
        except AppError as exc:
            raise _Stop(
                PublishStatus.REFUSED,
                {"code": exc.code, "message": exc.message, "details": exc.details},
            ) from None
        token_scope: TokenScope = "missing" if hub is None else hub.whoami_scope(pub.repo_id)
        state = (
            hub.read_state(pub.repo_id)
            if hub is not None and token_scope != "invalid"  # noqa: S105
            else RepoState(False, None, None)
        )
        effective = pub.requested_visibility
        if state.exists and state.private is False:
            effective = "public"  # EC-1: an existing public repository makes the push public
        assembled = assemble(
            session,
            version,
            label_column=build.projection["label_column"],
            visibility=effective,
            token_scope=token_scope,
        )
        outcomes = evaluate_checks(assembled.inputs)
        ok, blocking = push_allowed(outcomes, effective)
        _update(
            session,
            pub,
            check_snapshot=[o.as_dict() for o in outcomes],
            licence_table_version=TABLE.version,
            repo_existed=state.exists,
            repo_was_private=state.private,
            head_before=state.head,
        )
        timings["checks_s"] = round(time.monotonic() - started, 3)
        if not ok:
            raise _Stop(
                PublishStatus.REFUSED,
                gate_refusal(
                    blocking,
                    repository_public=effective == "public"
                    and pub.requested_visibility == "private",
                ),
            )
        assert hub is not None

        # --- render the manifest and the card ------------------------------------------
        # 016: the manifest lists what the version carries NOW; the files are what the build
        # wrote. A build named by id (or a re-push's parent build) may predate them - its
        # rule_set_files is NULL - so the manifest would list files the push never uploads
        # (Review R1 of slices 2-4). Refuse rather than publish a listing without its files.
        carried = carry.carried(session, version)
        rule_set_files = carried_files(build)
        listed = sorted({c.path for c in carried or []})
        written = sorted(f.path for f in rule_set_files)
        if listed != written:
            raise _Stop(
                PublishStatus.REFUSED,
                {
                    "code": "build_lacks_rule_sets",
                    "message": f"Build {build.id} does not hold the rule-set files this version "
                    "carries; request a new build of the version and publish that.",
                    "details": {"listed": listed, "in_build": written},
                },
            )
        # 018 (FR-018.40): the same for its code rules (a document and its cases each).
        carried_code = code_rule_carry.carried(session, version)
        code_files = code_rule_files(build)
        listed_code = sorted(p for c in carried_code or [] for p in (c.path, c.cases_path))
        written_code = sorted(f.path for f in code_files)
        if listed_code != written_code:
            raise _Stop(
                PublishStatus.REFUSED,
                {
                    "code": "build_lacks_code_rules",
                    "message": f"Build {build.id} does not hold the code-rule files this version "
                    "carries; request a new build of the version and publish that.",
                    "details": {"listed": listed_code, "in_build": written_code},
                },
            )
        sources = [manifest_source(f) for f in assembled.sources]
        caveats = card_mod.caveats_from_outcomes(outcomes)
        if build.omitted and int(build.omitted["overrides_applied"]):
            caveats.append(
                {
                    "code": "overrides_applied",
                    "severity": "note",
                    "message": f"{int(build.omitted['overrides_applied']):,} review override(s) replaced model labels.",
                    "detail": {"count": int(build.omitted["overrides_applied"])},
                }
            )
        if any_forbids(assembled.sources):
            caveats.append(
                {
                    "code": "evaluation_only",
                    "severity": "amber",
                    "message": card_mod.EVALUATION_ONLY,
                    "detail": {},
                }
            )
        session_caveat = session_data_caveat(assembled.sources)
        if session_caveat is not None:
            caveats.append(session_caveat)  # 015 FR-015.13: from lineage; warn only (D38)
        held_out_note = held_out_caveat(version.splits)
        if held_out_note is not None:
            caveats.append(held_out_note)  # 017 FR-017.5: generated rows under a proof
        caveats += jlens_caveats(session, version)  # 026 FR-026.20: stated, never refused
        content = rows_content(
            build_files=build.files,
            columns=with_session_semantics(build.columns or [], assembled.sources),
            label_column=build.projection["label_column"],
            omitted=build.omitted
            or {"excluded": 0, "flagged_unresolved": 0, "overrides_applied": 0},
            labelers=assembled.labelers,
            calibration=assembled.calibration,
            split_extensions=split_extensions(version.splits),
            version_marks=wsp_partitions.declared_on(version.splits),
        )
        sensitivity_now, sensitivity_basis = sensitivity_mod.effective(session, version)
        document = build_document(
            version=version_identity(version, assembled.dataset.name),
            sensitivity=sensitivity_now,
            sensitivity_basis=sensitivity_basis,
            target=publish_target(
                pub, assembled.dataset.target_type, assembled.dataset.name, version
            ),
            sources=sources,
            content=content,
            caveats=caveats,
            publication={"state": "in_repository", "repo_id": pub.repo_id, "repo_type": "dataset"},
            generated_at=build.completed_at,
            extensions=carry.extensions_for(
                assembled.lineage,
                carried,
                breakdown_columns(session, version, [c["name"] for c in build.columns or []]),
                code_rules=carried_code,
                behaviour_definition=version.behaviour_definition,
                evidence_spans=evidence_span_columns(
                    session, version, [c["name"] for c in build.columns or []]
                ),
            ),
        )
        manifest_file = _write(pub.id, MANIFEST_FILE, manifest_bytes(document), FileRole.MANIFEST)
        splits = split_files(build)
        previous_readme: str | None = None
        if state.exists and state.head and any(f.path == CARD_FILE for f in state.files):
            previous_readme = hub.download(pub.repo_id, CARD_FILE, state.head).decode("utf-8")
        history = card_mod.merge_history(
            card_mod.parse_history(previous_readme),
            {
                "version": version.id,
                "commit": card_mod.THIS_COMMIT,
                "date": timestamp(utc_now())[:10],
            },
            recorded_commits(session, pub.repo_id),
        )
        record = card_mod.record_section(
            document,
            outcomes,
            drop_summary=version.drop_summary,
            digests=[
                {"path": f.path, "bytes": f.bytes, "sha256": f.sha256}
                for f in [*splits, *rule_set_files, *code_files, manifest_file]
            ],
            history=history,
        )
        prose = pub.card_prose or card_mod.default_prose(document)
        card_bytes = card_mod.assemble(card_mod.front_matter(document), prose, record)
        card_file = _write(pub.id, CARD_FILE, card_bytes, FileRole.CARD)
        built = [*splits, *rule_set_files, *code_files, card_file, manifest_file]
        _update(session, pub, card_sha256=card_file.sha256, manifest_sha256=manifest_file.sha256)

        decision = plan(
            state,
            built,
            max_bytes=settings.publish_max_file_bytes,
            prior_dw_paths=prior_dw_paths(session, pub.repo_id, pub.id),
        )
        if isinstance(decision, Refusal):
            raise _Stop(
                PublishStatus.REFUSED,
                {"code": decision.code, "message": decision.message, "details": decision.details},
            )
        if decision.no_change:
            assert state.head is not None
            visibility = "private" if state.private else "public"
            _record_files(session, pub, compare(built, state.files))
            raise _Stop(PublishStatus.NO_CHANGE, None) from _NoChange(state.head, visibility)

        # --- upload ----------------------------------------------------------------------
        if cancel_requested():
            raise _Stop(
                PublishStatus.CANCELLED,
                {"code": "cancelled", "message": "Cancelled before upload."},
            )
        _update(session, pub, status=PublishStatus.UPLOADING)
        progress("uploading", 30.0)
        upload_started = time.monotonic()
        public_repo = bool(state.exists and state.private is False)
        pushing: Publish = pub  # narrowed once: the writes below close over it
        if not state.exists:
            _hub_write(
                pushing,
                "repository creation",
                lambda: hub.create_private_repo(pushing.repo_id),
                repository_public=public_repo,
            )
        commit = _hub_write(
            pushing,
            "commit",
            lambda: _commit_once(hub, pushing, decision),
            repository_public=public_repo,
        )
        timings["upload_s"] = round(time.monotonic() - upload_started, 3)
        too_late = cancel_requested()
        _update(session, pub, commit=commit, cancel_too_late=too_late)

        # --- verify ----------------------------------------------------------------------
        _update(session, pub, status=PublishStatus.VERIFYING)
        progress("verifying", 70.0)
        verify_started = time.monotonic()
        result = verify_commit(
            hub, pub.repo_id, commit, built, {f.split or "": f.path for f in splits}
        )
        timings["verify_s"] = round(time.monotonic() - verify_started, 3)
        _record_files(session, pub, result)
        if not result.ok:
            raise _Stop(
                PublishStatus.VERIFICATION_FAILED,
                {
                    "code": "verification_failed",
                    "message": "The Hub's files at the new commit differ from the files built. "
                    "The repository was left private and the version is not published.",
                    "details": result.summary(),
                },
            )

        # --- visibility ------------------------------------------------------------------
        visibility = "private"
        if effective == "public":
            if state.exists and state.private is False:
                visibility = "public"
            else:
                _hub_write(
                    pushing,
                    "visibility change",
                    lambda: hub.set_public(pushing.repo_id),
                    repository_public=False,
                )
                if hub.is_private(pub.repo_id):
                    raise _Stop(
                        PublishStatus.FAILED,
                        {
                            "code": "visibility_not_changed",
                            "message": "The Hub still reports the repository private after the "
                            "change was requested. It stays private; try again.",
                        },
                    )
                visibility = "public"
        published = with_publication(
            document,
            {
                "state": "published",
                "repo_id": pub.repo_id,
                "repo_type": "dataset",
                "visibility": visibility,
                "commit": commit,
                "published_at": timestamp(utc_now()),
                "verification": {
                    "result": "hashes_match",
                    "files_checked": len(result.files),
                    "checked_at": timestamp(utc_now()),
                },
            },
        )
        timings["total_s"] = round(time.monotonic() - started, 3)
        _update(
            session,
            pub,
            status=PublishStatus.PUBLISHED,
            visibility_after=visibility,
            published_manifest=published,
            timings=timings,
            completed_at=utc_now(),
        )
        progress("published", 100.0)
        logger.info("publish %s published %s at %s (%s)", pub.id, pub.repo_id, commit, visibility)
        return {"status": "published", "commit": commit, "visibility": visibility}
    except _Stop as stop:
        session.rollback()
        pub = session.get(Publish, publish_id, populate_existing=True)
        assert pub is not None
        values: dict[str, Any] = {
            "status": stop.status,
            "error": stop.error,
            "timings": timings,
            "completed_at": utc_now(),
        }
        if isinstance(stop.__cause__, _NoChange):
            values["commit"] = stop.__cause__.commit
            values["visibility_after"] = stop.__cause__.visibility
        _update(session, pub, **values)
        logger.info("publish %s ended %s", publish_id, stop.status)
        return {"status": stop.status, "error": stop.error}
    except Exception as exc:  # noqa: BLE001 - recorded on the publish, without the Hub's text
        from ...hub.hub_client import HubError

        session.rollback()
        error = (
            exc.as_dict()
            if isinstance(exc, HubError)
            else {
                "code": "publish_failed",
                "message": f"The publish failed ({type(exc).__name__}).",
            }
        )
        logger.exception("publish %s failed", publish_id)
        pub = session.get(Publish, publish_id, populate_existing=True)
        assert pub is not None
        if pub.status not in (
            PublishStatus.PUBLISHED,
            PublishStatus.NO_CHANGE,
            PublishStatus.REFUSED,
            PublishStatus.VERIFICATION_FAILED,
            PublishStatus.FAILED,
            PublishStatus.CANCELLED,
        ):
            _update(
                session,
                pub,
                status=PublishStatus.FAILED,
                error=error,
                timings=timings,
                completed_at=utc_now(),
            )
        return {"status": PublishStatus.FAILED.value, "error": error}


class _NoChange(Exception):
    def __init__(self, commit: str, visibility: str) -> None:
        super().__init__(commit)
        self.commit = commit
        self.visibility = visibility


def _commit_once(hub: Hub, pub: Publish, decision: Plan) -> str:
    """One commit. A transport failure is recovered by the marker; a commit never lands twice."""
    from ...hub.hub_client import HubError

    message = f"miDataworks: publish version {pub.version_id} {marker(pub.id)}"
    try:
        return hub.commit(pub.repo_id, decision, message)
    except HubError as exc:
        if exc.code == "repo_head_moved":
            raise _Stop(PublishStatus.REFUSED, exc.as_dict()) from None
        if exc.code in TOKEN_REFUSALS:
            raise  # the token's refusal: recorded by _hub_write in the gate's shape (train D4)
        if exc.code not in ("hub_transport", "hub_unavailable"):
            raise _Stop(PublishStatus.FAILED, exc.as_dict()) from None
        found = hub.find_commit_by_marker(pub.repo_id, marker(pub.id), pub.head_before)
        if found is not None:
            logger.info("publish %s: the commit landed (%s); response was lost", pub.id, found)
            return found
        try:
            return hub.commit(pub.repo_id, decision, message)
        except HubError as again:
            if again.code in TOKEN_REFUSALS:
                raise
            raise _Stop(PublishStatus.FAILED, again.as_dict()) from None


def verify_commit(
    hub: Hub, repo_id: str, commit: str, built: list[BuiltFile], splits: dict[str, str]
) -> VerificationResult:
    result = compare(built, hub.siblings(repo_id, commit))
    if CARD_FILE not in result.missing:
        ok, problem = check_configs(hub.download(repo_id, CARD_FILE, commit), splits)
        result = with_configs(result, ok, problem)
    return result


def _record_files(session: Session, pub: Publish, result: VerificationResult) -> None:
    for f in result.files:
        session.add(
            PublishFile(
                publish_id=pub.id,
                path_in_repo=f.path,
                role=f.role,
                split=f.split,
                bytes=f.bytes,
                sha256=f.sha256,
                git_blob_sha1=f.git_blob_sha1,
                remote_lfs_sha256=f.remote_lfs_sha256,
                remote_blob_id=f.remote_blob_id,
                remote_size=f.remote_size,
                match=f.match,
            )
        )
    session.commit()


def outcomes_of(pub: Publish) -> list[CheckOutcome]:
    return [CheckOutcome.from_dict(o) for o in pub.check_snapshot or []]


# --- the check-run preview and re-verify (FR-008.15, FR-008.16, FR-008.57) ----------------------


def run_check_run(session: Session, check_run_id: str, hub: Hub | None) -> list[dict[str, Any]]:
    """Run C-1..C-9 for the Publish screen and agents, in the worker (C-2 needs the token).

    A preview: its result is stored once and never trusted by a publish, which re-runs the checks.
    """
    from ...models.publish import CheckRunStatus, PublishCheckRun

    run = session.get(PublishCheckRun, check_run_id)
    assert run is not None
    build = session.get(PublishBuild, run.build_id)
    version = session.get(Version, run.version_id)
    assert build is not None and version is not None
    token_scope: TokenScope = "missing" if hub is None else hub.whoami_scope(run.repo_id)
    state = (
        hub.read_state(run.repo_id)
        if hub is not None and token_scope != "invalid"  # noqa: S105
        else RepoState(False, None, None)
    )
    effective = run.requested_visibility
    if state.exists and state.private is False:
        effective = "public"
    assembled = assemble(
        session,
        version,
        label_column=build.projection["label_column"],
        visibility=effective,
        token_scope=token_scope,
    )
    evaluated = evaluate_checks(assembled.inputs)
    outcomes = [o.as_dict() for o in evaluated]
    allowed, _ = push_allowed(evaluated, effective)
    results = [
        *outcomes,
        {
            "check": "repository",
            # Train CL: the published set is ``Outcome`` (answer contract revision 3).
            "outcome": Outcome.NOTE.value,
            "reason": (
                f"{run.repo_id} exists and is {'private' if state.private else 'public'}."
                if state.exists
                else f"{run.repo_id} does not exist yet; it will be created private."
            ),
            "next_step": (
                "Nothing to do."
                if effective == run.requested_visibility
                else ("The repository is public, so public checks apply to this push.")
            ),
            "evidence": {
                "exists": state.exists,
                "private": state.private,
                "effective_visibility": effective,
                "push_allowed": allowed,
            },
        },
    ]
    run.results = results
    run.licence_table_version = TABLE.version
    run.status = CheckRunStatus.COMPLETED
    run.completed_at = utc_now()
    session.commit()
    return results


def run_reverify(session: Session, publish_id: str, hub: Hub) -> dict[str, Any]:
    """Compare the recorded files with the Hub at the recorded commit; report head drift.

    Writes nothing to the Hub and nothing to the (immutable) publish record; the result is the
    job's.
    """
    pub = session.get(Publish, publish_id)
    assert pub is not None
    if pub.commit is None:
        return {"status": "nothing_to_verify", "message": f"Publish {pub.id} recorded no commit."}
    files = list(
        session.execute(select(PublishFile).where(PublishFile.publish_id == pub.id)).scalars()
    )
    built = [
        BuiltFile(
            path=f.path_in_repo,
            local_path="",
            role=f.role,
            split=f.split,
            bytes=f.bytes,
            sha256=f.sha256,
            git_blob_sha1=f.git_blob_sha1,
        )
        for f in files
    ]
    splits = {f.split or "": f.path for f in built if f.role == FileRole.SPLIT}
    result = verify_commit(hub, pub.repo_id, pub.commit, built, splits)
    head = hub.read_state(pub.repo_id).head
    return {
        "status": "hashes_match" if result.ok else "mismatch",
        "commit": pub.commit,
        "head": head,
        "head_moved": head != pub.commit,
        "verification": result.summary(),
        "files": [
            {
                "path": f.path,
                "match": f.match,
                "sha256": f.sha256,
                "remote_lfs_sha256": f.remote_lfs_sha256,
                "remote_blob_id": f.remote_blob_id,
            }
            for f in result.files
        ],
    }
