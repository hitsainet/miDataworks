# Curation and the shortcut audit (feature 004)

Feature 004 makes curation an explained trail and makes it impossible for a labeled version to hide
a shortcut. Every capability is an operator on feature 003's interface, so each step previews on a
sample, records why every dropped row left, and is reproducible from its seed.

## The shortcut audit

On 2026-10-05 a format column (joke or headline) predicted the humor label 88.5% of the time and
nothing said so. The audit now runs by itself after any build whose version has a label column, and
on demand with a chosen categorical column.

**The measure.** For every audited column the audit reports the **held-out balanced accuracy** of a
predictor that sees only that column: each value predicts the majority label of that value in the
training folds (an unseen value predicts the training majority; ties go to the lowest label code).
Five seeded stratified folds; scores are pooled out of fold. Balanced accuracy equals accuracy on a
balanced set and reads chance on an imbalanced one. An id column (one value per row) reads chance,
because held out, every value is unseen.

**The control.** The same figure is computed with the label permuted, five seeded times, and
averaged. It must read chance within a tolerance — 2 points (`CURATION_CONTROL_TOLERANCE_PP`), or
three standard errors of the control itself on small versions, whichever is larger — or the column
is marked **control failed**, both figures are shown and no warning is raised from it.

**Audited columns.** Every column with the `metadata` role, plus a derived length band (deciles of
content characters), the source (`_dw_source_id`) and the origin (`_dw_origin`), and `role` in a
cross-role audit. **Never scored**, and listed with the reason: content columns, other system
columns, the label itself, and every column a labeler wrote for the label (for example
`label_probability`), read from the labeler's manifest, never guessed from a name.

**The warning rule (P-19, confirmed S3-06).** A column warns when its figure is valid and at least
the margin above **both** chance and the permuted-label control, whichever is higher. The default
margin is **10 points**: 88.5% warns, 50.0% does not.

### The text baseline

The audit scores metadata columns; the text is a content column and is never one of them. Ask for
`text_baseline: true` (`dataworks_run_shortcut_audit(text_baseline=true)`) and the stored audit also
carries `text_baseline`: TF-IDF (word 1-2 grams) with logistic regression, and length alone, each as
an out-of-fold AUROC on seeded stratified folds, with a permuted-label control that should read
about 0.5. At 0.95 or more, `wording_separates_labels` is true: a detector trained on these rows may
learn wording or length rather than the concept; compare with a reference set of the real concept
at equal size before publishing. Inputs over `CURATION_TEXT_BASELINE_MAX_ROWS` (50,000) are a seeded
stratified sample, said in the result.

The text baseline and detector-set check D-9 fit the **same** model (TF-IDF word 1-2 grams, at
least two documents per term, logistic regression with `liblinear`), so their figures cannot drift
apart. Two options measure more (feature 017), each needing `text_baseline: true`:

- `group_folds_by` (a column, for example `genre`): each value is held out once and the figure is
  reported as `text_baseline.grouped` beside the stratified one. When the stratified figure is high
  and the grouped one is not, the wording the model learns is specific to the values it has seen:
  a detector would not carry it to a genre it never saw. D-9 reports the same figure for a role
  whose rows carry `genre`, beside its own; its thresholds read its own figure, unchanged.
- `reference_version_id`: a version of the real concept is scored with this one at the same number
  of rows (the smaller side's), as `text_baseline.reference`.

A genre, generator or kind that holds one label only is a metadata shortcut the audit itself warns
on; `cell_balancer` over that column balances it.

**Summary answers.** An audit of many columns with a value per row is large (one ran to 688,609
characters). `detail=summary` on `POST` and `GET .../shortcut-audit` keeps every column's figure,
control, validity and value count, highest figure first, and leaves out the per-value tables and
bin edges; the MCP audit tools ask for the summary unless `detail` is `full`.

## Warning levels and who may change them

The margin is one global level with history, overridable per dataset with a reason (C4). The global
level is on the Settings screen; a dataset's override is on its Version detail audit card. Every
warning names the level in force and where it came from (the default, the global level, or the
dataset's override). Changing a level after an audit changes the warning, never the stored figures.

**Agents may read levels and ask to change them; the operator decides each change.** The three
level writes — `PUT` and `DELETE /api/v1/datasets/{id}/shortcut-level`, `PUT
/api/v1/settings/shortcut-level` — answer an agent with a pending approval (`warning_level_write`)
and write nothing until the operator approves it on the Approvals screen. An agent's request must
give a reason. Approved, the change is recorded as the operator's: the person who approved it, with
the agent and the approval named in the reason. The table itself still refuses any row whose origin
is not the operator.

**A warning refuses a public push and a detector-set send** (features 008 and 009) and allows a
private push, recorded as a caveat (P-01). An audit that could not be computed (too few rows per
class) is reported as such and is never a pass.

## The cell balancer

`cell_balancer` caps every (value × label) cell of one column at the **single smallest cell of the
whole table** (a global minimum, not one cap per value), so the column then predicts nothing. One
small cell therefore shrinks every other cell to its size, and an empty cell refuses the build: use
coarser values (fewer bins) or `exclude_values` for rare ones. `dataworks_plan_build` (or
`POST /api/v1/versions/plan`) shows the cells and the cap on the build's inputs before anything is
built. Its preview shows the cells before and after, the cap, the rows kept, values
that are almost all one label (at least 99% of at least 50 rows), and a fresh audit of every column,
so a new shortcut created by balancing is visible before anything is built. "Build
`<column>`-balanced version" creates a new version whose parent is the audited one; the original is
never edited. A value of the balanced column is excluded with `exclude_values`; a value of another
column (Reddit `news` is a value of `source_label`, not of `format`) with a `metadata_value_filter`
step before the balancer. The balancer refuses an empty cell (naming it and the value to exclude),
the label column, a content column, a label-derived column and a one-class label.

## The label balancer (and why it is not the cell balancer)

`label_balancer` samples every class of the label down to the smallest class (or to
`max_per_class`, when smaller), **within each split separately**: no row moves between splits and no
row is ever duplicated. Which rows it keeps depends only on the rows and the step seed. Dropped rows
carry `label_cap` with the class, its size and the cap; the report re-audits every column on the kept
rows. It refuses an input without the label column, a row without a label, a split with one class,
and a class you listed in `classes` that has no rows in a split.

It is a separate operator on purpose. The cell balancer's promise is narrow and checkable: after it
runs, the named metadata column predicts nothing, and the label's relation to everything else is
otherwise untouched. It refuses the label column because balancing the label against itself is not a
shortcut fix — it is a different act: **selecting rows by their label.** That act has costs the cell
balancer never has, so it gets its own step that a reader of the recipe cannot miss:

- the class prior becomes artificial, so a model or probe trained or evaluated on the result is
  calibrated to the balanced prior, not the real one;
- after a split, the evaluation splits are resampled by the label, so their figures stop being
  figures of the real distribution;
- dropping rows by label can create a new shortcut (whatever correlates with the dropped rows),
  which is why the report re-audits.

So the warning is **mandatory**: there is no parameter that turns it off. Every run's report carries
it (`leakage_warning`, code `label_balanced`); the version's lineage lists the step, and so does the
lineage of every version built from it (marked inherited); Version detail shows it in the Lineage
panel; a publish shows the note `N-label_balanced` (it refuses nothing) and writes the step into the
manifest's `extensions.lineage.label_balancing` and the card's "Label balancing" section. The v1
contract's caveat codes are unchanged (a new code would be a contract revision across miWorkbench and
miForge).

Oversampling is not offered: copies of one row end up on both sides of a split, the leakage the
leakage check exists to find.

## The split operator

`split` assigns every row to a named split. Parameters are parallel lists (`split_names`,
`split_fractions`, `held_out`), plus `stratify_by`, an optional `group_column` and the mode
(`reassign` or `keep_source`; in a minimal-pairs recipe, a split step naming neither `mode` nor
`group_column` runs in `keep_source`, so a pair's two rows are never split apart). Within each stratum every non-first split takes `round(fraction × n)`
rows drawn with the step seed and the first split takes the rest — the prototype's numbers exactly
(10,914 rows → test 1,090, train 9,824). A group stays in one split (a whole group that would
overshoot a target stays for a later split, and the shortfall is reported); a generated row never
goes to a held-out split; a stratum smaller than the number of splits goes to the first split. The
split's roles reach the version, and the leakage check runs after the build.

**`split@1.1.0`** (feature 017) is the current version; `split@1.0.0` stays installed, and 1.1.0
with none of its new parameters assigns exactly as 1.0.0 does. It adds:

- `group_columns`: several group columns at once (`carrier_id`, `pair_id`). Rows sharing a value in
  any of them stay in one split, transitively (`group_column` is still accepted and joins the list).
  A `carrier_id` that unrelated rows of two generation runs hold is refused (`carrier_id_collision`).
- **Value-directed held-out splits**: `directing_columns` (any column, for example `genre` and
  `generator`), `held_out_values` with `held_out_value_columns` (parallel lists: one column per
  value), `identity_columns` (directing columns compared without a revision suffix, such as a model
  id: `model@rev` and `model:rev` read `model`) and `held_out_split_names` (one split per directing
  column, then one for rows held out on more than one). Each named split must be held out with
  fraction 0. A row whose value is held out goes to its split first, with its whole group; the
  rest is split by fraction. Before writing, the step proves each directed split disjoint from
  training and refuses `held_out_not_disjoint` or `held_out_value_null` otherwise; at most
  `BEHAVIOUR_MAX_HELD_OUT_VALUES` (16) values per column (`cap_exceeded`). Generated rows may sit in
  a directed split; every other held-out split still refuses them. See
  [Versions](versions.md#value-directed-held-out-splits) for the proof.

## The sample operator

`sample` (selector, added 2026-10-19 after the novice walk could not label "25,000 rows of a
200,000-row source") keeps a seeded random sample of the rows of the whole input:

- **By count** (`mode: count`, the default; `count` rows) or **by share** (`mode: fraction`;
  `round(fraction × n)` rows, half up, at least one of a non-empty input). Exactly one size is given:
  the other one, or neither, is refused when the recipe is saved (the operator's `check_params`,
  run by the registry beside the schema check), not when the build reaches the step. A count above
  the input keeps it whole and the report says `kept_whole`.
- **Deterministic.** Rows are put in (row key, occurrence) order first, so file order never matters;
  the draw is `permutation(n)` from the `seed` parameter when given, else from the build's step seed,
  which the version records. The same input, parameters and seed keep the same rows.
- **Provenance.** Every row left out has a `dropped` event, reason `not_sampled`, with its rank in the
  draw (`sample_rank`) and the number kept (`{"value": k, "comparator": "kept_below"}`): a row is kept
  when its rank is below k. "Why did this row leave?" therefore names the draw for every missing
  row. The report lists rows in, kept and dropped, the seed and where it came from, and rows per
  split before and after. No row moves between splits.

In the guided flow it is the **Sample rows** suggestion on the Curate step.

## Leakage, contamination, profile and clusters

- **Leakage** finds exact duplicates (the same row key, or the same text), near duplicates (MinHash,
  recorded as `basis: lexical`) and rows sharing a group value across splits or roles. It compares
  the content columns that hold text: a number such as an index source's `idx` is identity, not
  text, so identical text under another `idx` is an exact duplicate. Blank text pairs with nothing.
  Every near pair at or above the threshold is listed (each member of a near-duplicate cluster with
  each row it crosses), so dropping the listed rows leaves nothing for a re-check to find.
  `against_version_ids` checks a version's splits against other versions' splits (sides
  `<split>@<version id>`) without building a concatenation; pairs inside those versions are not
  listed. At most 15 versions (raised from 8 for the J-Lens overlap check, 026). Feature 008's
  check C-3 and feature 009's D-4 read the same result.

  **Exact confirmation.** MinHash bands only *propose* a near pair. Each candidate is then confirmed
  by the exact Jaccard similarity of the two rows' word 5-gram sets (as Lee et al., arXiv
  2107.06499, do at 0.8), and only a pair at or above the threshold is reported. The pair's
  `statistic` is that exact value; the MinHash estimate is kept beside it as `estimate`. A report
  says so with `near_pairs: every_crossing_pair_exact/v2`. Before, the estimate decided: a pair at
  true similarity 0.786 was reported a third of the time, and one at 0.802 only half.

  **Recall is stated.** Banding can miss a pair, so every result carries `recall_at_threshold`, the
  chance that a pair exactly at the threshold becomes a candidate under the layout used (0.947 at 0.8
  with 128 permutations), and the sentence "Pairs at exactly 0.80 are found with chance 0.95; no
  pair below 0.80 is counted (each candidate is confirmed by its exact Jaccard)."

  The recipe step `leakage_check@1.1.0` reads the same way as the API. `@1.0.0` keeps its first
  reading, so a recipe pinned to it rebuilds to the same hash; a stored report read the old way
  says "Computed before ENH-018 fix DW-027-F05, DW-027-N06": run the check again (Curation →
  Leakage → Run, or `dataworks_run_leakage_check`).
- **Contamination** measures word 13-gram overlap with a benchmark imported by feature 001 at a
  pinned revision (the catalogue is the benchmarks detector sets name, see
  [Detector sets](detector-sets.md#benchmarks-a-set-names)); `decontaminate` drops rows over a threshold naming benchmark, revision and item,
  and refuses any other revision. A row shorter than 13 words (the sequence length, `n`) has no
  13-word sequence, so it **cannot be measured**: the report counts it as `rows_unmeasured` and the
  version page says "N rows not measured (shorter than 13 words)". It is never counted as a row that
  does not overlap, and the largest overlap is taken over measured rows only. A benchmark item
  shorter than `n` can never be matched; it is counted as `items_unmeasured`. `decontaminate` keeps
  an unmeasured row (it drops only on evidence) and counts it in its step report. A contamination
  report computed before unmeasured rows were counted (before 2026-12) is not shown as the version's
  result: run the check again.

  **Boilerplate is ignored.** An n-gram found in more than **10** rows of the checked version
  (`BOILERPLATE_MIN_ROWS`; Brown et al., arXiv 2005.14165, Appendix C) is shared text such as a
  footer or a licence line, not contamination, and is never a match. Reports say so with
  `boilerplate: doc_freq_gt10/v1` and count the n-grams they ignored (`ignored_ngrams`);
  `decontaminate@1.2.0` applies the rule (`@1.0.0` and `@1.1.0` keep their reading). A report
  without the mark was computed before ENH-018 fix DW-027-F10 and is listed for a re-run (Curation →
  Contamination → Run, or `dataworks_run_contamination_check`).
- **Profile** reports counts, nulls, length and turn histograms, duplicates and clusters, each with
  its scale and sample. A figure that cannot be computed says why and what would enable it; it is
  never zero.
- **Clusters** use a lexical basis in M1 (hashed TF-IDF, mini-batch k-means); the stored model lets
  feature 007 place another version's rows into the same clusters without refitting.

## The operator catalogue

| Operator | Kind | What it does |
|---|---|---|
| `profile` | report | The profile above |
| `shortcut_audit` | report | The audit above |
| `leakage_check` | report | Leakage across a step's splits |
| `contamination_check` | report | Overlap with a pinned benchmark |
| `cluster` | report | Lexical clusters |
| `normaliser` | mapper | One chat format; never strips newlines, role markers or code |
| `chat_json_parser` | mapper | A chat stored as JSON text parsed into messages in place; a value that is not a chat is dropped with the reason (`chat_json_unparseable`, `chat_json_not_a_chat`), never guessed |
| `dedup_exact` | deduplicator | Feature 002's row key; optional whitespace collapse (off) |
| `dedup_minhash` | deduplicator | Near duplicates; groups across splits kept and reported. See [Near-duplicate dedup 1.1.0](#near-duplicate-dedup-110) |
| `dedup_embedding` | deduplicator | Near duplicates by embedding cosine (default 0.95) from the `embeddings` endpoint role, on the `labeling` queue with the shared miServer lease and `X-miLLM-Load-Policy: refuse`; blocked exact cosine up to `CURATION_EMBED_EXACT_MAX_ROWS` (refused above); rows longer than `CURATION_EMBED_MAX_INPUT_CHARS` are kept, not sent and not compared (never truncated); vectors cached by row key under `cache/embeddings/<spec_hash>/`; report `basis: embedding` with the specification (no key) |
| `length_band`, `turn_count_band`, `empty_content`, `ngram_repetition` | filter | Heuristic filters with threshold controls |
| `metadata_value_filter` | filter | Drops listed values of a column |
| `decontaminate` | filter | Drops benchmark overlap |
| `trl_validate` | filter | TRL column contract (filter mode); check mode serves feature 008's export |
| `cluster_embedding` | report | Clusters on the embedding basis (the `embeddings` role, `labeling` queue, shared lease, refuse-load); rows that cannot be embedded are counted as unclustered; `basis: embedding` with the specification (no key) |
| `cell_balancer`, `cluster_balancer` | selector | Caps cells or clusters |
| `label_balancer` | selector | Equal classes per split by seeded undersampling; always carries the leakage warning |
| `split` | selector | Split assignment |
| `sample` | selector | A seeded random sample by count or share; every row left out logged with its rank in the draw |

### Near-duplicate dedup 1.1.0

`dedup_minhash@1.1.0` is the version new recipes take. It picks its band layout for a 0.9 chance
(`DEDUP_RECALL`) that a pair exactly at the threshold becomes a candidate, confirms every candidate by
its exact Jaccard, and groups rows around a kept **representative**: a row is dropped only when its
exact similarity with the kept row is at or above the threshold. Version 1.0.0 joined rows into
chains, so A–B and B–C above the threshold could drop C at well below it (82 of 300 drops in one
fixture were below 0.8). Every drop event records its exact value, and the step's result carries
`recall_at_threshold` with its sentence. The preview uses the same layout and exact values as the
run, so they agree pair for pair.

On dense templated data (many rows sharing most of their text) each row is compared with at most 32
earlier kept rows per band bucket, which keeps the step fast; the result's note says that fewer near
duplicates may then be found than the recall figure says.

`dedup_minhash@1.0.0` is unchanged, so an old recipe rebuilds to the same hash. A recipe still
running 1.0.0 (or `leakage_check@1.0.0`, `decontaminate` before 1.2.0) is listed as "Computed
before ENH-018 fix DW-027-F06, DW-027-N03, DW-027-N04, DW-027-F05, DW-027-F10" (chained drops, a
preview that disagreed with the run, unconfirmed estimates, boilerplate): Recipes → Upgrade, then
build (`dataworks_plan_recipe_upgrade`).

**From Data-Juicer** (feature 003's allowlisted catalogue): `dj_alphanumeric_filter`
(non-alphanumeric ratio), `dj_special_characters_filter` (special-character ratio) and
`dj_character_repetition_filter` (character repetition). Word n-gram repetition is native
(`ngram_repetition`). **Language identification is not offered**: no allowlisted operator provides
it and no approved library does, so the profile reports it as not computed.

**Embedding basis (2026-10-17).** With the `embeddings` endpoint role configured, `dedup_embedding`
and `cluster_embedding` work on embedding vectors, and the profile run from a version adds
"near duplicates (embedding)": groups of rows at cosine 0.95 or more, with the endpoint's model and
origin recorded (never its key). The figure is "not computed", with the reason, when the role is
not configured, when the profile has more than `CURATION_EMBED_EXACT_MAX_ROWS` rows (sample it),
or when the endpoint fails; it is never a zero. The endpoint is part of the profile's identity, so
configuring or changing it computes a new profile. A `profile` recipe step has no endpoint and
reports the figure as not computed. Empty texts are never sent to the endpoint (it refuses them);
they are skipped and counted.
