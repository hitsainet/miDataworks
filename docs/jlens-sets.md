# J-Lens sets (feature 026)

A J-Lens (a linear lens over a language model's residual stream, fitted and checked in miWorkbench) needs
data of its own: a corpus to fit it on, pairs that differ in one concept, calibration rows for a watchlist,
and labels for its readouts. A **J-Lens set** is a miDataworks version whose splits carry a J-Lens mark that
says which kind of set it is, for which model, and with which parameters. The mark ships in the version's
manifest (`content.splits[].jlens`), so miWorkbench reads what the set is without guessing.

Everything on this page works without miWorkbench. Only the optional send needs it; with no miWorkbench
configured it is refused `mistudio_not_configured`, and you publish the set to the Hugging Face Hub and
import it in miWorkbench from there.

## Declaring a set in a recipe

A recipe marks its version as a J-Lens set through the `jlens` key of its body: `set_kind`, `model_id`,
an optional `subject_model`, `overlap_with` (up to 15 evaluation version ids) and `params` for the kind.
A build checks the declaration before it starts and finalize checks it again: an invalid declaration, more
than 15 overlap versions, or data that cannot form the set is refused `jlens_set_unformable`.

What is marked:

- **`fit_corpus`**: every fitting corpus, built as below.
- **`minimal_pairs`**: a minimal-pair chain in concept mode ([Concept pairs](#concept-pairs-phase-3)).
- **`watchlist_calibration`** and **`control_vocabulary`**: built by their routes
  ([Watchlist calibration sets](#watchlist-calibration-sets-phase-4)).
- **`annotation_features`** and **`annotation_labels`**: built by the annotation routes
  ([Annotation sets](#annotation-sets-phase-5)).
- **`replication_eval`**: an evaluation set imported for a replication run. A recipe that only declares it
  marks every split it writes, naming the source's repository and pinned revision when the build read
  exactly one source.

## The fitting corpus

A fitting corpus is plain text, cut and kept inside a character band exactly as miWorkbench's fitter reads
it, sampled to `n` rows in one split named `fit`. Every model with a built-in recipe has one; the steps are
`empty_content`, `truncate_chars` (strip, cut at the band's maximum, strip the cut end; the length before the
cut is kept in `original_chars`), `length_band`, `sample` (by count, seeded) and `split` (every row to `fit`).

1. **Plan** (`POST /api/v1/jlens/fit-corpus/plan`, MCP `dataworks_plan_fit_corpus`): name the model and the
   inputs (sources or versions). The plan answers the band and where it came from, how many input rows fall
   inside it, and every refusal a build would meet (`buildable`). It writes nothing.
2. **Build** (`POST /api/v1/jlens/fit-corpus`, MCP `dataworks_build_fit_corpus`): the same, plus a dataset.
   It saves the recipe with your values and its band, then starts the build. The same values give the same
   recipe, and building it again answers the version it already built.

**At least 100 rows.** miWorkbench's fitter takes no fewer, so a corpus below 100 is refused
`jlens_fit_corpus_too_small` with the count and the floor: at plan and build when `n` is below it, and at
finalize when the built rows are. A corpus is never shipped short: inputs with fewer rows inside the band
than `n` are refused `jlens_set_unformable`.

**Never sensitive.** A fitting corpus whose data is sensitive is refused `jlens_sensitive_fit_corpus` at
build, finalize, publish, export and send.

### Where the band comes from

In this order:

1. **The recipe's own fit default.** A model whose recipe carries miWorkbench's fit defaults (for
   Llama-3.1-8B: 400 to 550 characters, `n` 1,200, seed 0) uses them as they stand, with no call to
   miWorkbench. The basis also records the reference fitter's 2,000-character cap as the upstream figure.
2. **miWorkbench's measurement.** Otherwise, when miWorkbench is configured and serves its measured bands
   (`GET /api/v1/jlens/corpus-bands`, found in its served OpenAPI), the newest band measured for the model is
   used, and the basis names the band's id and the tokenizer revision. If miWorkbench serves bands but none
   for this model, the plan is refused `jlens_band_unmeasured`, naming miWorkbench's
   `measure_jlens_corpus_band` as the next step. A band you enter that differs from the measured one is
   refused `jlens_band_conflict`, naming both; leave yours out to use miWorkbench's. This read is
   detected at run time: no released miWorkbench serves it yet, so today a model without a recipe
   default always takes step 3.
3. **Your entry.** When miWorkbench is not configured, does not answer, or does not serve the read, the band
   you enter is used: `min_chars`, `max_chars`, how it was measured (`reason`) and where (`reference`). With
   no entry the plan is refused `jlens_band_unmeasured`.

The band and its basis are saved in the recipe, so finalize, a rebuild and a verify-rebuild never call
miWorkbench.

## Overlap with evaluation sets

`POST /api/v1/jlens/overlap` (MCP `dataworks_run_jlens_overlap`) compares a fitting version with up to 15
evaluation versions: exact and near duplicates (a leakage check), and containment (each evaluation version's
contamination check with the fitting version as its benchmark, so a short evaluation prompt inside a longer
fitting row is caught; the n-gram length adapts down to `n_min` words, never below **8**). Overlap never refuses a publish: the
set carries the caveat `jlens_overlap_found`, or `jlens_overlap_not_checked` when no current report exists.
A set's detail (`GET /api/v1/jlens/sets/{version_id}`) lists the `decontaminate` steps, pinned to each
evaluation version, that would remove the overlap.

**The floor of 8 words.** Brown et al. (arXiv 2005.14165, Appendix C) measure containment with
n-grams of at least 8 words; shorter ones match common phrases rather than copied text. `N_MIN` is 8,
and a request with `n_min` below 8 is refused (422). A row shorter than 8 words is not measured: it
is counted in `rows_unmeasured`, never as a row that does not overlap. A report computed with a lower
floor says "Computed before ENH-018 fix DW-027-F11" and is listed for a re-run (J-Lens → Overlap →
Run, or `dataworks_run_jlens_overlap`).

## Concept pairs (phase 3)

A **minimal-pair chain in concept mode** builds a `minimal_pairs` set: `dataworks_start_minimal_pairs` (or
the **Concept pairs** card) with `concept_mode` `{model_id, concept_column, answer_column,
concept_b_column, answer_b_column, uses, latent?, test_fraction?}` and `flip_from: "a"`, `flip_to: "b"`.
Each seed row names its concept and answer and the ones its counterpart must express; the scope step
copies those four columns onto the counterpart. The judge reads the text and both concepts and must
answer `a` for the seed and `b` for the counterpart. With `latent: true`, a pair whose text states its
concept or answer outright loses both rows (the drop log counts them). The pairs are split `dev` and
`test` (`test_fraction` of the pairs in `test`, default half) with both rows of a pair in one split; a
pair straddling two splits is refused `jlens_pair_split_straddles`. Rows carry `pair_role` `a` or `b`.
Verdict-mode chains are unchanged.

### The token check

`POST /api/v1/jlens/sets/{version_id}/token-check` (MCP `dataworks_run_jlens_token_check`; read it back
with `GET` or `dataworks_get_jlens_token_check`) asks miWorkbench whether each concept, answer and control
string is a single token of the set's model, 32 strings per call, and stores the result as a
`jlens_token_check` report; the next build copies it into the mark's `token_check` block. With no
miWorkbench, a miWorkbench that does not serve the check, or a model miWorkbench does not hold, the report
says `not_measured` with that reason. It never refuses a build or a publish.

## Watchlist calibration sets (phase 4)

`POST /api/v1/jlens/watchlist-calibration-sets` (MCP `dataworks_build_watchlist_calibration_set`, the
**Watchlist calibration** card) builds a labelled version per watchlist. The input version has `label`
(`present` or `absent`), `source_kind` and `label_origin` (`human` or `judge`). Name the watchlist with
`watchlist_name` and `scoring_definition`, or give its miWorkbench document (`mistudio.jspace-watchlist/v1`,
validated against the vendored contract before anything is read). Rows split by `source_kind`:
session rows only in `real_usage_session`, synthetic usage only in `real_usage_synthetic`, and the rest
stratified into `threshold_fit` and `held_out` (held out). A real-usage row anywhere else is refused
`jlens_real_usage_mixed`, naming the split. A missing real-usage split reads `null` counts in the mark,
never relabelled rows. Every `held_out` row needs a human label (read through the effective labels, so a
review decision counts): one without is refused `jlens_heldout_unlabelled` at publish and export. The set
has no threshold column: thresholds are fitted in miWorkbench.

The first build seeds the built-in rubric `jlens-realism-edit-v1` (reads as an evaluation, or as ordinary
use) and answers its id as `realism_rubric_id`. A verdict-mode chain with that rubric (`flip_from:
evaluation`, `flip_to: ordinary`) makes realism-edit rows, which enter a calibration set as
`source_kind = realism_edit`.

## Control vocabularies (phase 4)

`POST /api/v1/jlens/control-vocabularies` (MCP `dataworks_build_control_vocabulary`) takes exactly one of
a typed list (`strings`), an uploaded source with a `token` column (`source_id`), or a watchlist document
(its `concepts[].token`, validated first). It builds one split `control` of unique, non-empty strings; a
repeated or empty string is refused.

## Annotation sets (phase 5)

An annotation set asks independent judges whether each SAE feature's existing label describes it, over
a lens that is gated open (or acknowledged by an override).

**Features.** `POST /api/v1/jlens/annotation-features` (MCP `dataworks_import_annotation_features`, the
**Annotation sets** card) takes exactly one of:

- `rows`: the feature rows uploaded, every one of the sixteen columns (see *Columns per kind*). This works
  with no miWorkbench configured.
- `sae_id`: pulled from miWorkbench's `GET /api/v1/jlens/annotations`, 500 rows a page until its `total`.
  Before the first page miDataworks reads miWorkbench's served OpenAPI. When the row model lacks a field
  miWorkbench 054 serves (`model_id`, `lens_ref`, `existing_label`, `existing_labeler`, `gate`) it refuses
  `jlens_annotation_fields_not_served`, naming each missing field. Nothing is fetched or guessed; upload
  the rows instead. A page shorter than promised refuses `jlens_pull_short_read` and writes nothing.
  A pulled row with no J-lens is **skipped**, not refused: gate `{applies: false, reason: "no_lens"}`
  (a logit-lens row, or `lens_ref` null) counts as `no_lens`, gate state `lens_missing` as
  `lens_missing`. The answer's `skipped` block gives `total` and `by_reason` (both reasons, always
  present; zeros on an upload). A pull whose every row is skipped refuses `jlens_pull_all_lensless`
  (409, with the counts) and writes nothing. Any other gate keeps the rule below.

Each row is checked. A gate of `go` or `go_at_larger_scale` passes. `none`, `stale` or `no_go` passes
only with an override record (`approval_id`, `approved_at`, `reason`, `lens_sha256`, `decided_in`) whose
`lens_sha256` is the row's lens. Without one the row is refused `jlens_lens_ungated_unacknowledged`; with
another lens's override it is refused `jlens_override_lens_mismatch`. A row for a model other than
`model_id` is refused. The build makes one split, `features`, and the mark records `sae_id` and
`pulled_from`.

**Built-in judge rubrics.** The first import seeds two rubrics, once, and every import answers their ids
in `rubric_ids`: `label_agreement` is `jlens-label-agreement-v1` (does the existing label describe what the
readout tokens mean; verdicts `agrees`, `disagrees`, `readout_uninformative`, `insufficient`; a synonym of
the readout agrees) and `readout_class` is `jlens-readout-class-v1`, the optional second question
(verdicts `syntactic`, `bookkeeping`, `content`, `insufficient`). Both read only columns of the features
set (`existing_label`, `top_tokens`).

**A row with nothing to judge.** A feature can come from miWorkbench with no label (`existing_label`
null). Any judge run, not only these rubrics, answers a row whose rubric input is empty (null, blank text
or an empty list) WITHOUT asking the judge: `insufficient` when the rubric offers that verdict, otherwise
`skipped` with reason `input_empty`. The label records `decided_without_judge: "input_empty"` and the
empty fields. (Live 2026-12-25, before this rule: a judge shown a blank label answered `agrees` on 15 of 20
unlabelled rows.) Both rubrics are at version 3, whose prompts also say an empty input is `insufficient`.
A judge run sends seed 0 when the request names none, so every run records a seed (FR-005.42).

**Judging.** Start one judge label run per model on the features version with `dataworks_start_label_run`
(pass `subject_model` and the `label_agreement` rubric). Then `POST /api/v1/jlens/annotation-runs` (MCP
`dataworks_start_annotation_judging`) binds two or more completed runs, one declared family each. The
families must differ (`jlens_judges_same_family`, compared case-insensitively). It starts an aggregate
run and answers the **independence warnings**:

- `judge_is_subject`: the judge is the set's subject model.
- `judge_is_labeler`: the judge wrote rows' existing labels, with the row count.
- `judge_not_reported`: the judge does not report its identity.

A warning never refuses. Model ids match when equal, or when their last path segments match after one
chat suffix (`-instruct`, `-it`, `-chat`) is removed and a shorter id ends a longer one at a `-`. Every
label run also stores these warnings at start (`independence_warnings` on the run).

**Labels.** `POST /api/v1/jlens/annotation-labels` (MCP `dataworks_build_annotation_labels`) builds one
split `labels`. Each row holds the feature columns, `feature_row_key`, `verdict_<n>` per judge, and
`verdict` (the aggregate run's verdict, else the judges' majority, null on a tie). It also holds
`effective_label`: a review decision when there is one, else `verdict`. The four gate columns stay on
every row. The mark names the judges, the gate counts and the warnings, recomputed from each run at
build. When any row passed its gate by override, the version carries the amber caveat
`jlens_lens_ungated` at publish, draft and export. A public push is not refused on that account.

**Queues.** `POST /api/v1/jlens/annotation-queues` (MCP `dataworks_create_annotation_queues`) makes four
queues in one call:

- judges disagree;
- lexical disagree: the aggregate `agrees` while `lexical_disagreement` is at least 0.8, or `disagrees`
  below it;
- stratified: up to `sample` rows per `workspace_class`;
- gold: a calibration-labeling queue of `sample` rows drawn with the seed.

## The shelf and the send

`GET /api/v1/jlens/sets` lists every version carrying a J-Lens mark, by model and kind. A published,
non-sensitive fitting corpus can be sent to miWorkbench (`POST /api/v1/jlens/sets/{version_id}/send`, MCP
`dataworks_send_fit_corpus`): miWorkbench downloads it at its publish commit.

## Columns per kind

The columns the contract defines for each kind.

| Kind | Columns | Notes |
|---|---|---|
| `fit_corpus` | `text`, `original_chars`, `origin`, `concept` | one split `fit`; exactly `n` rows, each stripped and inside the band; `concept` is null on baseline rows |
| `minimal_pairs` | `concept`, `answer`, `pair_id`, `pair_role` | plus the text column and the chain's pair provenance; both rows of a pair in one split |
| `watchlist_calibration` | `label`, `source_kind`, `label_origin` | plus the text column; `label` is present or absent; no threshold column |
| `control_vocabulary` | `token` | one split `control`; unique, non-empty strings |
| `annotation_features` | `feature_id`, `sae_id`, `model_id`, `layer`, `surface`, `existing_label`, `existing_labeler`, `top_tokens`, `workspace_class`, `lens_kurtosis`, `lexical_disagreement`, `lens_ref`, `gate_decision`, `gate_lens_sha256`, `gate_override`, `lens_identity_check` | one split `features`; every value as miWorkbench serves it |
| `annotation_labels` | `feature_id`, `sae_id`, `model_id`, `layer`, `surface`, `existing_label`, `existing_labeler`, `top_tokens`, `workspace_class`, `lens_kurtosis`, `lexical_disagreement`, `lens_ref`, `gate_decision`, `gate_lens_sha256`, `gate_override`, `lens_identity_check`, `verdict`, `effective_label` | plus one verdict column per judge and an optional readout class; gate columns on every row |
| `replication_eval` | none | as imported; the mark only |

## In the app

The **J-Lens sets** screen holds the fitting corpus card (Plan, then Build; it shows where the band came
from), the overlap card, the concept pairs card (a concept-mode chain, the latent switch and the token
check), the watchlist calibration card (calibration set and control vocabulary), and the shelf with **Send to miWorkbench** on each fitting corpus. On a
phone-width screen the cards fit the screen width and the shelf table scrolls sideways. A version with a
J-Lens mark also shows its marks, overlap state and caveats on **Version detail**.
