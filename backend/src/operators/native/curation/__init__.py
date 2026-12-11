"""Feature 004's native operators: ``CURATION_OPERATORS`` is THE list (FTDD 004 §6.1, §6.2).

Imported once, by 003's ``operators/native/registrations.py``; the reachability test builds the
live registry and finds every entry, and deleting that import turns it red (M14).

``REPORT_OPERATORS`` maps a report kind to the operator whose ``name@version`` and manifest hash
identify a stored report (``services/curation/report_service.identity_of``), so a report computed
by the API, the worker or a recipe step carries one identity.
"""

from __future__ import annotations

from .cell_balancer import CellBalancer
from .chat_json_parser import ChatJsonParser
from .cluster import Cluster, ClusterBalancer
from .cluster_embedding import ClusterEmbedding
from .contamination import ContaminationCheck, Decontaminate, DecontaminateV11
from .dedup_embedding import DedupEmbedding
from .dedup_exact import DedupExact
from .dedup_minhash import DedupMinhash
from .drop_listed_rows import DropLeakagePairs, DropLeakagePairsV11
from .filters import EmptyContent, LengthBand, NgramRepetition, TurnCountBand
from .label_balancer import LabelBalancer
from .leakage_check import LeakageCheck
from .metadata_value_filter import MetadataValueFilter
from .normaliser import Normaliser
from .profile import Profile
from .sample import Sample, SampleV11
from .shortcut_audit import ShortcutAudit
from .split import Split, SplitV11, SplitV12, SplitV13
from .trl_validate import TrlValidate
from .truncate import TruncateChars

CURATION_OPERATORS: tuple[type, ...] = (
    ShortcutAudit,
    CellBalancer,
    LabelBalancer,
    MetadataValueFilter,
    # PII run F-4 (2026-10-21): the leakage repair D-4's next step names
    DropLeakagePairs,
    # FU-7a gap (q): AFTER @1.0.0, so current_version('drop_leakage_pairs') is 1.1.0
    DropLeakagePairsV11,
    Split,
    # 017 (FR-017.1): AFTER split@1.0.0, so current_version('split') is 1.1.0 (FTID I3)
    SplitV11,
    SplitV12,
    # 021 (FR-021.6): AFTER split@1.2.0, so current_version('split') is 1.3.0 (FTID I3)
    SplitV13,
    Sample,
    # 017 (FR-017.38): AFTER sample@1.0.0, so current_version('sample') is 1.1.0 (FTID I3)
    SampleV11,
    Normaliser,
    ChatJsonParser,
    DedupExact,
    LengthBand,
    TurnCountBand,
    EmptyContent,
    NgramRepetition,
    TrlValidate,
    DedupMinhash,
    DedupEmbedding,
    LeakageCheck,
    Profile,
    ContaminationCheck,
    Decontaminate,
    # 026 (FR-026.19): AFTER @1.0.0, so current_version("decontaminate") is 1.1.0 (a version pin)
    DecontaminateV11,
    Cluster,
    ClusterBalancer,
    ClusterEmbedding,
    # 026 (FR-026.10; FTID I4): the J-Lens fitting corpus's character cut
    TruncateChars,
)

REPORT_OPERATORS: dict[str, type] = {
    "shortcut_audit": ShortcutAudit,
    "leakage": LeakageCheck,
    "profile": Profile,
    "contamination": ContaminationCheck,
    "clusters": Cluster,
}
