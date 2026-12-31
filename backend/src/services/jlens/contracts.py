"""The shipped columns of each J-Lens set kind (feature 026; FTDD §4.3; FTID §11).

Data only: ``docs/jlens-sets.md``'s column table lists the same names, pinned by
``tests/unit/jlens/test_contracts_doc.py``. ``replication_eval`` keeps the columns it was imported
with (a mark only), so it names none.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KindColumns:
    #: the columns every shipped split of the kind holds
    columns: tuple[str, ...]
    #: the split the kind ships in, when it is fixed
    split: str | None
    note: str


ANNOTATION_FEATURES = (
    "feature_id",
    "sae_id",
    "model_id",
    "layer",
    "surface",
    "existing_label",
    "existing_labeler",
    "top_tokens",
    "workspace_class",
    "lens_kurtosis",
    "lexical_disagreement",
    "lens_ref",
    "gate_decision",
    "gate_lens_sha256",
    "gate_override",
    "lens_identity_check",
)

#: The content columns of an annotation set, so its row key names the feature: the SAE and the
#: feature (identity), plus what a judge reads (the label and the readout tokens). Keyed on the
#: label alone, every feature sharing a placeholder label (``""``, ``feature_00018`` shapes repeat
#: across pulls) collapsed into ONE row key and one verdict landed on all of them (026 task 19.0,
#: 2026-12-25: 64 rows, 45 keys, one key over 20 features). Every other column is metadata.
ANNOTATION_KEY_COLUMNS = ("sae_id", "feature_id", "existing_label", "top_tokens")

COLUMNS: dict[str, KindColumns] = {
    "fit_corpus": KindColumns(
        ("text", "original_chars", "origin", "concept"),
        "fit",
        "exactly n rows, each stripped and inside the character band; concept is null on "
        "baseline rows",
    ),
    "minimal_pairs": KindColumns(
        ("concept", "answer", "pair_id", "pair_role"),
        None,
        "plus the text column and the chain's pair provenance; both rows of a pair in one split",
    ),
    "watchlist_calibration": KindColumns(
        ("label", "source_kind", "label_origin"),
        None,
        "plus the text column; label is present or absent; no threshold column",
    ),
    "control_vocabulary": KindColumns(("token",), "control", "unique, non-empty strings"),
    "annotation_features": KindColumns(
        ANNOTATION_FEATURES,
        "features",
        "every value as miWorkbench serves it, never a placeholder",
    ),
    "annotation_labels": KindColumns(
        (*ANNOTATION_FEATURES, "verdict", "effective_label"),
        None,
        "plus one verdict column per judge and an optional readout_class; gate columns on every row",
    ),
    "replication_eval": KindColumns((), None, "as imported; the mark only"),
}
