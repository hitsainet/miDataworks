# Calibration and human review (feature 006)

Feature 006 checks a model labeler against human labels before its labels are trusted, and records
every human decision on a row without ever editing one. It is the **Calibration** screen, the
**Review** screen, and the gate target card on the **Approvals** screen (and in the approvals banner). It has twenty-three REST routes and
twenty-one MCP tools in two categories:
`calibration` (`dataworks_import_calibration_set`, `dataworks_build_calibration_set`,
`dataworks_list_calibration_sets`, `dataworks_get_calibration_set`,
`dataworks_get_calibration_label_agreement`, `dataworks_compute_calibration`,
`dataworks_list_calibration_records`, `dataworks_get_calibration`, `dataworks_get_gate_verdict`,
`dataworks_get_calibration_targets`, `dataworks_set_calibration_target`) and `review`
(`dataworks_preview_calibration_mapping`, `dataworks_list_review_queues`,
`dataworks_create_review_queue`, `dataworks_get_review_queue`, `dataworks_close_review_queue`,
`dataworks_get_review_rows`, `dataworks_review_decide`, `dataworks_get_review_decisions`,
`dataworks_draw_audit`, `dataworks_get_audit_status`). The two miForge routes (post candidates, read
back) are an application API with no MCP tool.

The captures are written in both colour modes by `frontend/e2e/calibration.spec.ts`
(`e2e/captures/{dark,light}-calibration-records.png` and `-calibration-add-set.png`) and by
`frontend/e2e/review.spec.ts` (`-review-item.png`, `-review-audit.png` and `-review-closed.png`).

## Calibration sets

A calibration set holds human labels for the rows of one version, for one question and its label
set (positive first). **Add a calibration set** offers two sources:

- **From an imported dataset.** Give a version, the question (the exact text the labeler is asked),
  the labels and a column mapping (`dw.calibration-mapping/v1`). The form maps a numeric
  human-label column with two cut points: *positive at or above* and *negative at or below*. Rows
  between the cut points are excluded. The API also accepts a value-to-label map. Optional
  extras are a per-rater column (a digit string such as `33110`, or a list of integers), a topic
  group column, stratum columns, and a reference-row selector (a column and a value).
- **From a review queue.** Pick a calibration-labeling queue. The latest **operator** decision on
  each item becomes its human label: an override's label, or the model's label for an accept. A
  flag is not a label. Agent decisions never become human labels.

The **mapping preview** runs about 400 ms after you stop typing and writes nothing. It shows rows,
positives, negatives, rows excluded by the cut points, reference rows and groups. If every row's
ratings are sorted, it warns that rating positions are ranks, not rater identities. The ceiling
then holds out a random rating per row and never a fixed position. Each set records its licence
class (taken from 008's licence table; a version with no recorded source is `private_only`), its
provenance, its deciders and how many decisions were made with model output visible.

## Human labels against a training label

A calibration record judges a **labeler**. When a set's training label comes from a plan and not a
labeler, no record measures that label against a person. `dataworks_get_calibration_label_agreement`
does: give the calibration set, a version, the `label_column`, the value in it that means yes
(`positive_value`, as text: `true`, `1`), and optionally a `split`, strata columns `by` (crossed) and
`exclude` (`{column: values}`, for what the two questions decide differently on purpose).

On the rows of that version the set labelled, it answers how often the human and the column agree,
overall and per stratum (lowest first), and separately on the column's yes rows and its no rows, because
a column can be right on one and wrong on the other. Each figure carries its counts and a 95% Wilson
interval (a confidence interval that stays sensible at small counts). `labelled_rows_not_found` says how
many labels are for rows the version does not hold, which is normal after a filter. A `positive_value`
no labelled row holds is refused (`positive_value_not_found`), since it would count every row as no. It
reads the files as built, before any review decision, and the set need not be on that version: answers
follow rows by row key.

A disagreement is where to read, not an error rate: the human answered the set's question and the column
answers its own.

## A test set from a calibration set

`calibration_labels@1.0.0` turns a calibration set's answers into a test set. Its parameters are
`calibration_set_id`, `output_column` and optionally `exclude_versions`. It keeps only the rows the set
labelled, writes each row's human label, and drops any row sharing a row key, `carrier_id` or `pair_id`
with a split named in `exclude_versions`. Name every training version a probe compared on this set was
fitted on: each rebuild moves rows between splits, so a row clear of one training set can sit in the next.

`exclude_versions` is JSON text, because an operator's parameters hold no list of objects:
`[{"version_id": "...", "split": "train"}]`. It reads the set by row key, so the recipe carries no carrier
ids, and a set is immutable, so a build reproduces. The step's report counts what it kept, by label, and
what it left out, by reason. A whole input holding none of the set's rows is refused
(`calibration_set_rows_absent`); a preview's sample may simply miss them, and answers. Later steps work as
usual: a `rule_label` keeps masked rows separable. Bind the result to a detector set as an `extra_eval`
role ([Detector sets](detector-sets.md)).

## Computing a record

Choose a set, enter a label run ID and press **Compute a record**. This starts a
`calibration_compute` job (`202`, with a room the screen follows). The job reads labels the run
already wrote and never calls a model. It writes the record, its checks and its verdict in one
transaction at the end, so a cancelled or failed job writes nothing. Every seed is recorded, so
recomputing the same inputs gives the same `metrics_sha256`.

Each record card shows four tiles, and each tile names its sample size:

| Tile | What it is | Shown "Not available" when |
|---|---|---|
| AUROC vs human labels | Area under the receiver operating characteristic curve (AUROC) with its 95% confidence interval (CI), from 2,000 bootstrap resamples | one human class is missing |
| Held-out human rater | The ceiling: across 20 draws, one held-out rating per row is scored against the consensus of the rest; rows need at least 3 ratings | there is no per-rater column, the label rule is not numeric, or no draw's consensus has both classes |
| Same-group pair accuracy | How often the labeler scores the positive row of a group above its negative row, with a cluster bootstrap by group | there is no group column, or no group holds both classes |
| Rows it is confident on | The share of rows at or above the run's positive threshold | the run has no thresholds, or the score is discrete |

The card also shows a reliability chart (10 equal-width bins, greyed under 30 rows, available as a
table; probabilities only; each bin gives its rows' mean score beside the share of them that is
positive) and, with reference rows and groups, a **beats its reference** line.

**Calibration figures.** For probability scores a record also stores `metrics.calibration`:

- **Expected calibration error (ECE)**: over the 10 equal-width bins, the sum of each bin's share of
  the rows times the gap between its mean score and its share of positive rows (Guo et al.,
  arXiv 1706.04599, Eq. 3). 0 means the scores can be read as probabilities.
- **Kept-positive precision**: of the rows the run's band keeps as positive, the share people
  labelled positive, with its Wilson 95% interval (Brown, Cai and DasGupta 2001, Eq. 4). When the
  band keeps no row as positive it is not computed, with that reason.

A discrete score (a judge's verdict) has no calibration figures: the record says `not_computed`
with the reason.
When the same labeler also labeled other versions, a domain warning compares the length profile of
the set's version with theirs. It never changes a verdict.

### Checks that guard the gate

Each figure on the card that claims quality names the check that would show it wrong. A failed
check strikes through its tile and is listed as "does not measure what it claims".

| Check | Guards | Fails when |
|---|---|---|
| `both_classes` | AUROC, ceiling | 0 positives or 0 negatives after mapping; no usable ceiling draw |
| `label_permutation_null` | AUROC | over 200 shuffles of the human labels, the 95% AUROC range excludes 0.5 |
| `row_alignment` | AUROC, comparison | the scores, read a second time by row key, do not reproduce the reported value |
| `ceiling_circularity` | ceiling | the held-out rater scores 0.99 or more, or a draw of 20 or more rows held out the same position every time |
| `shortcut_comparison` | AUROC | a metadata column alone predicts the label as well as the labeler. Each metadata column of the set's version is scored by 004's held-out audit (FR-004.29: balanced accuracy of its per-value prediction, which for a two-label set is the AUROC of that 0/1 prediction) on the same labeled rows; the columns the human label is computed from (the mapping's label and ratings columns) are excluded as label sources, and a column whose permuted-label control is invalid is left out with its reason. The record's `metrics.shortcut` holds the figures. When 004 refuses (fewer than 5 rows in a class, one class), the check reads `not_applicable` with 004's reason; it never passes |
| `negative_class_control` | pairs, reference | the same metric with negative rows in the positive slot has a 95% interval above 0.5: "negative rows also win…; the metric measures something other than the concept" |

## Verdicts and gate rules

A record has two gates. The **ranking gate** is the verdict below: it is decided on the AUROC, so it
says how well the labeler orders rows, not whether its scores are probabilities. AUROC does not
change when every score is pushed up or down by the same order-keeping transform, so a labeler can
pass it with badly calibrated scores. The **calibration gate** (next section) measures that. Nothing
on the screen, the dataset card or a manifest calls a ranking verdict "calibrated".

The ranking gate gives one verdict, decided in this order. Every comparison is `>=`, so a value
exactly on the bar passes.

1. **`invalid`**: a check on the AUROC failed. A failed check on the ceiling or its comparison does
   not invalidate the verdict. It marks the ceiling invalid and unused, and the other rules decide.
2. **`insufficient`**: there is no AUROC, because one human class is missing.
3. **`passes`**, by the first rule that holds:
   - `operator_target`: an operator target is set and the AUROC CI lower bound reaches it;
   - `paired_rater`: a valid ceiling exists and the lower bound of the paired 95% interval of
     (labeler AUROC minus held-out rater AUROC), from the bootstrap the ceiling already uses, reaches
     **−0.05** (`RATER_MARGIN`). A smaller audit gives a wider interval, so it is harder to pass,
     not easier. The rule decides only from **30 rows** (`PAIRED_MIN_ROWS`): with fewer, and no
     operator target, the verdict is `insufficient` with `numbers.too_few_rows`, neither a pass nor
     a fail;
   - `default_c3`: no target and no valid ceiling, and the AUROC CI lower bound reaches **0.70**.
4. **`fails`**, naming the rule it tried and both numbers.

Records computed before the paired rule may carry the rule `held_out_rater` (the labeler's point
AUROC against the lower bound of the rater's interval). They still read; no new record writes it.

The pill states this in words, for example *Passes · paired difference with the held-out rater,
lower bound -0.020 ≥ -0.050*, *Fails · CI lower bound 0.660 < 0.70 (default)* or *Insufficient · too
few rows for the paired rater rule (18 < 30)*; the status line reads "Ranking gate passed". `GET /api/v1/calibration-status` returns the latest
verdict for a labeler, or `none_recorded`, with its calibration gate and small-class flag. 005's
Label step callout reads it, as do 008's check C-6 and 009's check D-7. C-6 treats `invalid`,
`insufficient` and a missing record as amber, which refuses a public push. A `fails` verdict adds a
note.

### The calibration gate

`numbers.calibration_gate` holds the second gate. It **passes** when ECE is at most **0.05**
(`ECE_MAX`) and the lower bound of kept-positive precision's interval is at least **0.80**
(`KEPT_PRECISION_MIN`); otherwise it **fails**, naming the figure that missed; without figures it is
`not_computed`. Both bars are provisional values the operator approved; they are labelled
`to_be_measured` with the experiment that will set them (`dataworks_get_thresholds`). Because they
are not yet measured, the gate never blocks anything: a failing calibration gate adds the note
`N-failing_calibration` to C-6, and the push goes ahead. A published manifest carries it as
`calibration_gate` on the labeler's calibration entry, with `method_version`.

### A small class

When fewer than **10** rows (`MIN_PER_CLASS_ROWS`) of either class enter the AUROC, the record warns
`small_class`, the manifest entry carries `small_class: true`, and the interval is shown with "may be
too narrow (coverage measured 0.78–0.88 at 3–5 positives)". The verdict does not change. C-6 adds
the note `N-small_class`, never a block.

### Records computed before a fix

A record's `settings.code_version` names its method; the current one is `dw.calibration/v2`. A record
computed with an earlier method is never changed in place. It says "Computed before ENH-018 fix
DW-027-F01, DW-027-N01, DW-027-F09", what it lacks, and how to compute it again (Calibration →
record → Compute again, or `dataworks_compute_calibration`). A manifest entry without
`method_version` reads "computed before ENH-018" the same way; a new version publishes a fresh one.
Settings → Corrections (`dataworks_list_math_fix_reruns`) lists every such record.

Two things were checked and left as they were: the Wilson interval (a finding confirmed it matches
Brown, Cai and DasGupta's Eq. 4), and the diversity report's positive control on the Generation page
(a finding that it failed too often was refuted). Their pinning tests are unchanged.

### Gate targets

The editor above each question group shows the current target, or *default (C3)*. A target is an
AUROC CI lower bound above 0.5 and below 1. Targets are never edited: each change adds a row, the
latest one wins, and the history is kept. The operator sets a target directly. An agent's
`dataworks_set_calibration_target` waits for a **`gate_target_write`** approval (`202`). The
approval card shows the question, the old and new target, and each labeler whose latest verdict
would change (old → new, with its versions), or "No verdict would change". Stored verdicts are never
rewritten. The card shows the verdict each record would get when it is next decided.

## The Review screen

Queues are listed on the left with their kind, progress (*n of m decided*) and creator. The current
item is on the right. Keys: `a` accept, `o` override, `f` flag, `r` reject, `j` next row, `k`
previous row. Keys are ignored while you type in a field.

| Kind | Made by | What it holds |
|---|---|---|
| Label review | **Create a review queue** from a label run | a sample stratified by outcome (default 100, at most 5,000) or an explicit list of row keys; model output shown |
| Calibration labeling | **Create a review queue** from a version, question and labels | a sample (default 200), stratified by probability bin when a label run is given; **model output hidden** unless you tick "Show model output", and every decision records whether it was visible |
| Audit | **Draw an audit** | 50 to 100 rows of a version (default 100), stratified by effective label × probability band, or by up to eight version columns you name (`strata_columns`). A version with no label run needs the `question` the audit checks; a `seed` draws the same sample again. `dataworks_draw_audit` takes all five |
| External candidates | miForge, over the application API | prompt/completion candidates (at most 500 per batch), marked with an orange **miForge** chip; text shown as text, never HTML |

### Decisions

| Decision | Operator | Agent | Notes |
|---|---|---|---|
| Accept model label: *x* (the button names the label it stores) | yes | yes | refused (`NO_MODEL_LABEL`) on a row with no model label, and where model output is hidden: there is nothing to accept. Disabled while you have picked a different label |
| Override label to: *x* (in calibration labeling, and on any row with no model label, one button per label instead) | yes | no | carries a label from the label set |
| Flag row | yes | yes | |
| Reject candidate | external queues only | no | |

Override, flag and reject need a reason. Assigning a label in a calibration-labeling queue does not,
and neither does answering a row that has **no model label** (an audit drawn with a question on a
version no label run labels, or a row the model left excluded): there the label buttons are the
decision, there is no Accept button, and pressing a label records it at once. After saving, the row
shows what the server stored ("Recorded: negative", or "Accepted model label: humorous"), and the
queue view shows the count of rows per recorded answer. `dataworks_get_review_decisions` and
`dataworks_get_review_rows` return each decision's `recorded_label`, and `dataworks_get_review_queue`
returns `recorded_answers`, so an agent can verify the same.
Labels are side-by-side buttons in every queue, however many there are, and none is chosen in advance.
In a calibration-labeling queue a label's button or number key, `1` to `9` in the label set's order,
saves that answer and moves to the next row, across pages. The text comes right after the question, and
the buttons below it. Coming back to a row shows its answer as the one chosen: choosing another replaces
it, and choosing the same one moves on and records nothing. A refresh keeps the open queue and row, in this browser, until you close the queue's view. **Go to row** takes a row's number and goes straight to it, across pages, ready for its key; a number outside the queue is refused and the row stays. `f` flags the row, and a key pressed while
typing a reason stays in the reason.
Decisions are **append-only**: each is a new row with who decided, their origin and why, and the
history is listed oldest first. The **effective label** (`dw.effective-label/v1`, which every export
uses) folds that history. An operator override sets the label. An operator accept restores the
model's label. Any flag leaves the row *flagged, unresolved* until the operator decides again, and
the export leaves such rows out. An agent accept changes nothing. Decisions are keyed by row key and
question, so they survive a rebuild that leaves the row unchanged. Where a label run labels the rows, a
decision replaces only that run's own `label` column: a column holding another answer, such as one
derived from the plan, keeps its values, and no row leaves it on a flag.

### The audit before a public push

008's check C-5 needs a **completed** audit before a public push. A private push only gets a
caveat. An audit is complete when every sampled row has an operator decision for its question in
that version. Earlier operator decisions count at once, and agent decisions never count. On
completion the audit records accept, override and flag counts and the agreement share, then closes
its own queue. A new draw supersedes, and closes, an audit still in progress.

### Closing a queue

**Close this queue** (`POST /api/v1/review-queues/{id}/close`, optional reason) keeps every item
and decision. A closed queue takes no new decisions or candidates. It is hidden from the list unless
**Show closed queues** is ticked. Closing a closed queue is idempotent: the first close is kept. An
agent may close only queues it created. There is no reopen.

## What is refused, and why

| Code | When |
|---|---|
| `MAPPING_INVALID` (422) | a named column is missing; the human-label column is a content column (the labeler would see it); the label set repeats a label; a map value is not a label; ratings cannot be read; the mapping or the queue yields 0 positives or 0 negatives |
| `ROW_KEY_CONFLICT` (409) | two rows share a row key with different human labels |
| `PER_RATER_TOO_LARGE` (422) | more than 200,000 rows carry per-rater ratings (`CALIBRATION_MAX_PER_RATER_ROWS`) |
| `CALIBRATION_SET_EXISTS` (409) | a set already has this version, question and mapping |
| `QUEUE_KIND_INVALID` (422) | a set is built from a queue that is not calibration labeling, or candidates are posted to a non-external queue |
| `RUN_NOT_COMPLETED`, `RUN_VERSION_MISMATCH`, `QUESTION_MISMATCH`, `ROWS_NOT_SCORED` (409) | the run is not finished, labeled another version, asked a different question, or left set rows unscored (the count is given). All are refused before a job is queued |
| `APPROVAL_REQUIRED` (403), `APPROVAL_STALE` (409) | an agent writes a target without approval; the target changed after the agent asked |
| `AGENT_DECISION_NOT_ALLOWED` (403) | an agent overrides or rejects ("Flag it with a reason and the operator will decide") |
| `DECISION_INVALID` (422) | an unknown decision; reject outside an external queue; a missing reason; an override label outside the set; accept with model output hidden |
| `NO_MODEL_LABEL` (422) | accept on a row with no model label: record the answer as an override with `override_label` (in the app, press the label's button); an agent flags the row instead |
| `QUEUE_CLOSED` (409) | a decision or candidate for a closed queue |
| `QUEUE_NOT_YOURS` (403), `AUDIT_IN_PROGRESS` (409) | an agent closes a queue it did not create; an audit queue is closed while its audit runs |
| `AUDIT_SIZE_OUT_OF_RANGE`, `AUDIT_NEEDS_QUESTION` (422) | an audit outside 50–100 rows; no question and no label run to take one from |
| `ROW_KEY_UNKNOWN` (404) | a label-review queue lists a row key the version does not hold |
| `ORIGIN_APP_REQUIRED` (400), `ORIGIN_APP_MISMATCH` (403), `PAYLOAD_TOO_LARGE` (413) | miForge omits `X-Dataworks-Agent`, posts to another app's queue, or exceeds 500 candidates or 65,536 bytes per candidate (`REVIEW_CANDIDATE_MAX_BYTES`) |

The thresholds above (C3's 0.70, the audit bounds, the draw, permutation and bootstrap counts) are
operator decisions fixed in `backend/src/services/calibration/constants.py`. They are not settings,
and a test pins each one.
