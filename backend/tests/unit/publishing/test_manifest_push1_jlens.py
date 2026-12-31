"""``manifest_builder`` in 026 push 1: the schema knows ``jlens``, no writer emits it (FR-026.6;
FTID I3; PD-026-19; FTASKS 4.1, 4.3, 4.4; controls M-28, M-29).

Both validating entry points fill ``jlens: null`` for the model (it requires the key on every rows
split) and strip it from what they return while ``EMIT_JLENS`` is off. A non-null mark reaching a
writer then is a programming error and raises, so a premature emission is never dropped in
silence. ``with_publication`` checks the document it returns, not only its filled copy (021 R2B-24,
mutated again here as the previous round's fix).

026-P3 (FTASKS 9.2) turned emission on. The push-1 shim stays for a rollback, so its tests run with
``EMIT_JLENS`` set off (``push_1``); the ``test_push_3_*`` tests pin the shipped state.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.services.publishing import manifest_builder as mb
from tests.support.manifest_fixtures import published, rows_manifest

PUBLISHED = published(rows_manifest())["publication"]
FIXTURES = Path(__file__).resolve().parents[1] / "contract" / "fixtures"
BASIS = {"floor": None, "declared": None, "raised_by": []}


def build(content: dict[str, Any]) -> dict[str, Any]:
    doc = rows_manifest()
    return mb.build_document(
        version=doc["version"],
        target=doc["target"],
        sources=doc["sources"],
        content=content,
        caveats=doc["caveats"],
        publication=None,
        sensitivity=None,
        sensitivity_basis=BASIS,
    )


def without_jlens() -> dict[str, Any]:
    """What ``rows_content`` builds today: splits with no ``jlens`` key."""
    content: dict[str, Any] = rows_manifest()["content"]
    for split in content["splits"]:
        del split["jlens"]
    return content


def a_mark() -> dict[str, Any]:
    doc = json.loads((FIXTURES / "jlens_manifests" / "replication_eval.json").read_bytes())
    mark: dict[str, Any] = doc["content"]["splits"][1]["jlens"]
    assert mark is not None
    return mark


@pytest.fixture(autouse=True)
def push_1(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if not request.node.name.startswith("test_push_3"):
        monkeypatch.setattr(mb, "EMIT_JLENS", False)


def test_push_3_emission_is_on() -> None:
    """M-04p3: ``EMIT_JLENS = False`` → red (026-P3 ships the marks)."""
    assert mb.EMIT_JLENS is True


def test_push_3_a_mark_is_written_at_build() -> None:
    content = rows_manifest()["content"]
    content["splits"][1]["jlens"] = a_mark()
    data = build(content)
    assert data["content"]["splits"][1]["jlens"] == a_mark()
    assert data["content"]["splits"][0]["jlens"] is None


def test_push_3_a_stored_pre026_manifest_still_publishes() -> None:
    """A manifest stored before 026 (no ``jlens`` key) reads back as given, valid."""
    stored = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    out = mb.with_publication(stored, PUBLISHED)
    assert {k: v for k, v in out.items() if k != "publication"} == {
        k: v for k, v in stored.items() if k != "publication"
    }


def test_push_3_a_jlens_caveat_is_written() -> None:
    doc = rows_manifest()
    caveat = {
        "code": "jlens_overlap_not_checked",
        "severity": "amber",
        "message": "m",
        "detail": {},
    }
    data = mb.build_document(
        version=doc["version"],
        target=doc["target"],
        sources=doc["sources"],
        content=without_jlens(),
        caveats=[*doc["caveats"], caveat],
        publication=None,
        sensitivity=None,
        sensitivity_basis=BASIS,
    )
    assert caveat in data["caveats"]


@pytest.mark.parametrize("given", ["absent", "null"])
def test_build_document_writes_no_jlens_key(given: str) -> None:
    """FR-026.6: the model validates a filled document, the written one has no key."""
    content = without_jlens() if given == "absent" else rows_manifest()["content"]
    data = build(content)
    assert [s["wsp"] for s in data["content"]["splits"]] == [None, None]
    assert all("jlens" not in s for s in data["content"]["splits"])


def test_build_document_emits_null_when_emission_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The strip is what removes the key (push 3's behaviour, one switch away)."""
    monkeypatch.setattr(mb, "EMIT_JLENS", True)
    data = build(without_jlens())
    assert [s["jlens"] for s in data["content"]["splits"]] == [None, None]


def test_a_mark_under_push_1_raises_at_build() -> None:
    """M-29: deleting the raise lets a premature mark through (silently stripped)."""
    content = rows_manifest()["content"]
    content["splits"][1]["jlens"] = a_mark()
    with pytest.raises(mb.PrematureJlensMark) as caught:
        build(content)
    assert "'test'" in str(caught.value)


def test_a_mark_under_push_1_raises_at_publication() -> None:
    doc = rows_manifest()
    doc["content"]["splits"][1]["jlens"] = a_mark()
    with pytest.raises(mb.PrematureJlensMark):
        mb.with_publication(doc, PUBLISHED)


def test_with_publication_returns_a_stored_document_without_jlens() -> None:
    """A stored pre-026 manifest (``pre026_manifest.json``, a real stored publish) reads back
    without the key; one carrying ``jlens: null`` is stripped."""
    stored = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    out = mb.with_publication(stored, PUBLISHED)
    assert out["publication"] == PUBLISHED
    assert all("jlens" not in s for s in out["content"]["splits"])
    assert {k: v for k, v in out.items() if k != "publication"} == {
        k: v for k, v in stored.items() if k != "publication"
    }
    nulls = mb.with_publication(rows_manifest(), PUBLISHED)
    assert all("jlens" not in s for s in nulls["content"]["splits"])


def test_with_publication_validates_the_document_it_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-28 (021 R2B-24's fix, mutated again): the file checks the returned document (no
    ``jlens`` key) as well as the filled copy (``jlens: null``); payload and count."""
    seen: list[dict[str, Any]] = []
    real = mb.validate_against_file

    def spy(document: Any) -> None:
        seen.append(json.loads(json.dumps(dict(document))))
        real(document)

    monkeypatch.setattr(mb, "validate_against_file", spy)
    out = mb.with_publication(rows_manifest(), PUBLISHED)
    assert len(seen) == 2
    filled, returned = seen
    assert all(s["jlens"] is None for s in filled["content"]["splits"])
    assert returned == out and all("jlens" not in s for s in returned["content"]["splits"])


def test_a_jlens_caveat_under_push_1_raises_at_build() -> None:
    """026 FTASKS 7.3: a ``jlens_*`` caveat is as premature as a mark (M-PCAV)."""
    doc = rows_manifest()
    caveat = {
        "code": "jlens_overlap_not_checked",
        "severity": "amber",
        "message": "m",
        "detail": {},
    }
    with pytest.raises(mb.PrematureJlensMark) as caught:
        mb.build_document(
            version=doc["version"],
            target=doc["target"],
            sources=doc["sources"],
            content=without_jlens(),
            caveats=[*doc["caveats"], caveat],
            publication=None,
            sensitivity=None,
            sensitivity_basis=BASIS,
        )
    assert "jlens_overlap_not_checked" in str(caught.value)
