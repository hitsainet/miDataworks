"""``refuse_sensitive_fit_corpus`` on a built version (feature 026, FR-026.13; FTID I8; FTASKS
6.4): the export start refuses a sensitive fitting corpus; another kind, or a fitting corpus that
is not sensitive, passes the check. The refusal names ids, never row text."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.database import sync_session_factory
from src.core.errors import AppError
from src.services.exports.export_service import request_export
from src.services.jlens.sensitive import refuse_sensitive_fit_corpus
from tests.support import db_factories as f

FIT = {
    "format": "dw.recipe/v1",
    "steps": [{"operator": "split", "version": "1.2.0", "params": {}}],
    "jlens": {
        "set_kind": "fit_corpus",
        "model_id": "m",
        "params": {"n": 100, "min_chars": 1, "max_chars": 9, "seed": 0},
    },
}
OTHER = {**FIT, "jlens": {"set_kind": "control_vocabulary", "model_id": "m"}}


def _version(db, body, sensitivity):  # type: ignore[no-untyped-def]
    _, rev = f.recipe(db, body)
    return f.version(
        db, recipe_hash=rev.recipe_hash, recipe_revision_id=rev.id, sensitivity=sensitivity
    )


@pytest.mark.parametrize("when", ["finalize", "publish", "export", "send"])
def test_a_sensitive_fitting_corpus_is_refused(clean_db: None, data_dir: Path, when: str) -> None:
    with sync_session_factory()() as db:
        v = _version(db, FIT, "sensitive")
        with pytest.raises(AppError) as caught:
            refuse_sensitive_fit_corpus(db, when, version=v)
    assert caught.value.code == "jlens_sensitive_fit_corpus" and caught.value.status_code == 409
    assert caught.value.details["when"] == when
    assert caught.value.details["sensitive"][0]["version_id"] == str(v.id)


@pytest.mark.parametrize(
    ("body", "value"), [(OTHER, "sensitive"), (FIT, "not_sensitive"), (FIT, None)]
)
def test_others_pass(clean_db: None, data_dir: Path, body: dict, value: str | None) -> None:
    with sync_session_factory()() as db:
        refuse_sensitive_fit_corpus(db, "export", version=_version(db, body, value))


def test_an_unknown_point_is_a_programming_error(clean_db: None, data_dir: Path) -> None:
    with sync_session_factory()() as db, pytest.raises(ValueError):
        refuse_sensitive_fit_corpus(db, "somewhere", version=_version(db, FIT, None))


def test_the_export_start_refuses(clean_db: None, data_dir: Path) -> None:
    with sync_session_factory()() as db:
        v = _version(db, FIT, "sensitive")
        db.commit()
        with pytest.raises(AppError) as caught:
            request_export(
                db,
                {"target": "miforge_set", "version_id": str(v.id)},
                started_by="op",
                origin="operator",
            )
    assert caught.value.code == "jlens_sensitive_fit_corpus"
    assert caught.value.details["when"] == "export"
