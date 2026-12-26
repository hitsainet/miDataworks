"""The answers of feature 017's large-result routes (``api/v1/endpoints/results.py``), documented
only (023 FTASKS 4.8; DW3: nothing here is enforced at run time).

Each model describes the dict a route or the service behind it builds today; the docstrings name
where. A page's ``rows`` are the rows of the table ``kind`` names, so one row is one of four
shapes (``services/behaviour/results.py:156`` ``full_table``).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..services.behaviour.results import KINDS
from .answers_common import literal_of, may_be_absent
from .answers_misc import ToolNextStep


class ResultOptions(BaseModel):
    """The options that shape an agreement table (``endpoints/results.py:40`` ``_options``); each
    is sent only when it was given, and the other tables take none (``{}``)."""

    column: str = may_be_absent()
    positive_value: str = may_be_absent()
    by: list[str] = may_be_absent()


class ResultCensusRow(BaseModel):
    """A ``census`` row: one carrier cell (``services/behaviour/census.py:49``)."""

    genre: str
    placement: str
    framing: str
    length_band: str
    planned: int
    actual: int
    shortfall: int
    short: bool


class ResultAgreementCounts(BaseModel):
    """A stratum's confusion counts (``services/label_agreement.py:305``)."""

    both_positive: int
    run_only_positive: int
    column_only_positive: int
    both_negative: int


class ResultAgreementRow(BaseModel):
    """An ``agreement`` row: one stratum (``services/label_agreement.py:269`` ``_cell``, under
    ``stratum`` from ``:356``). A figure with nothing measured is the text ``not measured``."""

    #: The stratum's values: keys are the ``by`` columns asked for.
    stratum: dict[str, str]
    rows: int
    scored: int
    coverage: float | None
    compared: int
    counts: ResultAgreementCounts | None
    agreement: float | str
    kappa: float | str
    auroc: float | str


class ResultProofRow(BaseModel):
    """A ``proof`` row: a held-out value, or a near value with its training twin
    (``services/behaviour/results.py:67`` ``_proof_rows``; near values from
    ``services/curation/held_out_proof.py:192``)."""

    split: str
    kind: str = Field(description="held_out or near_value.")
    column: str
    #: The value as the column holds it (its type is the column's).
    value: Any
    #: A near value only: the training value it nearly equals, and its training rows.
    training_value: Any = may_be_absent()
    training_rows: int = may_be_absent()


class ResultLabelRow(BaseModel):
    """A ``labels`` row: one label's score (``services/behaviour/results.py:142`` ``_label_rows``)."""

    row_key: str
    outcome: str
    #: The parsed answer as stored (JSON; its type is the label run's).
    parsed_value: Any
    probability: float | None


class ResultPageAnswer(BaseModel):
    """``GET /results/{kind}/{id}`` (``services/behaviour/results.py:185`` ``page``)."""

    kind: literal_of(KINDS)  # type: ignore[valid-type]
    id: str
    options: ResultOptions
    rows_total: int
    rows: list[ResultCensusRow | ResultAgreementRow | ResultProofRow | ResultLabelRow]
    order: str = Field(description="worst first, or row key for labels.")
    next_page_token: str | None
    next: ToolNextStep
    next_steps: list[ToolNextStep]


class ResultDownloadAnswer(BaseModel):
    """``POST /results/{kind}/{id}/download-url`` (``services/split_download.py:240``
    ``mint_result``)."""

    url: str
    path: str
    absolute: bool
    expires_at: int = Field(description="Unix seconds.")
    kind: literal_of(KINDS)  # type: ignore[valid-type]
    id: str
    options: ResultOptions
    rows: int
    format: str
    note: str | None
