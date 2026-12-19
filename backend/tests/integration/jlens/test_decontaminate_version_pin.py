"""``decontaminate@1.1.0``: a version as the pinned benchmark (026 FR-026.19; FTASKS 9.4).

The benchmark version holds one long sentence; the step's input holds that sentence and an
unrelated one. Pinned at the version's current logical digest, the copy is dropped naming the
version; a stale digest refuses ``benchmark_digest_changed``; two pins, or a half pin, refuse
``benchmark_pin_invalid`` before any read. @1.0.0 is unchanged (``expected.json``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.database import sync_session_factory
from src.models import Version
from src.operators.errors import StepFailed
from src.operators.registry import current
from src.services.curation import contamination_service as cs
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import make_version, run_operator

ROLES = {"text": "content"}
SENTENCE = " ".join(f"bench{i}" for i in range(20))
OTHER = " ".join(f"other{i}" for i in range(20))


def _bench_version() -> tuple[str, str]:
    with sync_session_factory()() as db:
        v = make_version(db, with_system_columns([{"text": SENTENCE}]), ROLES)
        db.commit()
        got = db.get(Version, str(v.id))
        return str(v.id), cs.version_logical_digest(got)


def _input():  # type: ignore[no-untyped-def]
    return with_system_columns([{"text": SENTENCE}, {"text": OTHER}])


def test_the_current_decontaminate_is_the_version_pin() -> None:
    # 027 FR-027.20, changed on purpose: the current version is 1.2.0 (the boilerplate rule), a
    # subclass of 1.1.0 that keeps its version pin; 1.1.0 stays registered.
    from src.operators.native.curation.contamination import DecontaminateV11, DecontaminateV12

    assert current().current_version("decontaminate") == "1.2.0"
    assert issubclass(DecontaminateV12, DecontaminateV11)
    assert "benchmark_version_id" in DecontaminateV12.manifest.params_schema["properties"]


def test_a_version_pin_drops_the_copy_and_names_the_version(data_dir: Path, clean_db: None) -> None:
    vid, digest = _bench_version()
    ran = run_operator(
        "decontaminate",
        {"benchmark_version_id": vid, "benchmark_logical_digest": digest, "threshold": 0.5},
        _input(),
        ROLES,
    )
    dropped = ran.events_by_reason("benchmark_overlap")
    assert len(dropped) == 1
    assert vid in dropped[0]["statistic_text"]
    assert ran.output.num_rows == 1


def test_a_stale_digest_refuses(data_dir: Path, clean_db: None) -> None:
    vid, _ = _bench_version()
    with pytest.raises(StepFailed) as exc:
        run_operator(
            "decontaminate",
            {"benchmark_version_id": vid, "benchmark_logical_digest": "f" * 64},
            _input(),
            ROLES,
        )
    assert exc.value.code == "benchmark_digest_changed"


@pytest.mark.parametrize(
    "params",
    [
        {
            "benchmark_version_id": "v",
            "benchmark_logical_digest": "a" * 64,
            "benchmark_source_id": "s",
            "benchmark_revision": "r",
        },
        {"benchmark_version_id": "v"},
        {"benchmark_source_id": "s"},
        {},
    ],
    ids=["both", "half-version", "half-source", "none"],
)
def test_exactly_one_whole_pin(params: dict[str, str], data_dir: Path, clean_db: None) -> None:
    with pytest.raises(StepFailed) as exc:
        run_operator("decontaminate", params, _input(), ROLES)
    assert exc.value.code == "benchmark_pin_invalid"
