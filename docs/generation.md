# Synthetic generation and steered pairs (feature 007)

Feature 007 adds generated rows where real data is thin, without letting a model grade itself,
narrow the data, leak test rows, or claim a steering it did not apply. It is the **Generation**
screen, a slot on **Version detail**, a link in the guided flow's Assemble step, eighteen REST
routes and eighteen MCP tools (category `generation`).

The screen's captures are written by `frontend/e2e/generation.spec.ts` in both colour modes:
`e2e/captures/{dark,light}-generation-detail.png`, `-generation-new-run.png`,
`-generation-refusals.png` and `-version-diversity.png`.

## Reading a run at a glance

Each run tile leads with what the run is for: its kind and the dataset it reads, by name and
version number ("Minimal pairs from highstakes-chat v3"; the version id is in the tooltip), then the
behaviour the data is for. The behaviour is read from the records that already name one: a detector
set built from the same dataset (its behaviour key and what a positive label means), or the rubric
of the minimal-pair chain the run belongs to. When neither exists the tile says "No behaviour set";
give a behaviour key to the detector set or the rubric to fill it in.

The next lines say when (started and ended in US Eastern time with the total duration, "Running for
…" while it runs, "Queued …, waiting …" before a worker picks it up), how (generator model, template,
seed rows and who started it) and the outcome (generated, discarded with the commonest reasons,
pairs, and the candidate or pair version it produced). Opening a run shows the same at greater
length: every behaviour found and where, the queue wait, working time and attempts, the template's
sampling, the judge, the steering and the seed split.

"Revision not reported" means the model server did not say which commit of the model it served, so
rebuilding the data later is less certain. miServer reports the revision recorded on its model row,
also for a model that is not loaded when the run is planned; a model registered without one stays
"not reported". A plan says whose revision it reports: `model_revision_of` names the run's model
(the generator, not necessarily the resident model) and `model_revision_source` says which row it
came from (`resident`, or `listed` for a model miServer lists but has not loaded). A model miServer
records no revision for reports none, never the resident model's. The list filters by status and
behaviour and sorts newest first.

**Kept and discarded by template and by genre.** `GET /api/v1/generation-runs/{run_id}/breakdown`
(`dataworks_get_generation_breakdown`) counts a run's records by outcome (generated, which is kept,
discarded and skipped, each with its reasons and the kept share) per template, and per value of one
input column: the run's template-map column by default (a carrier run's genre), or the `column` you
name. Each record's value is its seed row's, read from the values the run sent, or from the input
version by the seed's row key when the run never read that column. It holds no row text, so one call
answers "every genre kept at least 60%" where paging the records would carry every text.

## How generated rows reach a version

A **generation run** calls the model and records what came back; a **version build** never calls a
model. Three ordinary versions per synthesis:

1. **Input version V** — must already have a held-out split (`HELD_OUT_MISSING` otherwise, naming
   the `split` operator as the next step). Seed rows come only from the seed splits you name, never
   from a held-out split (`HELD_OUT_SEED`), and only from rows whose origin is `source`.
2. **Candidate version C** — **Build candidate version** on a completed run. A system recipe runs
   `dw_generated_rows`, which adds every `generated` record of the run, reading only the chunks the
   run committed (each checked against its SHA-256) and refusing a run the build did not bind. Each
   added row carries `_dw_origin = generated`, its prompt and seed keys as parents, the seed row's
   split, and the metadata columns `generation_run_id`, `generation_record_index`,
   `generation_side` and `generation_model_id`.
3. **Filtered version F** — a recipe over C with any of `dw_judge_filter` (keep the verdicts you
   name, or a lowest score, from a judge run over the generated rows), `dw_pair_filter` (keep a
   steered pair only when a pairwise judge agrees with the chosen side in both orders),
   `dw_pair_from_scores` (one prompt/chosen/rejected row per prompt from the best- and worst-scored
   responses) and 004's `cluster_balancer` with `applies_to: generated` (default cap: the largest
   cluster among the source rows). Each touches only generated rows and records why each one left.

## What is checked on every response

Every request carries `X-miLLM-Strict: true` and `X-miLLM-Load-Policy: refuse` (miDataworks never
loads a model), the lease header when the run is pinned, a per-response seed, and the side's
steering. An unsteered side on miServer sends the explicit empty set `{"steering": {"features": []}}`,
so a globally active profile cannot steer it silently.

miServer's `X-miLLM-Steering` header is compared with what was asked for: kind, profile name and
source (`request`, not `active`), intensity (as a number), SAE, layer, feature count and the
steering-set hash (miServer's canonical form, pinned by its four published test vectors). A response is
recorded `generated` only on a match; otherwise it is `discarded` with its reason
(`steering_mismatch`, `steering_unreported`, `parse_failure`, `empty_response`) or `skipped`
(`context_overflow`, `row_error`, `endpoint_unavailable`). A missing header is recorded as absent and
read "not reported", never "unsteered".

`row_error` is a request the server refused for that row. `endpoint_unavailable` is a request that
failed because the server did: it could not be reached, failed after its retries, stayed busy, no
longer had the model loaded, lost the lease, or refused the key. The cause is read from the kind of
failure, never from its message. When the run is resumed, each `endpoint_unavailable` request is
sent again (both sides of a steered pair) as a new record that supersedes it: the skipped record
stays, the run's counts read only the latest attempt, and each record says its `attempt`, the
record it is a `retry_of` and the retry it was `superseded_by`. A `row_error` stays skipped. Records written before this
distinction (2026-11-26) say `row_error` for both and are not sent again. A `changed` flag or a `clamped` count is a mismatch.

A run whose endpoint is not miServer records `not_applicable` and is `pinned = false`; steering is
refused there (`STEERING_UNSUPPORTED`).

### A J-Lens profile as the setting (feature 026)

A side can also name a **J-Lens intervention profile** that is already active in miServer:
`{"kind": "jlens", "profile_id": "jp_..."}` (in the app, "J-Lens profile (active in miServer)" in the
steering picker). miDataworks reads the profile with `GET /api/jlens/profiles/{profile_id}` at plan, at
start and before every chunk, and never activates it. A profile miServer does not have is
`JLENS_PROFILE_NOT_FOUND`, an inactive one `JLENS_PROFILE_NOT_ACTIVE` (both 422), and a miServer that does
not serve the route (an older one) `JLENS_PROFILES_UNREADABLE` (502). A profile deactivated mid-run stops
the run with that code. The request carries no steering field for this side (a request cannot name a
J-Lens profile; miServer applies the active one). A response is kept only when `X-miLLM-Steering` reports
exactly one `jlens` member with that profile's `id` and no `changed`; any other id, member or kind is a
`steering_mismatch`. The header is kept verbatim on the record, so its primitive, gate, override and
identity flags travel with the row.

**Unsteered rows while a J-Lens profile is active** rely on miServer reading the explicit empty set as
unsteered (its PD-048-7: an explicitly unsteered request bypasses every J-Lens profile and reports
`none`). With that, they match. A miServer that does not honour it reports the `jlens` member on the
unsteered side, and the row is discarded `steering_mismatch`, never recorded as unsteered. A J-Lens side
and any other side are not comparable on one axis, so a steered pair cannot mix them (`NOT_ONE_AXIS`).

## Steered pairs

Two settings — a miServer profile by name, an inline feature set, or unsteered — must differ on exactly
one SAE feature of one SAE and layer (`NOT_ONE_AXIS` lists every differing index otherwise; one
cluster profile at two intensities moves every member and is refused). Both sides get the same
prompt, template, sampling and seed. A pair is kept only when **both** sides report the requested
steering; one mismatched side voids the pair. A profile is re-read before each chunk; if its
`updated_at` moved, the run fails with `profile_changed` and cannot be resumed.

miDataworks never creates, edits, activates or attaches anything in miServer: a missing profile is
`PROFILE_NOT_FOUND`, a missing SAE is `SAE_NOT_ATTACHED`.

## Carrier runs (feature 017)

Two modes generate a behaviour detector's carriers from a **carrier plan** version (`carrier_plan@1`,
see [Versions](versions.md#behaviour-builds-definition-plan-and-census)), one carrier per plan row:

- `carrier_slot`: the model writes the text around a **slot token** (one per run, `[[SLOT-…]]`,
  given to the template as `{slot}` where the plan row has a slot). A carrier that holds it zero
  times, or more often than its plan row has a slot, is dropped and counted (`slot_missing` when
  nothing marker-shaped is there, `slot_corrupted` when a marker with a wrong or re-cased code or a
  broken bracket is, `slot_repeated` in the run's counts); the element itself is inserted later, by
  code. A copy whose code is exactly the run's but whose word is garbled (`[[SLT-…]]`, `[[SL_…]]`,
  `[[SLOTS-…]]`) counts as the token: the record keeps the text with the canonical token in its
  place, lists the copy as written in `slot_repaired_from`, and the run counts it as
  `slot_garbled_repaired`. Runs that finished before this rule read as they did.
- `carrier_instructed`: the model writes the whole text from the row's planned cells (genre,
  framing, length band and each `planned_<sub-question>` are template placeholders).

A carrier run names its **generator** (`generator_model_id`), sent as each request's `model`: one
run per generator, and the endpoint must serve it (`MODEL_NOT_LOADED` on miServer,
`generator_not_served` elsewhere). To check a run before the model swap, plan it with
`assume_model` set to the run's model (the generation role's, or `generator_model_id`): the plan
then makes every check that needs no loaded model, including the revision and engine miServer
lists for that model, and `assumption.skipped` names the rest, always the name miServer serves the
model under (`served_name`); plan again after the load before starting. A start never takes
`assume_model`, and an assumption that is not the run's model is refused (`assume_model_mismatch`). Its templates come from a **template map** (`{"column": "genre",
"templates": {<value>: <respond template id>}}`); a plan value with no template is refused
(`template_unmapped_value`). The run takes **every** model-route plan row once, in row-key order
(leave `sample_size` out); rows marked `generator = template` are left to the synthesiser route.

**The template check.** A carrier template must never show the element: it is refused
(`slot_template_has_element`, naming the rule set and signal, or the phrase) when a signal of the
rule sets the run pins (`rule_sets`) fires on its text, system text included, or it holds a phrase
of the plan's declared phrase list. A template can be checked when it is saved too
(`check_rule_sets`, `check_phrases`).

**A version from carriers.** `dw_generated_rows` writes each carrier into the plan's text column
and copies every other plan column from its plan row; `generator` is the model that wrote it and
`generator_revision` its revision ("not reported" when the server gave none); `slot` becomes the
run's token. A version built from two runs records each row's own generator.

**Plans, resumes and top-ups.** The plan answer states the templates per value, the plan rows the
run takes and `estimate`: rows and run hours at the rate this behaviour's earlier carrier runs with
this generator achieved, or "not measured" (never zero) before one. A stopped run resumes without
sending a completed row again. A **top-up** (`responds_to: {version_id, cells}`) generates only the
named census cells; the version built from it names the earlier version and the cells in its step
report. `GENERATION_REQUESTS_IN_FLIGHT` (1 until measured) is how many plan rows' requests a
carrier run on the native engine path keeps in flight at once; the value is recorded on the run when
it starts (`requests_in_flight`; 1 for every other run and for the relay path, which send one at a
time). Rows are still decided and committed in plan order, so the records do not depend on it.

## Judge independence, by model family

A model may not grade the output of its own model family. The family comes from the model ID: last
path segment, lowercased, with quantisation (`GGUF`, `AWQ`, `Q4_K_M`, ...), chat (`Instruct`, `it`,
`chat`) and size (`8B`, `70B`, `8x7B`) suffixes removed, so `meta-llama/Llama-3.1-8B-Instruct`,
`bartowski/Llama-3.1-8B-Instruct-GGUF` and `meta-llama/Llama-3.1-70B-Instruct` are all family
`llama-3.1`. A publisher prefix also matches (`meta-llama-3.1` and `llama-3.1`). Steering and the
model revision do not separate a judge from a generator: a steered copy is the same weights. The
endpoint URL is ignored. The check runs when a run is planned and started, in the worker after the
first response (with the model that actually answered), in the independence check, in 005's
label-run preflight for any judge **or classifier** run over a version that holds a run's
generated rows, and in the minimal-pair join (`JUDGE_IS_GENERATOR`, whose details name the
`family`). The refusal says: "Choose a judge from a different model family." When the generation
endpoint inherits the judge's, the message says so.

### Model-family aliases

A fine-tune published under its own name has a family of its own name: `acme/Support-7B` is family
`support`, not the Llama it was tuned from. **Settings → Model families** lets you say otherwise: an
alias maps one family key to another family (`support` is `llama-3.1`). Type a model ID under "Model
to check" to see its family key and the family it is treated as. Saving or clearing an alias needs a
reason; both are kept in the alias history with your name, and the Settings PIN is asked when one is
set. An alias applies once (an alias of an alias is not followed), to both models of a comparison,
and to both families of a distilled model.

Every independence check reads the table when it runs: planning and starting a run, the worker, the
independence check, the label-run preflight, the minimal-pair join, the J-Lens independence
warnings and the Corrections list. A refusal names the family after the alias. Changing the table
does not change a run already refused or allowed; a running generation run is checked again by its
worker.

Agents read the table with `dataworks_get_model_families` and ask for a change with
`dataworks_request_model_family_alias` or `dataworks_request_model_family_alias_clear`, with a
reason. Each request waits for you on the Approvals screen (`family_alias_write`); once approved it
is recorded as your change, naming the agent and the approval.

## The diversity report

On Version detail, for a version that binds a generation run: distinct-1, distinct-2, embedding
spread (mean cosine distance to the centroid), cluster coverage and the largest cluster's share, each
with a 95% interval, against the nearest ancestor that holds no generated row. Intervals come from
half-size subsamples of both sides at one size (a with-replacement bootstrap lowers distinct counts by
construction). A figure **falls** only when its whole interval is past the reference's.

Two controls must pass or the verdict is `invalid`. The negative control: a reference sample
half-replaced by copies from its largest cluster (and, for spread, by one row's nearest neighbours)
must fall. The positive control: the reference is split into two random halves eight times, and on
each figure the halves must not differ by more than the figures' own intervals allow. The control
fails a figure when the average squared difference, in standard errors, passes a bound that random
halves of a correctly measured figure pass on 0.1% of reports (the check's `statistic` shows each
figure's average, the bound, and how many splits fell). Coverage moves in whole clusters, so one
cluster's difference is not counted.

Every report records its **method version** (`method_version` on the report, and in `method`).
Version 1 asked one split of the reference not to fall, which 0.4–0.8% of reports failed on noise alone
and read `invalid`; version 2 (2026-10-19) fixed that. Version 3 (proposed 2026-10-19, pending the
operator's decision) changes how the **largest-cluster share** is measured: the clusters are fitted on
the distinct texts of both samples, instead of on the reference alone. On the reference's own clusters,
new rows that resemble no cluster all landed in the most diffuse one, so the share "fell" for most
versions that only added fresh rows like the reference's (70% on a joke corpus); on the shared fit it
did not (0 in 600), and a version where 30% of the rows are near-copies of one text still falls (87%).
The share now only rises when a concentration outgrows the reference's own largest cluster; smaller
repetition shows in distinct-1 and distinct-2. Cluster coverage and every other figure are unchanged.
A report is kept with the method it was written with. To get a report at the current version, run the
report again from the version; the new report is added and becomes the one shown. Without an embeddings endpoint, spread is `not measured` and clusters are
lexical. A `falls` verdict warns ("Cap the largest cluster or generate from more seed rows") and
refuses nothing: the publish checks add the note `diversity_falling` to the card. A Beat sweep
queues a report for every completed version with generated rows that has none. A report measures
text: with no column named it takes the first content column that holds text, never a number such
as an index source's `idx`, and asking for a number is refused. When the sweep's report cannot
compare the version with its reference (different non-held-out splits, or a column the reference
lacks), it reads `not measured` and says why, and D-10 notes the reason; asking for that report
yourself is refused, naming the difference. An ancestor with no text in the column, such as a carrier
plan, is no reference. The sweep does not queue a report again after a refusal, and it stops after `DIVERSITY_SWEEP_MAX_ATTEMPTS` unexpected failures (an unreachable embeddings endpoint);
run the report from the version to try again. Rows whose text is empty are not sampled (an
embeddings endpoint refuses an empty input); the report records how many it left out on each side
(`method.blank_rows_excluded`).

### Breakdown by generator and by genre

`breakdown_by` (for example `["generator", "genre"]`, at most four columns the version has) adds
`figures.breakdown`: for each value of each column, its rows against the rows of every OTHER value,
at one subsample size: distinct-1, distinct-2 and lexical cluster coverage (spread is not measured
per group). A value whose whole interval lies below the others' `falls` (`falling` names the
figures). A version made only of carriers has no ancestor without generated rows: the report reads
"reference: not measured" and the breakdown still compares its generators and genres with each
other. A column the version lacks is refused before any job (`breakdown_column_missing`).

## Settings

`GENERATION_ENGINE_PATH` (`native` by default; `relay` runs 007's operator on 003's loopback relay),
`MISERVER_STEERING_SUPPORTED` (`true` since miServer serves feature 028), `GENERATION_CHUNK_SIZE`,
`GENERATION_PREVIEW_MAX_PROMPTS`, `GENERATION_PREVIEW_TIMEOUT_SECONDS`, `GENERATION_MAX_N_RESPONSES`,
`DIVERSITY_SAMPLE_SIZE`, `DIVERSITY_BOOTSTRAP_RESAMPLES`, `DIVERSITY_SWEEP_SECONDS`, `DIVERSITY_SWEEP_MAX_ATTEMPTS`,
`DIVERSITY_CLUSTER_K`, `GENERATION_REQUESTS_IN_FLIGHT` (see `.env.example`).
