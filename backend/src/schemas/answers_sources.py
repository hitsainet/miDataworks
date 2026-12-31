"""The answers of three feature-001 source routes (``api/v1/endpoints/sources.py``), documented
only (023 FTASKS 4.7; DW3: nothing here is enforced at run time): the Hub preview's own answer
(its pending approval is the gate's, FTASKS 5.1), the Hub search and the source profile.

Each model describes the dict a route or the service behind it builds today; the docstrings name
where. The three by-status routes of this router are left to 5.4.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..models.enums import values
from ..models.source_enums import LicenceOrigin
from ..services.sources.detection import CHAT_FORMATS, TRL_FORMATS, TRL_TYPES
from .answers_common import literal_of, may_be_absent

# --- POST /sources/hf/preview ---------------------------------------------------------------


class HfPreviewSplit(BaseModel):
    """One split of the chosen config (``services/sources/preview_service.py:96``)."""

    name: str
    rows: int | None
    bytes: int | None


class HfPreviewColumn(BaseModel):
    """One column the viewer's first rows declare (``services/sources/preview_service.py:68``)."""

    name: str
    type: str


class HfPreviewLicence(BaseModel):
    """The licence as the Hub states it (``services/sources/licence.py:30`` ``licence_from_hub``)."""

    #: The card's ``license`` value as the Hub returned it (a string or a list), the one
    #: ``license:`` tag, the list of tags, or ``null``: its type is the card author's.
    raw: str | list[str] | None
    display: str
    origin: literal_of(values(LicenceOrigin))  # type: ignore[valid-type]


class SourceDetectionReason(BaseModel):
    """Why detection answered what it did (``services/sources/detection.py:243``)."""

    output: str = Field(description="The detection output the reason explains.")
    reason: str


class SourceDetection(BaseModel):
    """Detection on the sample (``services/sources/detection.py:66`` ``Detection.as_dict``)."""

    provenance: str | None
    detector_version: str
    trl_type: literal_of(TRL_TYPES)  # type: ignore[valid-type]
    trl_format: literal_of(TRL_FORMATS) | None  # type: ignore[valid-type]
    chat_format: literal_of(CHAT_FORMATS)  # type: ignore[valid-type]
    text_columns: list[str]
    label_columns: list[str]
    suggested_target: str
    reasons: list[SourceDetectionReason]


class HfViewerUnavailable(BaseModel):
    """A viewer part that did not answer (``clients/hf_hub.py:34`` ``ViewerUnavailable``)."""

    part: str
    reason: str


class HfViewerSize(BaseModel):
    """The Hub dataset viewer's ``/size`` entry for the config, or for the whole dataset when it
    lists no config entry (``services/sources/preview_service.py:52``), passed through unchanged."""

    dataset: str
    config: str = may_be_absent(description="Absent on the dataset-level entry.")
    num_bytes_original_files: int | None
    num_bytes_parquet_files: int | None
    num_bytes_memory: int | None
    num_rows: int | None
    num_columns: int = may_be_absent(description="Absent on the dataset-level entry.")
    estimated_num_rows: int | None = may_be_absent()


class HfPreviewAnswer(BaseModel):
    """``POST /sources/hf/preview``, the preview itself (``services/sources/preview_service.py:32``
    ``build_preview``, run in the worker)."""

    repo_id: str
    requested_ref: str | None
    resolved_commit: str
    head_commit: str | None
    viewer_commit_note: str | None
    configs: list[str]
    config: str | None
    splits: list[HfPreviewSplit]
    split: str | None
    columns: list[HfPreviewColumn]
    #: Up to 100 sample rows, keys are the dataset's column names; a long string cell is
    #: ``{truncated, text, length}`` instead of the text (``preview_service.py:26``).
    sample_rows: list[dict[str, Any]]
    licence: HfPreviewLicence
    gated: str | None = Field(description="The Hub's gating (lower case), or null.")
    size: HfViewerSize | None = Field(
        description="The Hub viewer's size of the config (or of the dataset), as the Hub sent it."
    )
    detection: SourceDetection | None
    unavailable: list[HfViewerUnavailable]


# --- POST /sources/hf/search ----------------------------------------------------------------


class HfSearchItem(BaseModel):
    """One candidate dataset (``services/sources/search_service.py:24`` ``summarise``)."""

    repo_id: str
    licence: str | None
    licences: list[str]
    downloads: int | None
    likes: int | None
    last_modified: str | None
    #: ``false``, or the Hub's gating mode (``"auto"``, ``"manual"``) as it sent it.
    gated: bool | str
    private: bool
    size_category: str | None
    task_categories: list[str]
    languages: list[str]
    description: str | None


class HfSearchAnswer(BaseModel):
    """``POST /sources/hf/search`` (``services/sources/search_service.py:43`` ``search``)."""

    query: str
    licences: list[str]
    items: list[HfSearchItem]
    total: int
    next_step: str = Field(description="One line on what to call next.")


# --- POST /sources/{source_id}/profile ------------------------------------------------------


class SourceValueShare(BaseModel):
    """One value of a value column (``services/sources/profile_service.py:73``)."""

    value: str | None
    rows: int
    share: float


class SourceValueShares(BaseModel):
    """A value column's shares (``services/sources/profile_service.py:70``)."""

    distinct: int
    top: list[SourceValueShare]
    other_rows: int
    other_share: float


class SourceLengthQuantiles(BaseModel):
    """Text-length quantiles (``services/sources/profile_service.py:92``; ``QUANTILES``)."""

    p0: float | None
    p5: float | None
    p25: float | None
    p50: float | None
    p75: float | None
    p95: float | None
    p100: float | None


class SourceTextLengths(BaseModel):
    """A text column's lengths (``services/sources/profile_service.py:90``)."""

    unit: str = Field(description="Always characters.")
    quantiles: SourceLengthQuantiles
    mean: float | None
    empty_or_null: int


class SourceSplitProfile(BaseModel):
    """One split's statistics (``services/sources/profile_service.py:25`` ``_split_profile``)."""

    rows: int
    #: Null rows per column: keys are the split's column names.
    nulls: dict[str, int]
    #: Keys are the value columns asked for.
    values: dict[str, SourceValueShares]
    #: Keys are the text columns described.
    lengths: dict[str, SourceTextLengths]


class SourceProfileAnswer(BaseModel):
    """``POST /sources/{source_id}/profile`` (``endpoints/sources.py:607``, with
    ``services/sources/profile_service.py:104`` ``profile``)."""

    source_id: str
    display_name: str
    cap_rows: int = Field(description="SOURCE_PROFILE_MAX_ROWS in force.")
    #: One profile per split read: keys are the source's split names.
    splits: dict[str, SourceSplitProfile]
