"""``CalibrationStatus`` is field for field 008's ``CalibrationRef`` minus ``labeler_fingerprint``
(006 FTASKS 11.4; FR-006.38). Read from both schema modules, never a copied list."""

from __future__ import annotations

from typing import get_args

from src.models.enums import GateRule, GateVerdict
from src.schemas import calibration as ours
from src.schemas import dataset_version as theirs


def literals(model: type, field: str) -> set[str]:
    annotation = model.model_fields[field].annotation  # type: ignore[attr-defined]
    values: set[str] = set()
    stack = [annotation]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            values.add(node)
        else:
            stack.extend(get_args(node))
    return values


#: 027-P2 deleted 027-P1's two carve-outs (``CONTRACT_AHEAD_FIELDS``, ``CONTRACT_AHEAD_RULES``):
#: the status, ``GateRule`` and its database check (migration 0055) now hold every 027 key and rule.


def test_field_names_match() -> None:
    assert set(ours.CalibrationStatus.model_fields) == set(theirs.CalibrationRef.model_fields) - {
        "labeler_fingerprint"
    }
    assert set(ours.AurocRef.model_fields) == set(theirs.Auroc.model_fields)
    assert set(ours.CalibrationSetRef.model_fields) == set(theirs.CalibrationSetRef.model_fields)
    # 027 (FTID T8): the calibration gate and its parts, field for field
    pairs = [
        (ours.CalibrationGateStatus, theirs.CalibrationGate),
        (ours.KeptPositivePrecisionRef, theirs.KeptPositivePrecision),
        (ours.CalibrationBandRef, theirs.CalibrationBand),
        (ours.CalibrationBarsRef, theirs.CalibrationBars),
    ]
    for mine, contract in pairs:
        assert set(mine.model_fields) == set(contract.model_fields), mine.__name__
    assert literals(ours.CalibrationGateStatus, "verdict") == literals(
        theirs.CalibrationGate, "verdict"
    )


def test_enum_values_match_008() -> None:
    assert literals(ours.CalibrationStatus, "verdict") == literals(theirs.CalibrationRef, "verdict")
    rules = literals(theirs.CalibrationRef, "rule")
    assert literals(ours.CalibrationStatus, "rule") == rules
    assert {v.value for v in GateVerdict} == literals(theirs.CalibrationRef, "verdict")
    assert {r.value for r in GateRule} == rules
    assert literals(ours.CalibrationSetRef, "licence_class") == literals(
        theirs.CalibrationSetRef, "licence_class"
    )


def test_rows_are_never_shipped() -> None:
    ref = ours.CalibrationSetRef(id="cs_1", licence_class="private_only")
    assert ref.rows_shipped is False
    theirs.CalibrationSetRef.model_validate(ref.model_dump())
