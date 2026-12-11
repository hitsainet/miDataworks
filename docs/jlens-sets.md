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

What is marked today:

- **`fit_corpus`**: every fitting corpus, built as below.
- **`replication_eval`**: an evaluation set imported for a replication run. A recipe that only declares it
  marks every split it writes, naming the source's repository and pinned revision when the build read
  exactly one source.

The other kinds (`minimal_pairs`, `watchlist_calibration`, `control_vocabulary`, `annotation_features`,
`annotation_labels`) are defined in the contract and a declaration of them is accepted, but a build does
not mark its splits yet; their builders come in later phases of feature 026. Minimal-pair chains and
calibration sets themselves work as before ([Detector sets](detector-sets.md),
[Calibration and review](calibration.md)); they are not yet J-Lens sets.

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
fitting row is caught; the n-gram length adapts down to `n_min` words). Overlap never refuses a publish: the
set carries the caveat `jlens_overlap_found`, or `jlens_overlap_not_checked` when no current report exists.
A set's detail (`GET /api/v1/jlens/sets/{version_id}`) lists the `decontaminate` steps, pinned to each
evaluation version, that would remove the overlap.

## The shelf and the send

`GET /api/v1/jlens/sets` lists every version carrying a J-Lens mark, by model and kind. A published,
non-sensitive fitting corpus can be sent to miWorkbench (`POST /api/v1/jlens/sets/{version_id}/send`, MCP
`dataworks_send_fit_corpus`): miWorkbench downloads it at its publish commit.

## Columns per kind

The columns the contract defines for each kind. Only `fit_corpus` and `replication_eval` are marked today
(see [Declaring a set in a recipe](#declaring-a-set-in-a-recipe)).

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
from), the overlap card, and the shelf with **Send to miWorkbench** on each fitting corpus. On a
phone-width screen the cards fit the screen width and the shelf table scrolls sideways. A version with a
J-Lens mark also shows its marks, overlap state and caveats on **Version detail**.
