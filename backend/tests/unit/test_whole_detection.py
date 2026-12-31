"""A source's detection is always served whole (operator, 2026-12-29).

The J-Lens imports stored ``{text_columns, label_columns}`` only. The Datasets screen's source
drawer read ``detection.reasons`` and ``detection.chat_format`` on it and crashed into the error
boundary. New imports store the whole shape (``detection.declared``); rows stored before are filled
on read (``source_service.whole_detection``)."""

from __future__ import annotations

from src.schemas.answers_sources import SourceDetection
from src.services.sources import source_service
from src.services.sources.detection import declared

LEGACY = {"text_columns": ["existing_label"], "label_columns": []}


def test_a_declared_detection_has_the_served_shape() -> None:
    whole = SourceDetection.model_validate(declared(["token"], "why"))
    assert whole.text_columns == ["token"] and whole.label_columns == []
    assert [r.output for r in whole.reasons] == ["trl_type", "text_columns"]


def test_a_stored_half_detection_is_served_whole_and_keeps_its_values() -> None:
    served = source_service.whole_detection(dict(LEGACY))
    assert served is not None
    whole = SourceDetection.model_validate(served)
    assert whole.text_columns == ["existing_label"] and whole.reasons


def test_a_whole_detection_and_none_pass_unchanged() -> None:
    full = {**declared(["text"], "why"), "trl_type": "language_modeling", "suggested_target": "sft"}
    assert source_service.whole_detection(full) is full
    assert source_service.whole_detection(None) is None
