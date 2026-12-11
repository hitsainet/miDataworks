"""Status and state enums are published, from the code's own constants (023 FR-023.7, DT2; FTASKS 3.4).

Each row names a definition of the committed contract, its field, and the constant the code keeps
the closed set in. The constant is IMPORTED and compared with the published ``enum``; no source text
is read. A value added to a constant without regenerating turns its row red (and the pin too).

Not typed (FTASKS 3.2), with why:
- ``DatasetSummary.state``: derived for the card from the dataset's versions and slots, no stored set;
- ``ChainStage.state``: ``pending`` or the state of whichever run or job the stage started (several sets);
- ``LabelOut.steering_state``, ``SampleResult.steering_state``: free text from the labeler's report
  (``labeling_rules.NOT_REPORTED`` and miServer's report), no closed set here;
- ``KeepShareResult.status``: a job status read from a miServer answer, not this app's;
- ``EndpointTestResult.lease_state``: miServer's lease state, read from its answer.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.models.approval import APPROVAL_STATUSES
from src.models.detector_send import SEND_STATES, STEP_KINDS, STEP_STATES
from src.models.enums import ReviewQueueState, VersionState
from src.models.generation import RUN_STATES as GENERATION_RUN_STATES
from src.models.job import JOB_STATUSES
from src.models.label_run import RUN_STATES as LABEL_RUN_STATES
from src.models.minimal_pair_chain import CHAIN_STATES
from src.models.publish import BuildStatus, CheckRunStatus, ExportStatus, PublishStatus
from src.models.source_enums import SourceState
from src.schemas.answers_contract import CONTRACT_PATH


def _values(enum: Any) -> list[str]:
    return [member.value for member in enum]


ROWS: list[tuple[str, str, list[str]]] = [
    ("JobOut", "status", list(JOB_STATUSES)),
    ("ApprovalOut", "status", list(APPROVAL_STATUSES)),
    ("ApproveBatchItem", "status", [*APPROVAL_STATUSES, "unknown"]),
    ("VersionOut", "state", _values(VersionState)),
    ("VersionSummary", "state", _values(VersionState)),
    ("BuildOut", "status", _values(BuildStatus)),
    ("src__schemas__publishing__BuildAccepted", "status", _values(BuildStatus)),
    ("CheckRunOut", "status", _values(CheckRunStatus)),
    ("PublishOut", "status", _values(PublishStatus)),
    ("ExportOut", "status", _values(ExportStatus)),
    ("SourceSummary", "state", _values(SourceState)),
    ("SourceOut", "state", _values(SourceState)),
    ("LabelRunOut", "state", list(LABEL_RUN_STATES)),
    ("LabelAgreementOut", "run_state", list(LABEL_RUN_STATES)),
    ("GenerationRunOut", "state", list(GENERATION_RUN_STATES)),
    ("ChainRef", "state", list(CHAIN_STATES)),
    ("MinimalPairChainOut", "state", list(CHAIN_STATES)),
    ("ReviewQueueOut", "state", _values(ReviewQueueState)),
    # The documented-only detector-send models (FTID §3.4): ``literal_of`` the model constants.
    ("DetectorSendAnswer", "state", list(SEND_STATES)),
    ("DetectorSendSummary", "state", list(SEND_STATES)),
    ("SendStarted", "state", list(SEND_STATES)),
    ("GroupSendItem", "state", list(SEND_STATES)),
    ("SendResumed", "state", list(SEND_STATES)),
    ("SendStepAnswer", "state", list(STEP_STATES)),
    ("SendStepAnswer", "step", list(STEP_KINDS)),
    ("SendCancelled", "status", list(JOB_STATUSES)),
]


@pytest.fixture(scope="module")
def defs() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))["$defs"]
    return loaded


@pytest.mark.parametrize(("model", "field", "values"), ROWS, ids=[f"{m}.{f}" for m, f, _ in ROWS])
def test_the_published_enum_is_the_constant(
    defs: dict[str, Any], model: str, field: str, values: list[str]
) -> None:
    assert model in defs, f"{model} is not in the contract's $defs"
    assert defs[model]["properties"][field].get("enum") == values


def test_the_batch_item_set_is_the_schema_modules() -> None:
    from src.schemas.approvals import BATCH_ITEM_STATUSES

    assert list(BATCH_ITEM_STATUSES) == [*APPROVAL_STATUSES, "unknown"]


def test_an_enum_is_published_not_enforced() -> None:
    """DT2: the enforced models keep serving whatever the row holds; only the document changes."""
    from src.schemas.jobs import JobOut

    assert JobOut.model_fields["status"].annotation is str
