"""The threshold register (027 FR-027.25; ENH-018 BR-004; FTDD 027 section 6).

Every gate constant the ENH-018 findings' threshold table lists (``research/miDataworks-findings.md``,
"Threshold table") and every bar 027 introduces (FPRD section 10), each with its source: a paper
(arXiv id and page), an operator decision, ``derived`` (computed from another figure), or
``to_be_measured`` with the experiment that would set it.

Guarantees:
- values are read from their modules at call time (FTID IC-4), never copied: a test compares each
  entry with the live constant, so an entry cannot drift from the code;
- an inline literal with no name of its own is registered with its location and the value it holds
  (``attribute`` None); the same test reads the location's line;
- every entry has a source; the nine provisional bars the operator approved carry
  ``source.ref == "Q-OP-21"`` (operator, 2026-12-16) and stay ``to_be_measured``.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Literal

SourceKind = Literal["paper", "operator", "to_be_measured", "derived"]
#: The operator's approval of the provisional bars (FPRD 027 section 10, OQ-2)
PROVISIONAL_APPROVAL = "Q-OP-21"


@dataclass(frozen=True)
class Source:
    kind: SourceKind
    ref: str | None = None
    experiment: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "ref": self.ref, "experiment": self.experiment}


@dataclass(frozen=True)
class Threshold:
    name: str
    #: dotted module under ``src`` (``services.calibration.constants``), or ``core.config`` for a
    #: setting read through ``get_settings()``
    module: str
    #: the attribute (or setting) holding the value; None for an inline literal at ``location``
    attribute: str | None
    gates: str
    source: Source
    unit: str | None = None
    #: an inline literal's value and where it sits (``path:line`` under ``src/``)
    literal: float | int | None = None
    location: str | None = None
    #: the findings' threshold-table row(s) this entry answers (1-based, table order)
    finding_rows: tuple[int, ...] = ()

    def value(self) -> Any:
        if self.attribute is None:
            return self.literal
        if self.module == "core.config":
            from ..core.config import get_settings

            return getattr(get_settings(), self.attribute)
        return getattr(importlib.import_module(f"src.{self.module}"), self.attribute)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "module": self.module,
            "attribute": self.attribute,
            "location": self.location,
            "value": self.value(),
            "unit": self.unit,
            "gates": self.gates,
            "source": self.source.as_dict(),
            "finding_rows": list(self.finding_rows),
        }


def _tbm(experiment: str, *, approved: bool = False) -> Source:
    return Source("to_be_measured", PROVISIONAL_APPROVAL if approved else None, experiment)


CAL = "services.calibration.constants"
CFG = "core.config"

REGISTER: tuple[Threshold, ...] = (
    # --- calibration (findings rows 1-10) -------------------------------------------------------
    Threshold(
        "C3_DEFAULT_LOWER_BOUND",
        CAL,
        "C3_DEFAULT_LOWER_BOUND",
        "Ranking gate pass with no target and no rater ceiling",
        Source("operator", "C3 (006 decision)", "label-noise study"),
        "AUROC",
        finding_rows=(1,),
    ),
    Threshold(
        "BOOTSTRAP_RESAMPLES",
        CAL,
        "BOOTSTRAP_RESAMPLES",
        "Precision of interval ends",
        _tbm("repeat with other seeds; the count where ci_low moves under 0.005"),
        "resamples",
        finding_rows=(2,),
    ),
    Threshold(
        "RATER_DRAWS",
        CAL,
        "RATER_DRAWS",
        "Held-out-rater ceiling",
        _tbm("variance of the ceiling against draws on a real audit"),
        "draws",
        finding_rows=(3,),
    ),
    Threshold(
        "MIN_RATINGS_FOR_CEILING",
        CAL,
        "MIN_RATINGS_FOR_CEILING",
        "Whether a ceiling is valid",
        _tbm("N01 simulation with raters per row as the variable"),
        "ratings",
        finding_rows=(4,),
    ),
    Threshold(
        "MIN_PER_CLASS_ROWS",
        CAL,
        "MIN_PER_CLASS_ROWS",
        "The small-class flag (F09)",
        _tbm("dw-auroc-coverage", approved=True),
        "rows",
        finding_rows=(5,),
    ),
    Threshold(
        "RELIABILITY_BINS",
        CAL,
        "RELIABILITY_BINS",
        "Reliability table and ECE bins",
        _tbm("dw-ece-bins", approved=True),
        "bins",
        finding_rows=(6,),
    ),
    Threshold(
        "RELIABILITY_MIN_ROWS",
        CAL,
        "RELIABILITY_MIN_ROWS",
        "A reliability bin's sparse flag",
        _tbm("dw-ece-bins"),
        "rows",
        finding_rows=(6,),
    ),
    Threshold(
        "CIRCULARITY_LIMIT",
        CAL,
        "CIRCULARITY_LIMIT",
        "Circular-label warning",
        _tbm("AUROC between two independent human passes"),
        "AUROC",
        finding_rows=(7,),
    ),
    Threshold(
        "FIXED_POSITION_MIN_ROWS",
        CAL,
        "FIXED_POSITION_MIN_ROWS",
        "Position check runs",
        _tbm("power for the position effect worth catching"),
        "rows",
        finding_rows=(8,),
    ),
    Threshold(
        "PERMUTATIONS",
        CAL,
        "PERMUTATIONS",
        "Permutation test resolution",
        _tbm("set from the alpha in use (200 cannot support alpha below 0.005)"),
        "permutations",
        finding_rows=(9,),
    ),
    Threshold(
        "AUDIT_MIN",
        CAL,
        "AUDIT_MIN",
        "Audit draw size",
        Source("operator", "R-03.40, T-26", "interval width against n (F09, N01)"),
        "rows",
        finding_rows=(10,),
    ),
    Threshold(
        "AUDIT_MAX",
        CAL,
        "AUDIT_MAX",
        "Audit draw size",
        Source("operator", "R-03.40, T-26", "interval width against n (F09, N01)"),
        "rows",
        finding_rows=(10,),
    ),
    Threshold(
        "ECE_MAX",
        CAL,
        "ECE_MAX",
        "Calibration gate: ECE (F01)",
        _tbm("dw-calibration-bars", approved=True),
        "ECE",
    ),
    Threshold(
        "KEPT_PRECISION_MIN",
        CAL,
        "KEPT_PRECISION_MIN",
        "Calibration gate: kept-positive precision lower bound (F01)",
        _tbm("dw-calibration-bars", approved=True),
        "precision",
    ),
    Threshold(
        "RATER_MARGIN",
        CAL,
        "RATER_MARGIN",
        "Paired rater rule (N01)",
        _tbm("dw-rater-margin", approved=True),
        "AUROC",
    ),
    Threshold(
        "PAIRED_MIN_ROWS",
        CAL,
        "PAIRED_MIN_ROWS",
        "Paired rater rule gives a verdict only at or above this many rows (N01)",
        Source("operator", "FR-027.11 amendment (operator, 2026-12-18)", None),
        "rows",
    ),
    # --- agreement (rows 11-15) ------------------------------------------------------------------
    Threshold(
        "KAPPA_CLOSE",
        "services.label_agreement",
        "KAPPA_CLOSE",
        "Agreement note: close",
        _tbm("dw-kappa-bands", approved=True),
        "kappa",
        finding_rows=(11,),
    ),
    Threshold(
        "KAPPA_PARTIAL",
        "services.label_agreement",
        "KAPPA_PARTIAL",
        "Agreement note: partial",
        _tbm("dw-kappa-bands", approved=True),
        "kappa",
        finding_rows=(11,),
    ),
    Threshold(
        "share note",
        "services.label_agreement",
        None,
        "Positive-share note",
        _tbm("interval of the difference in shares at the compared n"),
        "share",
        literal=0.15,
        location="services/label_agreement.py: run_share + 0.15",
        finding_rows=(12,),
    ),
    Threshold(
        "judge_parse_failure_stop_share",
        CFG,
        "judge_parse_failure_stop_share",
        "Stops a label run",
        _tbm("parse-failure rates over past runs, high percentile of healthy runs"),
        "share",
        finding_rows=(13,),
    ),
    Threshold(
        "judge_parse_failure_min_rows",
        CFG,
        "judge_parse_failure_min_rows",
        "Stops a label run",
        _tbm("parse-failure rates over past runs"),
        "rows",
        finding_rows=(13,),
    ),
    Threshold(
        "keep_share_sample_rows",
        CFG,
        "keep_share_sample_rows",
        "Keep-share interval width",
        Source("derived", "Wilson half-width about ±0.05 at 400 rows"),
        "rows",
        finding_rows=(14,),
    ),
    Threshold(
        "second_opinion_instructed_rate",
        CFG,
        "second_opinion_instructed_rate",
        "Second-opinion sample",
        _tbm("power for the disagreement rate that matters"),
        "share",
        finding_rows=(15,),
    ),
    Threshold(
        "second_opinion_instructed_min",
        CFG,
        "second_opinion_instructed_min",
        "Second-opinion sample",
        _tbm("power for the disagreement rate that matters"),
        "rows",
        finding_rows=(15,),
    ),
    Threshold(
        "DS_MIN_ROWS",
        "services.labeling.aggregation",
        "DS_MIN_ROWS",
        "Dawid-Skene aggregation allowed",
        _tbm("dw-ds-min-rows", approved=True),
        "rows",
    ),
    # --- leakage and dedup (rows 16-23) ------------------------------------------------------------
    Threshold(
        "DEFAULT_THRESHOLD (leakage)",
        "services.curation.leakage_service",
        "DEFAULT_THRESHOLD",
        "Near-duplicate pair",
        Source("paper", "arXiv 2107.06499 p.13"),
        "Jaccard",
        finding_rows=(16,),
    ),
    Threshold(
        "threshold (dedup_minhash)",
        "operators.native.curation.dedup_minhash",
        None,
        "Near-duplicate row",
        Source("paper", "arXiv 2107.06499 p.13"),
        "Jaccard",
        literal=0.8,
        location="operators/native/curation/dedup_minhash.py: param(params, 'threshold', 0.8)",
        finding_rows=(16,),
    ),
    Threshold(
        "DEFAULT_SIZE",
        "services.curation.leakage_service",
        "DEFAULT_SIZE",
        "Shingle width",
        Source("paper", "arXiv 2107.06499 p.13"),
        "words",
        finding_rows=(17,),
    ),
    Threshold(
        "NEAR_RECALL",
        "services.curation.leakage_service",
        "NEAR_RECALL",
        "Candidate chance at the threshold",
        Source("derived", "the layout's candidate chance, stated as recall_at_threshold"),
        "chance",
        finding_rows=(18,),
    ),
    Threshold(
        "MAX_NEAR_COMPARISONS",
        "services.curation.leakage_service",
        "MAX_NEAR_COMPARISONS",
        "Cap on candidate pairs",
        _tbm("timing run on the target host"),
        "comparisons",
        finding_rows=(19,),
    ),
    Threshold(
        "curation_minhash_permutations",
        CFG,
        "curation_minhash_permutations",
        "Estimate noise (candidates now confirmed exactly)",
        Source("derived", "estimates are confirmed exactly since 027 (F05)"),
        "permutations",
        finding_rows=(20,),
    ),
    Threshold(
        "DEDUP_RECALL",
        "operators.native.curation.dedup_minhash",
        "DEDUP_RECALL",
        "Dedup layout recall at the threshold (replaces the fixed 8 by 16 layout and the 0.5 "
        "preview layout)",
        Source("derived", "recall_layout: the S-curve at the threshold"),
        "chance",
        finding_rows=(21, 22),
    ),
    Threshold(
        "REPRESENTATIVES_PER_BUCKET",
        "services.curation.minhash",
        "REPRESENTATIVES_PER_BUCKET",
        "Dedup 1.1.0 comparisons per bucket",
        _tbm("recall on dense templated data"),
        "rows",
    ),
    Threshold(
        "threshold (dedup_embedding)",
        "operators.native.curation.dedup_embedding",
        None,
        "Embedding duplicate",
        _tbm("hand-label pairs by cosine bin per embedding model"),
        "cosine",
        literal=0.95,
        location="operators/native/curation/dedup_embedding.py: param(params, 'threshold', 0.95)",
        finding_rows=(23,),
    ),
    # --- contamination, overlap (rows 24-29) ------------------------------------------------------
    Threshold(
        "DEFAULT_N",
        "services.curation.contamination_service",
        "DEFAULT_N",
        "N-gram width",
        Source("paper", "arXiv 2005.14165 App. C p.43"),
        "words",
        finding_rows=(24,),
    ),
    Threshold(
        "contamination row rule",
        "services.curation.contamination_service",
        None,
        "Rows overlapping count",
        _tbm("benchmark-free corpus: base rate of chance 13-grams"),
        "share",
        literal=0,
        location="services/curation/contamination_service.py: share > 0",
        finding_rows=(25,),
    ),
    Threshold(
        "BOILERPLATE_MIN_ROWS",
        "services.curation.contamination_service",
        "BOILERPLATE_MIN_ROWS",
        "Boilerplate n-grams ignored",
        Source("paper", "arXiv 2005.14165 App. C p.43"),
        "rows",
        finding_rows=(26,),
    ),
    Threshold(
        "threshold (decontaminate)",
        "operators.native.curation.contamination",
        None,
        "Row drop",
        _tbm("share distribution of known contaminated against clean rows"),
        "share",
        literal=0.5,
        location="operators/native/curation/contamination.py: param(params, 'threshold', 0.5)",
        finding_rows=(27,),
    ),
    Threshold(
        "N_MIN (J-Lens overlap)",
        "services.jlens.overlap",
        "N_MIN",
        "Shortest measured prompt",
        Source("paper", "arXiv 2005.14165 App. C p.44"),
        "words",
        finding_rows=(28,),
    ),
    Threshold(
        "JLENS_FIT_MIN_ROWS",
        "services.jlens.fit_corpus",
        "JLENS_FIT_MIN_ROWS",
        "Fit corpus size",
        _tbm("fit quality against corpus size (owned by miWorkbench)"),
        "rows",
        finding_rows=(29,),
    ),
    # --- wording and detector sets (rows 30-37) ---------------------------------------------------
    Threshold(
        "WORDING_SEPARATES_AUROC",
        "services.curation.text_baseline",
        "WORDING_SEPARATES_AUROC",
        "Shortcut audit 'separates' and D-9 without a reference (replaces WORDING_WARN_AUROC "
        "and WORDING_ABSOLUTE; D-9 with a reference uses the difference interval, replacing "
        "WORDING_MARGIN)",
        _tbm("dw-wording-bar", approved=True),
        "AUROC",
        finding_rows=(30, 31, 32),
    ),
    Threshold(
        "MIN_PER_CLASS (wording)",
        "services.curation.text_baseline",
        "MIN_PER_CLASS",
        "Wording baseline runs",
        _tbm("variance of cross-validated AUROC at 20 per class"),
        "rows",
        finding_rows=(33,),
    ),
    Threshold(
        "FOLDS (wording)",
        "services.curation.text_baseline",
        "FOLDS",
        "Wording baseline runs",
        _tbm("variance of cross-validated AUROC at 20 per class"),
        "folds",
        finding_rows=(33,),
    ),
    Threshold(
        "SMALL_CLASS",
        "services.detector_sets.checks",
        "SMALL_CLASS",
        "Small-class warning",
        _tbm("dw-auroc-coverage"),
        "rows",
        finding_rows=(34,),
    ),
    Threshold(
        "detector_text_separability_rows",
        CFG,
        "detector_text_separability_rows",
        "Sample for the wording check",
        _tbm("noise of the AUROC difference (F13)"),
        "rows",
        finding_rows=(35,),
    ),
    Threshold(
        "detector_length_overlap_min",
        CFG,
        "detector_length_overlap_min",
        "D-5 length warning",
        _tbm("the shift at which a length-only probe beats chance"),
        "overlap",
        finding_rows=(36,),
    ),
    Threshold(
        "DEFAULT_SHORTCUT_MARGIN_PP",
        "services.curation.shortcut_rules",
        "DEFAULT_SHORTCUT_MARGIN_PP",
        "Shortcut found",
        _tbm("metadata-only classifier gain with and without a known shortcut"),
        "percentage points",
        finding_rows=(37,),
    ),
    # --- curation controls, diversity (rows 38-41) ------------------------------------------------
    Threshold(
        "curation_control_runs",
        CFG,
        "curation_control_runs",
        "Shuffled control validity",
        _tbm("measured sd of the control"),
        "runs",
        finding_rows=(38,),
    ),
    Threshold(
        "curation_control_tolerance_pp",
        CFG,
        "curation_control_tolerance_pp",
        "Shuffled control validity",
        _tbm("measured sd of the control (2.12 pp at n=200)"),
        "percentage points",
        finding_rows=(38,),
    ),
    Threshold(
        "curation_audit_folds",
        CFG,
        "curation_audit_folds",
        "Cross-validation",
        Source("derived", "convention"),
        "folds",
        finding_rows=(39,),
    ),
    Threshold(
        "POSITIVE_CONTROL_SPLITS",
        "services.generation.diversity_metrics",
        "POSITIVE_CONTROL_SPLITS",
        "Diversity positive control",
        _tbm("power study at 8 splits (F08: conservative)"),
        "splits",
        finding_rows=(40,),
    ),
    Threshold(
        "POSITIVE_CONTROL_ALPHA",
        "services.generation.diversity_metrics",
        "POSITIVE_CONTROL_ALPHA",
        "Diversity positive control",
        _tbm("power study at 8 splits (F08: conservative)"),
        "alpha",
        finding_rows=(40,),
    ),
    Threshold(
        "diversity_sample_size",
        CFG,
        "diversity_sample_size",
        "Diversity figures",
        _tbm("stability against sample size"),
        "rows",
        finding_rows=(41,),
    ),
    Threshold(
        "diversity_bootstrap_resamples",
        CFG,
        "diversity_bootstrap_resamples",
        "Diversity figures",
        _tbm("stability against resamples"),
        "resamples",
        finding_rows=(41,),
    ),
    Threshold(
        "diversity_cluster_k",
        CFG,
        "diversity_cluster_k",
        "Diversity figures",
        _tbm("stability against k"),
        "clusters",
        finding_rows=(41,),
    ),
)

#: The findings' threshold table has 41 rows (its summary says 40; counted 2026-12-18)
FINDING_ROWS = 41
#: The nine provisional bars the operator approved by name (FPRD 027 section 10)
APPROVED_BARS = (
    "ECE_MAX",
    "KEPT_PRECISION_MIN",
    "RATER_MARGIN",
    "MIN_PER_CLASS_ROWS",
    "DS_MIN_ROWS",
    "KAPPA_CLOSE",
    "KAPPA_PARTIAL",
    "WORDING_SEPARATES_AUROC",
    "RELIABILITY_BINS",
)


def thresholds(module: str | None = None) -> list[dict[str, Any]]:
    """Every entry as the route answers it, values read now; ``module`` filters by prefix."""
    return [t.as_dict() for t in REGISTER if module is None or t.module.startswith(module)]
