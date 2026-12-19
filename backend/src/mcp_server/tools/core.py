"""Category ``core``: health, guidance, jobs and approvals (FR-010.19, .20, .21, .24).

Foundation routes: ``GET /api/health`` (3.7), the jobs routes (5.7), the approval routes (9.3).
``dataworks_howto`` makes no request; it is the server's own guidance.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..client import DataworksClient
from ..context import (
    ID_PATTERN,
    JOB,
    READ,
    ArchiveReason,
    IncludeArchived,
    Limit,
    Page,
    ToolContext,
    archive_body,
)
from ..health_gate import gated_call

# The approval actions an agent's request can wait on, in the howto's words. The MCP server has no
# import of the backend's core (ADR-016: its own deployment), so this list is kept here and
# tests/unit/mcp/test_core_tools.py pins its names equal to core.agent_origin.APPROVAL_ACTIONS; the
# count in the text is derived from it (ENH-008 section 3.3 item 6: it once said "Nine" over ten).
HOWTO_APPROVAL_ACTIONS: tuple[tuple[str, str], ...] = (
    ("hub_push", "any push to the Hub"),
    ("agent_label_rows", "over 5,000 agent-labelled rows per version per 24 hours"),
    ("version_delete", "deleting a version"),
    (
        "millm_model_load",
        "miDataworks's own gate for loading a model in miServer, not miServer's; no route uses it yet",
    ),
    (
        "secret_write",
        "an HF token or an API key; kept only so older requests still read: since ENH-014 D1b no "
        "agent can file one, because REST refuses an agent's secret in code",
    ),
    ("source_annotate", "a source's licence, terms or detection override"),
    ("gate_target_write", "a calibration gate target or a probe reproduction link"),
    ("config_write", "changing or resetting a runtime environment setting"),
    (
        "paid_classifier_run",
        "any label run, start or resume, on a paid classifier endpoint, whatever its size",
    ),
    ("code_rule_save", "saving a code rule whose content hash is not approved"),
    ("warning_level_write", "changing or clearing a shortcut-audit warning level, with a reason"),
    ("family_alias_write", "setting or clearing a model-family alias, with a reason"),
    (
        "sensitivity_declare",
        "a build that declares data not sensitive over inputs not already declared so",
    ),
    (
        "external_endpoint_override",
        "one run that sends rows of a private_only or sensitive version to an external endpoint",
    ),
)

_NUMBER_WORDS = (
    "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen "
    "Fifteen Sixteen Seventeen Eighteen Nineteen Twenty"
).split()


def _count_word(n: int) -> str:
    return _NUMBER_WORDS[n] if n < len(_NUMBER_WORDS) else str(n)


def _approvals_howto() -> str:
    # Each action name is written as a code span: it is an identifier an agent passes back, and
    # one of them (millm_model_load) is a frozen name (feature 020, register DR-18).
    listed = "; ".join(f"`{name}` ({what})" for name, what in HOWTO_APPROVAL_ACTIONS)
    return (
        f"{_count_word(len(HOWTO_APPROVAL_ACTIONS))} actions wait for the operator when an agent "
        f"asks: {listed}. The operator decides each one on miDataworks's Approvals screen; "
        "dataworks_list_approvals and dataworks_get_approval_status read them. The approval "
        "binds to the exact request: changing any field after approval needs a new approval."
    )


HOWTO: dict[str, str] = {
    "overview": (
        "miDataworks makes data: it imports Hugging Face (HF) datasets and uploads as sources, "
        "builds immutable dataset versions from recipes (ordered operator steps), checks and "
        "publishes versions to the Hub, and exports training sets for TRL (Transformer "
        "Reinforcement Learning) and miForge. Workflow: dataworks_preview_hf_dataset -> "
        "dataworks_import_hf_dataset (a job) -> dataworks_create_dataset -> dataworks_save_recipe "
        "-> dataworks_build_version (a job) -> dataworks_get_version -> "
        "dataworks_build_version_files -> dataworks_run_publish_checks -> "
        "dataworks_publish_version (waits for the operator). A file of your own: "
        "dataworks_upload_file for a small one (inside the call, at most 10 MiB); for a large "
        "one, dataworks_get_upload_url, then ONE `curl -T <file> '<url>'` to the miDataworks "
        "LAN host, with that URL only, once (operator decision 2026-11-25). No approval; the "
        "PUT answers the import job."
    ),
    "results": (
        "Three result shapes. (1) The resource. (2) A pending approval: {approval_id, status: "
        "'pending', action, request_digest, expires_at}. The operator approves or rejects it in "
        "miDataworks; poll dataworks_get_approval_status. Agents cannot approve (403 "
        "AGENT_CANNOT_DECIDE). An approval expires after 24 hours. (3) {unavailable: <dependency>, "
        "reason}: the backend, PostgreSQL, Redis or the data volume is down. Report it; do not "
        "retry in a loop. A pending approval also carries approval {id, status, decide_in: "
        "'midataworks', then: 'server_runs', summary}, the suite's shared shape "
        "(mistudio.result-language/v1): then server_runs means miDataworks runs the request "
        "itself once the operator approves; call once, then poll dataworks_get_approval_status "
        "until approval.status is executed, failed, rejected or expired. Wherever an answer has "
        "next (a hint to call next), next_steps holds the same as a list of {tool, args, why}. A "
        "tool error is laid out as: line 1 '<code>: <one-line message>' (code in lower case), "
        "then 'fix: ...' and 'next: [...]' when known, then the original text, for a backend "
        "refusal 'CODE (status): message {details}'. An unknown argument name is "
        "'unknown_arguments: ...' and nothing ran."
    ),
    "approvals": _approvals_howto(),
    "jobs": (
        "Imports, builds, publish builds, checks, publishes and exports run as jobs. A route that "
        "starts one returns a job ID; poll dataworks_job_status. A build's message names its "
        "current step and whether it is queued for a worker, running, recording output or waiting "
        "on another build computing the same step. dataworks_cancel_job requests a cooperative "
        "stop: the job stops at its next checkpoint (a build that is only waiting stops at once). "
        "Heavy reads (dataworks_list_jobs, dataworks_check_detector_set, the shortcut audit) "
        "answer a summary by default; pass detail=full for everything. "
        "dataworks_run_version_check runs a check operator (dataworks_list_operators shows "
        "check: true) over every row of a version: the job's result is verdict pass, or verdict "
        "refused with the refusal's code. A preview stops at a sample, so its pass proves nothing "
        "about the rest; a step's refusal in a preview is a 4xx error carrying its code and details."
    ),
    "data_designer": (
        "Data Designer (dd_*) steps. A template sees the version's content columns and any other "
        "non-system column it names: a metadata column, or an earlier dd_* step's output (always "
        "metadata), so chained dd_* steps work in ONE build. _dw_* columns are never visible. "
        "Templates follow Data Designer's sandbox: no {% set %}, include, import, macro, extends "
        "or block; no loop inside a loop; no {{ self }}; at most 600 nodes and nesting depth 10; "
        "only Data Designer's filters (abs, capitalize, first, float, int, items, last, length, "
        "list, lower, max, min, replace, reverse, round, sort, string, title, trim, truncate, "
        "unique, upper, urlencode, jsonpath, ...). Check before building: "
        "dataworks_validate_operator_params (pass columns to check references) or "
        "dataworks_validate_recipe (pass columns, or use dataworks_plan_build, to check each "
        "template against the columns its step will really see); both name the rule that fails "
        "(too_deep, too_many_nodes, unknown_reference ...). A recipe holds at most 64 steps. "
        'Types are kept: a column stored as text reaches the template as text ("9" is never 9, '
        "JSON text never an object), and an expression's output is stored as its dtype. A "
        "preview shows each example's computed values. A failed preview reads status "
        "failed with Data Designer's message. A row an expression renders empty for is dropped "
        "with reason dd.empty_render (an intended skip); dd.render_error, dd.type_cast_error and "
        "dd.not_generated are failures. dd_expression is deterministic; dd_llm_* are not."
    ),
    "identifiers": (
        "Identifier and pattern data (identifier dictionaries) needs no template chain. Rows from "
        "nothing: dataworks_create_index_source(rows) gives one integer column (build with "
        "column_roles {idx: content}). synth_identifier makes one value per row for a scheme "
        "(card_pan, ssn_us, aba_routing, iban, nhs, aadhaar) from a seed: valid_share valid "
        "values in your delimiter styles, the rest with a named perturbation (bad_check_digit, "
        "wrong_length, mixed_delimiters, adjacent_letters, bad_prefix / bad_range for SSN, "
        "masked), writing value, scheme, perturbation, valid and detail. checksum_validate checks "
        "a column with the same rules and writes cv_valid, cv_reason, cv_tier (none/low/medium "
        "per the documented confidence tables), cv_layout and the value's span cv_start/cv_end "
        "(mode=value with before_column/after_column for the neighbouring text; mode=scan for "
        "free text). phrase_proximity measures the nearest listed phrase to that span in UTF-8 "
        "bytes (pp_distance, pp_phrase, pp_near within max_distance_bytes; key_phrases adds "
        "per-row phrases such as an IBAN's country name). regex_match matches an RE2-like "
        'pattern and records spans. rule_label writes a column from ordered rules ("high if '
        'cv_tier == medium and pp_near == true", default "@cv_tier"). drop_columns removes '
        "helper columns. A Credit Cards labelling stage is 4 steps: checksum_validate, "
        "phrase_proximity, rule_label (tier), rule_label (label). Every one is deterministic and "
        "calls no model; previews show the values computed."
    ),
    "rule_signals": (
        "Rule signals (feature 016) decide facts about text deterministically, the same way in "
        "every app (the contract docs/schemas/rule-signal-cases-v1.json). Validators: "
        "dataworks_list_validators and dataworks_get_validator list the formats (card_pan, "
        "ssn_us, aba_routing, iban, nhs, aadhaar, masked) and algorithms (luhn, mod97_10, "
        "verhoeff, weighted_mod, length_charset), each by exact version, with its reasons and "
        "cases. A rule set (format midataworks.rule-set/v1, docs/schemas/midataworks-rule-set-v1"
        ".json) has signals (pattern in an RE2 dialect, proximity, validator, lexical_weights), "
        "named expressions (signal, all, any, not, within_n), outputs (fired, count, first, "
        "spans, field), vetoes and the cases it must pass. Spans are in characters (code "
        "points). The loop: write a document -> dataworks_validate_rule_set (every failing "
        "case with each signal's verdict) -> dataworks_preview_rule_set on a text (never "
        "stored) -> dataworks_save_rule_set (refuses anything not clean; a firing and a "
        "non-firing case per output, a case per veto; edits make version n+1) -> "
        "dataworks_get_rule_set (its sha256 is the pin) -> a recipe step rule_set@1 with "
        "rule_set_name, rule_set_version, rule_set_sha256, use (label, veto, screen, "
        "decoy_check, conflict_scan) and text_column -> dataworks_build_version; the build "
        "records each use. dataworks_plan_recipe_upgrade shows a newer version and the "
        "difference; nothing moves until the recipe is saved. dataworks_clone_rule_set copies a "
        "rule set to another behaviour key with JSON Pointer substitutions; "
        "dataworks_get_rule_set_difference compares two versions; "
        "dataworks_archive_rule_set hides one (dataworks_unarchive_rule_set). Derived rules: "
        "dataworks_derive_rule_set (a job) proposes literals from a labelled version, measured "
        "on grouped held-out rows only; dataworks_get_rule_derivation reads the figures (or not "
        "measured) and the draft, which dataworks_save_rule_set saves with its provenance; a "
        "version built with it inherits the source's visibility. Every answer carries next: the "
        "tool to call after it."
    ),
    "code_rules": (
        "Code rules (feature 018) let the operator's own Python decide a fact a declarative rule "
        "cannot (a checksum, a table lookup), run ONLY inside an isolated runner: a WebAssembly "
        "guest with no files, no network, no environment, fuel and a memory cap, one fresh "
        "instance per text. A code rule can only report a COUNT per text, never text; a call "
        "that fails reads a reason (rule_resource_limit, rule_timeout, rule_error, "
        "rule_output_invalid, rule_input_too_large, rule_load_refused, rule_worker_unavailable, "
        "rule_not_approved), never 'did not fire'. The loop: dataworks_get_runner_contract (the "
        "modules you may import, the limits, the reasons) -> write a document (runner_contract, "
        "source, functions, params_schema, derived_from) and its cases (a firing and a "
        "non-firing case per function) -> dataworks_test_code_rule (a dry run on the cases and "
        "your own texts; an error on your own text shows its type, line and a short message; "
        "nothing is stored; rate-limited) -> dataworks_save_code_rule. A save runs every case "
        "twice at the contract floor first and refuses anything not clean, naming the item. A "
        "document whose SHA-256 the operator has not approved WAITS for the operator: you get a "
        "pending approval (poll dataworks_get_approval_status) and the operator reads the source "
        "and its case results before anything is stored. Editing only the cases keeps the hash "
        "and needs no new approval; any change to the source, functions, schema or derived_from "
        "does. dataworks_list_code_rules and dataworks_get_code_rule show the approval state and "
        "whether a rule still passes under the runner's current contract version; "
        "dataworks_archive_code_rule hides one (dataworks_unarchive_code_rule). Only the operator "
        "approves or revokes a hash, on the Code rules screen: no tool does. Code rules are off "
        "until the operator switches them on (CODE_RULES_ENABLED). Every answer carries next."
    ),
    "behaviour_dataset": (
        "A behaviour detector dataset (feature 017) is built the same way for any behaviour: an "
        "identifier such as a card number, a routing number or an account number, or a behaviour "
        "that is not an identifier at all. A behaviour is data, never code: its key (the slug "
        "shared with miWorkbench's behaviour catalogue) goes on every object you make for it. Start "
        "with dataworks_get_behaviour_status(behaviour_key): it lists the behaviour's objects "
        "found by that key, what each last said, the ordered journey (each step with the tool "
        "to call), the next missing step and every approval still ahead. Call it again after "
        "each step; it reads only. The journey, in short: resolve the definition, save the rule "
        "set, save the generation templates and recipes, build the carrier plan, generate "
        "carriers per generator, build the labelled version with its value-directed held-out "
        "split and proof, score a stratified sample with a second opinion, read the agreement "
        "by stratum, send the disagreements to review, create the main and sub-question sets, "
        "check them and send them. A new set takes the catalogue's current definition; when "
        "miWorkbench's catalogue moves on, an existing set keeps its own until "
        "dataworks_reread_behaviour_definition moves it (D-10 names that step). An A/B arm that "
        "differs only in training rows is a training-only set with borrows_from_set_id: it "
        "reuses the sent sibling's evaluation views. Every list takes page, limit and "
        "behaviour_key. To start "
        "another behaviour from a proven one, clone its recipes, templates and rule sets with "
        "substitutions and read dataworks_get_clone_difference. A large table (a census, an "
        "agreement by stratum, a proof's values) comes back worst first with a page token; "
        "dataworks_get_result_download_url gives the whole table as a file, and kind labels gives "
        "a whole label run's scores the same way. Read a label before sending: "
        "dataworks_get_version_crosstab counts it by plan columns per split, and "
        "dataworks_get_calibration_label_agreement measures it against the people's answers. The "
        "calibration_labels operator turns a calibration set into a test set, and a set binds it "
        "as an extra_eval role, sent to miWorkbench in_distribution, so it stays out of rung 2. "
        "A stack (one probe per form, each its own set) is a family of recipes that differ in "
        "a rule or two: save one, then dataworks_clone_recipe it once per probe with "
        "substitutions (JSON Pointers into the body, such as /steps/0/params/rules/2). To move "
        "some rows to another split and leave the rest (enough positives in the in-distribution "
        "test), use split version 1.2.0 mode move with move_where, move_to, move_fraction and "
        "group_columns, so a row's minimal-pair siblings move with it. rule_label version 1 "
        "writes a rule's true as True; version 2 writes values as typed. Send a stack's sets "
        "with one dataworks_send_detector_sets call: it builds every set's publish files and "
        "waits. dataworks_get_version_manifest builds a version's files itself when it has none. "
        "Approvals are "
        "the operator's; a gated call returns a pending approval to poll."
    ),
    "wsp_partitions": (
        "Weight-space programming (WSP) partitions mark what each split of a version is FOR when "
        "a caller fits or changes weights. Role wsp_practice: a caller may fit on these rows. "
        "Role wsp_heldout: it may only evaluate on them; such a split is always held_out: true, "
        "and miDataworks refuses any build in which one of its rows (exact duplicates, by row "
        "key) appears in a split that is not wsp_heldout, in the version or in a child, refuses "
        "generated rows in it, refuses binding it to a detector set as train or "
        "calibration_negatives, and refuses a download with purpose wsp_practice of it. "
        "Three more roles are PROTECTED exactly as wsp_heldout is (held_out: true, never "
        "practice, every refusal above): wsp_validation (miForge scores it during a run; the "
        "editor sees aggregates only), wsp_calibration (rows that only set null thresholds) and "
        "wsp_hidden_regression (read only by miForge's submission gate). An inherited protected "
        "split keeps its role: re-declaring it under another protected role is refused "
        "wsp_protected_role_changed. A consumer that does not know a role refuses it. A "
        "protected split may declare its bootstrap group key with wsp_group_keys (source, "
        "template, camera, location or sequence; none) and wsp_group_columns (the column "
        "holding it), one entry per split; finalize refuses wsp_group_column_invalid when the "
        "column is missing or empty on a row (and the publish build and export refuse it when "
        "the shipped file drops or blanks it), and the manifest carries wsp.group_key {kind, "
        "column}. Set "
        "kinds: in_distribution, hard_negatives, everyday_text, nonsense_text, long_untruncated "
        "and activation_corpus. Characters are Unicode code points (what Python's len counts); "
        "min_chars is a floor every row of the split meets; a long_untruncated partition states "
        "a floor of at least 1, so each of its rows really is that long. "
        "dataworks_get_wsp_partitions lists a version's partitions with rows and version_length "
        "(measured on the version's file); a manifest's length is measured on the files that "
        "ship. Mark partitions with a split step at version 1.3.0: wsp_roles, wsp_set_kinds and "
        "wsp_min_chars, one entry per split_names entry (none for a split that is not one), and "
        "wsp_text_column. A child keeps its parent's marks. To ADD a held-out split to a "
        "version that inherits one (a reserve drawn from rows the parent does not place), use "
        "ONE split 1.3.0 reassign step directed by the system column _dw_split: split_names "
        "[unused, new, inherited], split_fractions [0, 1, 0], held_out [new, inherited], "
        "directing_columns [_dw_split], held_out_values [inherited], held_out_value_columns "
        "[_dw_split], held_out_split_names [inherited], and the inherited split's mark repeated "
        "exactly. An inherited held-out split keeps exactly its rows: a build in which it gains "
        "any row is refused wsp_heldout_grew, so a larger held-out set is always a new split. "
        "The inherited rows go back to their split by value, so no other row joins it; "
        "a sample step before it (stratified, strata [_dw_split]) sets how many rows the new "
        "split gets. Mode move only moves rows into a split that already has rows. Steps may "
        "read the system columns (_dw_split, _dw_source_locator, _dw_occurrence, _dw_origin, "
        "_dw_source_id, _dw_row_key, _dw_parent_keys) wherever they read a column, except a "
        "Data Designer template; no step may write a _dw_ column (system_column_write). "
        "Sensitivity: a recipe may declare "
        "sensitivity sensitive or not_sensitive; a version is never less sensitive than its "
        "inputs, and a source of recorded user traffic (session data) makes it sensitive, even "
        "when marked after the build. Absent or null sensitivity is unknown, and miWorkbench "
        "and miForge treat it as sensitive. The value in dataworks_get_version is "
        "authoritative: a consumer MUST re-read it before the data reaches anywhere an external "
        "model may read it, because a stored manifest is a snapshot. A sensitive version "
        "publishes and sends privately only. An agent's build that declares data not_sensitive "
        "waits for the operator (approval action sensitivity_declare). The journey: import each "
        "source, save the recipe (its last step split 1.3.0 in keep_source mode with held_out "
        "and the wsp parameters, its body's sensitivity), build the version, read "
        "dataworks_get_wsp_partitions, publish privately; miWorkbench then registers the views "
        "by version."
    ),
    "jlens_sets": (
        "J-Lens sets (feature 026) are versions whose splits carry a J-Lens mark: the data "
        "miWorkbench fits and evaluates a J-Lens with. A recipe declares the set in its body's "
        "jlens (set_kind, model_id, overlap_with: up to 15 evaluation version ids, params); "
        "kinds: fit_corpus, minimal_pairs, watchlist_calibration, control_vocabulary, "
        "annotation_features, annotation_labels, replication_eval. A fitting corpus has at least "
        "100 rows (refused jlens_fit_corpus_too_small with the count and the floor), rows inside "
        "its character band (truncate_chars@1 cuts long rows), and never sensitive data (refused "
        "jlens_sensitive_fit_corpus at build, finalize, publish, export and send). Workflow: "
        "(1) dataworks_plan_fit_corpus with the model and its inputs (a dry run: the band and "
        "where it came from, the rows inside it against the floor, every refusal), then "
        "dataworks_build_fit_corpus with a dataset_id: it saves the model's built-in recipe "
        "with your n, seed and band (the same parameters give the same recipe) and starts the "
        "build. The band: the recipe's own fit default (Llama-3.1-8B: 400 - 550 characters), "
        "else miWorkbench's measured band for the model when miWorkbench serves one, else your "
        "band entry {min_chars, max_chars, reason, reference}; an entry that differs from "
        "miWorkbench's is refused jlens_band_conflict, and a miWorkbench with no measurement for "
        "the model refuses jlens_band_unmeasured naming its measure_jlens_corpus_band. The band "
        "is saved in the recipe, so a rebuild never calls miWorkbench. Any other recipe can "
        "declare a set too; (2) dataworks_run_jlens_overlap with the "
        "fitting version and its evaluation versions: exact and near duplicates, and containment "
        "(a short evaluation prompt inside a fitting row, measured at its own length down to "
        "n_min words); (3) dataworks_get_jlens_set reads the marks, the overlap state, the "
        "caveats a publish would carry and, when rows overlap, decontaminate_steps "
        "(decontaminate@1.1.0 pinned to each evaluation version's logical digest) to add to the "
        "recipe; overlap never refuses a publish, it is carried as the caveat "
        "jlens_overlap_found (jlens_overlap_not_checked when no current report); (4) publish to "
        "the Hub; (5) optionally dataworks_send_fit_corpus asks miWorkbench to download it at "
        "its publish commit. Standalone: with no miWorkbench configured every step but the send "
        "works (enter the band for a model without a fit default), and the send answers "
        "`mistudio_not_configured`; publish and import the set in "
        "miWorkbench from the Hub instead. dataworks_list_jlens_sets filters the shelf by "
        "model_id and set_kind. dataworks_run_contamination_check also takes "
        "benchmark_version_ids (a version as the benchmark, pinned when asked) and n_min. "
        "Concept pairs: a minimal_pairs recipe keeps each pair in one split: its split step "
        "runs in keep_source mode when it names neither mode nor group_column (reassign "
        "without group_column pair_id splits pairs and finalize refuses pair_incomplete). "
        "dataworks_start_minimal_pairs with concept_mode, then "
        "dataworks_run_jlens_token_check (dataworks_get_jlens_token_check reads it; "
        "not_measured with the reason when miWorkbench cannot answer). Calibration: "
        "dataworks_build_watchlist_calibration_set (held_out must be human-labelled) and "
        "dataworks_build_control_vocabulary. Annotation sets: "
        "dataworks_import_annotation_features (rows to upload, or sae_id to pull from "
        "miWorkbench; refused jlens_annotation_fields_not_served before any page when "
        "miWorkbench lacks the fields; pulled rows with no J-lens are skipped and counted in "
        "skipped.by_reason, and an all-lens-less pull refuses jlens_pull_all_lensless), dataworks_start_label_run per judge with subject_model, "
        "dataworks_start_annotation_judging (families must differ; independence warnings, never "
        "refused), dataworks_build_annotation_labels, dataworks_create_annotation_queues. A "
        "steering setting of kind jlens names a miServer J-Lens profile. No J-Lens tool adds an "
        "approval action."
    ),
    "corrections": (
        "ENH-018 corrected several measurements. Results computed before a fix are not changed in "
        "place: they say 'Computed before ENH-018 fix <ids>' with how to compute them again. "
        "dataworks_list_math_fix_reruns lists every stored result computed before a fix, with its "
        "fix ids, the method it used, the method a re-run uses now, and the action (screen, tool "
        "and arguments) that computes it again; filter by kind. dataworks_get_thresholds lists "
        "every gate constant with its live value and its source (a paper, an operator decision, "
        "derived, or to_be_measured with its experiment; the operator approved the provisional "
        "bars, source ref Q-OP-21). Calibration: the AUROC verdict is the ranking gate, not a "
        "calibration claim; the rater rule is paired_rater (the lower bound of the paired "
        "interval of labeler minus held-out rater must reach -0.05, from 30 rows; fewer answer "
        "insufficient with too_few_rows); the calibration gate (calibration_gate in "
        "dataworks_get_calibration) checks expected calibration error and kept-positive "
        "precision, and it and a small class (under 10 rows of a class) add notes, never a block. "
        "Judges: dataworks_aggregate_judges takes method plurality (default; each row states its "
        "winning_share and is flagged no_majority at half or less) or dawid_skene (4+ verdicts on "
        "every row and 200+ rows, else aggregation_method_refused); every aggregate stores "
        "Krippendorff's alpha. A judge may not grade its own model family's output: steering, "
        "revision, size and quantisation do not change the family (JUDGE_IS_GENERATOR names it). "
        "Leakage: dataworks_run_leakage_check confirms each MinHash candidate by its exact "
        "Jaccard and states recall_at_threshold; dedup_minhash@1.1.0, leakage_check@1.1.0 and "
        "decontaminate@1.2.0 are the current recipe steps (dataworks_plan_recipe_upgrade "
        "upgrades an old recipe). Contamination ignores n-grams in more than 10 rows "
        "(boilerplate); J-Lens overlap refuses n_min below 8. Both lists are on the Settings "
        "every family decision reads the table. The operator's alias table says one family key is "
        "another family (a fine-tune under its own name): dataworks_get_model_families shows it, "
        "its history and, given model_id, the key a model gives; "
        "dataworks_request_model_family_alias and dataworks_request_model_family_alias_clear ask "
        "the operator (family_alias_write); on the Settings screen under Model families. "
        "screen under Corrections."
    ),
    "secrets": (
        "No tool takes, changes or clears a token or an API key (ENH-014 D1b): the Hugging Face "
        "token and endpoint keys are the operator's alone, entered on the Settings screen, stored "
        "encrypted and never returned (reads show a mask). REST refuses an agent's secret in code: "
        "a settings write or clear of a secret, or an endpoint-role write carrying api_key, answers "
        "403 agent_forbidden; a Hub preview or import carrying access_token answers 422 "
        "agent_token_not_accepted. An agent's Hugging Face search, preview and import are "
        "anonymous, so a private or gated repository is refused: ask the operator to import it "
        "from the Sources screen. To change a role's model, server or price without a key, use "
        "dataworks_propose_endpoint_role: it sends no key and files a config_write approval."
    ),
}


def register(mcp: MCPServer, client: DataworksClient, ctx: ToolContext) -> None:
    @mcp.tool()
    async def dataworks_health() -> Any:
        """The backend's health: overall status and each dependency (PostgreSQL, Redis, the data
        volume, miServer, miWorkbench) with a reason when it is down. Not gated: it is how you learn
        what is down. Returns {"unavailable": "backend", "reason": ...} when the backend itself
        cannot be reached."""

        async def call() -> Any:
            return await client.get("/api/health")

        return await gated_call(ctx.gate, ("backend",), call)

    @mcp.tool()
    async def dataworks_howto(
        topic: Annotated[
            Literal[
                "overview",
                "results",
                "approvals",
                "jobs",
                "secrets",
                "data_designer",
                "identifiers",
                "rule_signals",
                "code_rules",
                "behaviour_dataset",
                "wsp_partitions",
                "jlens_sets",
                "corrections",
            ]
            | None,
            Field(description="One topic; omit for the list of topics with the overview."),
        ] = None,
    ) -> Any:
        """Guidance for agents: the workflow, the three result shapes (resource, pending approval,
        unavailable), the approval actions, jobs and secrets. Call this first. Makes no
        request to the backend."""
        if topic is None:
            return {"topics": sorted(HOWTO), "overview": HOWTO["overview"]}
        return {"topic": topic, "text": HOWTO[topic]}

    @mcp.tool()
    async def dataworks_list_jobs(
        state: Annotated[
            Literal["active", "failed", "finished"] | None,
            Field(description="Filter: active (queued or running), failed, or finished."),
        ] = None,
        kind: Annotated[
            str | None,
            Field(description="Filter by job kind, for example hf_import.", max_length=64),
        ] = None,
        limit: Annotated[
            int, Field(description="At most this many, newest first.", ge=1, le=500)
        ] = 50,
        detail: Annotated[
            Literal["summary", "full"],
            Field(description="summary (default) leaves out each job's params and result."),
        ] = "summary",
        page: Page = 1,
    ) -> Any:
        """List jobs (imports, builds, publishes, exports) with state and progress, newest
        first. A build's message names its current step and whether it is queued for a worker,
        running, or waiting on another build."""
        return await gated_call(
            ctx.gate,
            READ,
            lambda: client.get(
                "/jobs", state=state, kind=kind, limit=limit, detail=detail, page=page
            ),
        )

    @mcp.tool()
    async def dataworks_job_status(
        job_id: Annotated[str, Field(description="Job ID, job_...", pattern=ID_PATTERN)],
    ) -> Any:
        """One job's state, progress, result reference and error."""
        return await gated_call(ctx.gate, READ, lambda: client.get(f"/jobs/{job_id}"))

    @mcp.tool()
    async def dataworks_cancel_job(
        job_id: Annotated[str, Field(description="Job ID, job_...", pattern=ID_PATTERN)],
        reason: Annotated[
            str, Field(description="Why the job is cancelled; recorded on the job.", max_length=500)
        ] = "Cancelled by an agent.",
    ) -> Any:
        """Request a cooperative stop of a running or queued job. The job stops at its next
        checkpoint; poll dataworks_job_status for the final state."""
        return await gated_call(
            ctx.gate,
            READ,
            lambda: client.post(f"/jobs/{job_id}/cancel", json_body={"reason": reason}),
        )

    @mcp.tool()
    async def dataworks_dismiss_job(
        job_id: Annotated[str, Field(description="Job ID, job_...", pattern=ID_PATTERN)],
    ) -> Any:
        """Hide a failed or cancelled job from the failed-operations list. The record is kept:
        dataworks_job_status still reads it."""
        return await gated_call(ctx.gate, READ, lambda: client.post(f"/jobs/{job_id}/dismiss"))

    @mcp.tool()
    async def dataworks_dismiss_failed_jobs(
        kind: Annotated[
            str | None, Field(description="Only failed jobs of this kind.", max_length=64)
        ] = None,
        before: Annotated[
            str | None,
            Field(description="Only jobs that failed before this ISO 8601 time.", max_length=64),
        ] = None,
    ) -> Any:
        """Hide every failed job from the failed-operations list in one call (optionally one kind,
        or those that failed before a time). Answers dismissed_count. The records are kept."""
        body = {k: v for k, v in {"kind": kind, "before": before}.items() if v is not None}
        return await gated_call(
            ctx.gate, READ, lambda: client.post("/jobs/failed/dismiss-all", json_body=body)
        )

    @mcp.tool()
    async def dataworks_run_selftest(
        duration_seconds: Annotated[
            float,
            Field(description="How long the synthetic job runs, at most 60 seconds.", ge=0, le=60),
        ] = 10,
        rows: Annotated[
            int,
            Field(description="Synthetic rows it counts, at most 10,000.", ge=1, le=10_000),
        ] = 1000,
    ) -> Any:
        """Start the job pipeline's self-test: a short synthetic job with no data, no GPU work and
        no paid call. Poll dataworks_job_status; it proves the worker, the queue and progress."""
        body = {"duration_seconds": duration_seconds, "rows": rows}
        return await gated_call(
            ctx.gate, JOB, lambda: client.post("/jobs/selftest", json_body=body)
        )

    @mcp.tool()
    async def dataworks_list_approvals(
        status: Annotated[
            Literal["pending", "executing", "executed", "failed", "rejected", "expired"] | None,
            Field(description="Filter by status; omit for every approval, newest first."),
        ] = None,
        include_archived: IncludeArchived = False,
        page: Page = 1,
        limit: Limit = 50,
    ) -> Any:
        """List approval requests: action, who asked, status, expiry, and the result once run.
        Secret values are never included. Archived approvals are left out unless
        include_archived is true. One page, newest first, with the total."""
        return await gated_call(
            ctx.gate,
            READ,
            lambda: client.get(
                "/approvals",
                status=status,
                include_archived=include_archived,
                page=page,
                limit=limit,
            ),
        )

    @mcp.tool()
    async def dataworks_get_approval_status(
        approval_id: Annotated[str, Field(description="Approval ID, apr_...", pattern=ID_PATTERN)],
    ) -> Any:
        """One approval: pending, executing, executed (with result_kind and result_id), failed
        (with error), rejected (with reason) or expired. Poll this after a tool returned a
        pending approval."""
        return await gated_call(ctx.gate, READ, lambda: client.get(f"/approvals/{approval_id}"))

    @mcp.tool()
    async def dataworks_archive_approval(
        approval_id: Annotated[str, Field(description="Approval ID, apr_...", pattern=ID_PATTERN)],
        reason: ArchiveReason = None,
    ) -> Any:
        """Archive a rejected or expired approval: hide it from the default list. Archiving
        decides nothing and deletes nothing; dataworks_unarchive_approval restores it. Refused
        (approval_not_archivable) for any other status."""
        return await gated_call(
            ctx.gate,
            READ,
            lambda: client.post(
                f"/approvals/{approval_id}/archive", json_body=archive_body(reason)
            ),
        )

    @mcp.tool()
    async def dataworks_unarchive_approval(
        approval_id: Annotated[str, Field(description="Approval ID, apr_...", pattern=ID_PATTERN)],
        reason: ArchiveReason = None,
    ) -> Any:
        """Unarchive an approval: list it again."""
        return await gated_call(
            ctx.gate,
            READ,
            lambda: client.post(
                f"/approvals/{approval_id}/unarchive", json_body=archive_body(reason)
            ),
        )
