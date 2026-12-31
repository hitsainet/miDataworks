<!-- GENERATED FILE: DO NOT EDIT BY HAND.
Regenerate: cd backend && python -c "from src.mcp_server.contract import write_contract; write_contract()"
backend/tests/contract/test_mcp_contract_generated.py fails when this differs from the registry. -->

# miDataworks MCP contract

Every tool the miDataworks MCP server (feature 010) registers, its category, the backend route it
calls and, when an agent calls it, the approval it waits for. Derived from the live registry by
`backend/src/mcp_server/contract.py`.

Agents: call `dataworks_howto` first; it carries the workflow and the result shapes.

Every tool carries a title and two hints from one table (`backend/src/mcp_server/annotations.py`):
**read-only** (it changes nothing, starts no job or model call, files no approval, spends nothing),
or not; and **destructive** (it deletes, purges, clears or cancels, overwrites a secret, or changes
a setting that enables later deletion). A client may run a read-only tool without asking. The same
table, with each tool's REST calls, is published as `docs/mcp-annotations.json`.

Categories are switched by `MCP_TOOL_CATEGORIES`; all 14 are on by default. A category whose
owning feature has not served its routes yet registers no tools (ADR-027); the route ledger in
`backend/tests/support/mcp_ledger.py` lists each pending tool with its feature.

**254 tools in 14 categories.**

**254 of 254 tools publish an output schema** (typed; 0 generic) and answer `structuredContent`; no tool is generic. Each schema is generated from the answer contract `docs/schemas/midataworks-answers-v1.json`: the route's answers, the pending approval and `unavailable`.

**The answer contract** covers every operation: 294 typed (13 union bodies, 6 referencing a published document), 0 untyped, 6 excluded (no JSON body).

## `core` (12)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_health` | Health | `GET /api/health` |  | yes | no | yes | The backend's health: overall status and each dependency (PostgreSQL, Redis, the data volume, miServer, miWorkbench) with a reason when it is down. |
| `dataworks_howto` | How-to | none (served by the MCP server) |  | yes | no | yes | Guidance for agents: the workflow, the three result shapes (resource, pending approval, unavailable), the approval actions, jobs and secrets. |
| `dataworks_list_jobs` | List jobs | `GET /api/v1/jobs` |  | yes | no | yes | List jobs (imports, builds, publishes, exports) with state and progress, newest first. |
| `dataworks_job_status` | Job status | `GET /api/v1/jobs/{job_id}` |  | yes | no | yes | One job's state, progress, result reference and error. |
| `dataworks_cancel_job` | Cancel job | `POST /api/v1/jobs/{job_id}/cancel` |  | no | yes | yes | Request a cooperative stop of a running or queued job. |
| `dataworks_dismiss_job` | Dismiss job | `POST /api/v1/jobs/{job_id}/dismiss` |  | no | no | yes | Hide a failed or cancelled job from the failed-operations list. |
| `dataworks_dismiss_failed_jobs` | Dismiss failed jobs | `POST /api/v1/jobs/failed/dismiss-all` |  | no | no | yes | Hide every failed job from the failed-operations list in one call (optionally one kind, or those that failed before a time). |
| `dataworks_run_selftest` | Run selftest | `POST /api/v1/jobs/selftest` |  | no | no | yes | Start the job pipeline's self-test: a short synthetic job with no data, no GPU work and no paid call. |
| `dataworks_list_approvals` | List approvals | `GET /api/v1/approvals` |  | yes | no | yes | List approval requests: action, who asked, status, expiry, and the result once run. |
| `dataworks_get_approval_status` | Get approval status | `GET /api/v1/approvals/{approval_id}` |  | yes | no | yes | One approval: pending, executing, executed (with result_kind and result_id), failed (with error), rejected (with reason) or expired. |
| `dataworks_archive_approval` | Archive approval | `POST /api/v1/approvals/{approval_id}/archive` |  | no | no | yes | Archive a rejected or expired approval: hide it from the default list. |
| `dataworks_unarchive_approval` | Unarchive approval | `POST /api/v1/approvals/{approval_id}/unarchive` |  | no | no | yes | Unarchive an approval: list it again. |

## `datasets` (48)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_search_hf_datasets` | Search HF datasets | `POST /api/v1/sources/hf/search` |  | no | no | yes | Search the Hugging Face Hub for datasets: repository, licence, size category, downloads, gating and tasks for each, most downloaded first. |
| `dataworks_profile_source` | Profile source | `POST /api/v1/sources/{source_id}/profile` |  | yes | no | yes | Whole-split statistics of an imported source before building a version: rows, nulls per column, value shares of the columns named, text length distribution. |
| `dataworks_preview_hf_dataset` | Preview HF dataset | `POST /api/v1/sources/hf/preview` |  | no | no | yes | Preview an HF dataset before importing it: configurations, splits, columns, sample rows, licence and size. |
| `dataworks_import_hf_dataset` | Import HF dataset | `POST /api/v1/sources/hf` |  | no | no | yes | Import an HF dataset as a source. |
| `dataworks_upload_file` | Upload file | `GET /api/v1/sources/meta`<br>`POST /api/v1/sources/uploads` |  | no | no | yes | Upload one Parquet, JSONL or CSV file (at most the operator's upload limit, and 10 MiB over MCP) as a source. |
| `dataworks_get_upload_url` | Get upload URL | `POST /api/v1/sources/upload-url` |  | no | no | yes | A signed, single-use URL to upload one large file as a source, so its bytes never pass through MCP. |
| `dataworks_create_index_source` | Create index source | `POST /api/v1/sources/index` |  | no | no | yes | Make a source of N rows from nothing - one integer column, start..start+rows-1 - to drive a generator such as synth_identifier; no file upload. |
| `dataworks_list_sources` | List sources | `GET /api/v1/sources` |  | yes | no | yes | List imported sources with state, licence and size. |
| `dataworks_get_source` | Get source | `GET /api/v1/sources/{source_id}` |  | yes | no | yes | One source: origin, pinned revision, splits, columns, licence, annotations. |
| `dataworks_get_source_rows` | Get source rows | `GET /api/v1/sources/{source_id}/rows` |  | yes | no | yes | Read a page of a source's rows. |
| `dataworks_annotate_source` | Annotate source | `POST /api/v1/sources/{source_id}/annotations` | `source_annotate` | no | no | yes | Annotate a source's licence, terms or detection result. |
| `dataworks_delete_source` | Delete source | `DELETE /api/v1/sources/{source_id}` |  | no | yes | yes | Delete a source and its files. |
| `dataworks_get_source_meta` | Get source meta | `GET /api/v1/sources/meta` |  | yes | no | yes | Source limits and options: upload cap, large-import threshold, accepted formats. |
| `dataworks_get_dataset_meta` | Get dataset meta | `GET /api/v1/datasets/meta` |  | yes | no | yes | Dataset options: target types and their descriptions. |
| `dataworks_list_datasets` | List datasets | `GET /api/v1/datasets` |  | yes | no | yes | List datasets with their latest version. |
| `dataworks_create_dataset` | Create dataset | `POST /api/v1/datasets` |  | no | no | yes | Create an empty dataset. |
| `dataworks_get_dataset` | Get dataset | `GET /api/v1/datasets/{dataset_id}` |  | yes | no | yes | One dataset with its versions. |
| `dataworks_update_dataset` | Update dataset | `PATCH /api/v1/datasets/{dataset_id}` |  | no | no | yes | Change a dataset's description or target type. |
| `dataworks_archive_dataset` | Archive dataset | `POST /api/v1/datasets/{dataset_id}/archive` |  | no | no | yes | Archive a dataset: hide it and its versions from default lists and pickers. |
| `dataworks_unarchive_dataset` | Unarchive dataset | `POST /api/v1/datasets/{dataset_id}/unarchive` |  | no | no | yes | Unarchive a dataset: list it again. |
| `dataworks_build_version` | Build version | `POST /api/v1/versions` | `agent_label_rows` | no | no | yes | Build a new immutable version from a recipe revision and inputs. |
| `dataworks_plan_build` | Plan build | `POST /api/v1/versions/plan` |  | yes | no | yes | Dry run of dataworks_build_version; writes nothing. |
| `dataworks_list_versions` | List versions | `GET /api/v1/versions` |  | yes | no | yes | List versions. |
| `dataworks_get_version` | Get version | `GET /api/v1/versions/{version_id}` |  | yes | no | yes | One version: its dataset (id and name; numbers repeat across datasets), recipe hash, inputs, splits, row counts, state, and its sensitivity NOW (authoritative: re-read it before the data reaches an external model). |
| `dataworks_get_wsp_partitions` | Get WSP partitions | `GET /api/v1/versions/{version_id}/wsp-partitions` |  | yes | no | yes | A version's weight-space programming (WSP) partitions: practice sets a caller may fit on and held-out sets it may only evaluate on, each with its set kind, rows, text column, character floor and lengths, its bootstrap group key {kind, column} (null: rows are resampled one by one; the column is filled on every shipped row, one group id per row), and the version's sensitivity now. |
| `dataworks_get_build_manifest` | Get build manifest | `GET /api/v1/versions/{version_id}/manifest` |  | yes | no | yes | The version's internal build manifest (steps, operator versions, counts). |
| `dataworks_get_version_crosstab` | Get version crosstab | `GET /api/v1/versions/{version_id}/crosstab` |  | yes | no | yes | Row counts per split per combination of up to four columns, through DuckDB over every row: for reading a label against plan columns. |
| `dataworks_get_version_rows` | Get version rows | `GET /api/v1/versions/{version_id}/rows` |  | yes | no | yes | Read a page of a version's rows, optionally only the named columns. |
| `dataworks_get_split_download_url` | Get split download URL | `POST /api/v1/versions/{version_id}/splits/{split}/download-url` |  | yes | no | yes | A signed, expiring URL that downloads one whole split (optionally only some columns) with a plain HTTP GET, no token needed. |
| `dataworks_explain_row` | Explain row | `GET /api/v1/versions/{version_id}/rows/history` |  | yes | no | yes | A row's history through the build: which steps kept, changed or dropped it, and why. |
| `dataworks_get_drop_log` | Get drop log | `GET /api/v1/versions/{version_id}/drop-log` |  | yes | no | yes | Rows each step dropped, counted by reason. |
| `dataworks_list_row_events` | List row events | `GET /api/v1/versions/{version_id}/events` |  | yes | no | yes | List the version's row events (drops and changes) with filters. |
| `dataworks_get_lineage` | Get lineage | `GET /api/v1/versions/{version_id}/lineage` |  | yes | no | yes | The version's lineage: inputs back to sources, with recipe revisions. |
| `dataworks_compare_versions` | Compare versions | `GET /api/v1/versions/{version_id}/compare` |  | yes | no | yes | Compare two versions: rows added, removed and changed, and distribution shifts. |
| `dataworks_verify_rebuild` | Verify rebuild | `POST /api/v1/versions/{version_id}/verify-rebuild` |  | no | no | yes | Rebuild the version from its recipe and inputs and check the row keys match. |
| `dataworks_delete_version` | Delete version | `DELETE /api/v1/versions/{version_id}` | `version_delete` | no | yes | yes | Delete a version (it becomes a tombstone). |
| `dataworks_list_recipes` | List recipes | `GET /api/v1/recipes` |  | yes | no | yes | List recipes. |
| `dataworks_save_recipe` | Save recipe | `POST /api/v1/recipes` |  | no | no | yes | Create a recipe with its first revision. |
| `dataworks_resolve_behaviour` | Resolve behaviour | `GET /api/v1/behaviours/{behaviour_key}/resolve` |  | yes | no | yes | Read a behaviour's definition from miWorkbench's catalogue now (017): verified with its version, positive and negative meaning and target FPR; or "not in the catalogue"; or "not verified against a catalogue" when miWorkbench is absent or did not answer (then supply the definition yourself). |
| `dataworks_get_behaviour_status` | Get behaviour status | `GET /api/v1/behaviours/{behaviour_key}/status` |  | yes | no | yes | Where a behaviour's dataset stands (017): its objects found by their behaviour_key (rule sets, templates, recipes, runs, versions, label runs, review queues, sets, sends) with what each last said; the ordered journey, each step with the tool to call; the next missing step; and every approval the remaining steps may need. |
| `dataworks_get_clone_difference` | Get clone difference | `POST /api/v1/differences` |  | yes | no | yes | What a clone changed (017): every difference from a to b over the behaviour key and the body ({op, path, old, new}; JSON Pointers), so a clone made with substitutions reads back exactly those fields. |
| `dataworks_get_result_page` | Get result page | `GET /api/v1/results/{kind}/{id}` |  | yes | no | yes | One page of a large result table (017): a version's carrier census (kind census), a version's held-out proof values (proof), a label run's agreement by stratum (agreement; shaped by column, positive_value and by), each worst first; or a label run's scores by row key (labels). |
| `dataworks_get_result_download_url` | Get result download URL | `POST /api/v1/results/{kind}/{id}/download-url` |  | yes | no | yes | A signed, expiring link to a whole result table as JSON Lines (017): the rows every page of dataworks_get_result_page would give, in the same order. |
| `dataworks_get_recipe` | Get recipe | `GET /api/v1/recipes/{recipe_id}` |  | yes | no | yes | One recipe with its revisions and the canonical body of each. |
| `dataworks_revise_recipe` | Revise recipe | `POST /api/v1/recipes/{recipe_id}/revisions`<br>`POST /api/v1/recipes/{recipe_id}/revisions/lower-floor` |  | no | no | yes | Add a revision to a recipe. |
| `dataworks_clone_recipe` | Clone recipe | `POST /api/v1/recipes/{recipe_id}/clone` |  | no | no | yes | Copy a recipe (one revision) into a new recipe. |
| `dataworks_validate_recipe` | Validate recipe | `POST /api/v1/recipes/validate` |  | yes | no | yes | Check a recipe without saving: operators exist and are allowed, parameters are valid, the step order is legal and it has at most 64 steps (limits states every limit). |
| `dataworks_archive_recipe` | Archive recipe | `POST /api/v1/recipes/{recipe_id}/archive` |  | no | no | yes | Archive a recipe: hidden from lists, still readable, its versions unchanged. |

## `operators` (9)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_list_operators` | List operators | `GET /api/v1/operators` |  | yes | no | yes | List operators (the steps a recipe can use) with provider, kind and state. |
| `dataworks_list_operator_versions` | List operator versions | `GET /api/v1/operators/{name}` |  | yes | no | yes | The versions of one operator, one page with the total. |
| `dataworks_get_operator` | Get operator | `GET /api/v1/operators/{name}/{version}` |  | yes | no | yes | One operator version's manifest, including its parameter schema. |
| `dataworks_validate_operator_params` | Validate operator params | `POST /api/v1/operators/{name}/{version}/validate` |  | yes | no | yes | Check parameters against the operator's schema without running it. |
| `dataworks_preview_operator` | Preview operator | `POST /api/v1/operators/{name}/{version}/preview` |  | no | no | yes | Run an operator on a sample of a version, a step's output or a source, and show kept, changed and dropped rows. |
| `dataworks_get_operator_preview` | Get operator preview | `GET /api/v1/operators/previews/{preview_id}` |  | yes | no | yes | A preview's state and result: running, done with the result, or failed with the worker's own error (a Data Designer or Data-Juicer refusal is stored, not lost). |
| `dataworks_preview_threshold` | Preview threshold | `POST /api/v1/operators/{name}/{version}/statistics` |  | no | no | yes | The distribution of an operator's score on a sample, to choose a threshold. |
| `dataworks_get_allowlist` | Get allowlist | `GET /api/v1/operators/allowlist` |  | yes | no | yes | The operator allowlist (installed plug-in operators allowed to run). |
| `dataworks_plan_recipe_upgrade` | Plan recipe upgrade | `POST /api/v1/operators/upgrade-plan` |  | yes | no | yes | Which steps of a recipe have newer operator versions, and what changes. |

## `curation` (21)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_run_profile` | Run profile | `POST /api/v1/versions/{version_id}/profile` |  | no | no | yes | Profile a version: counts, nulls, lengths, duplicates, clusters; figures that cannot be computed say why. |
| `dataworks_run_version_check` | Run version check | `POST /api/v1/versions/{version_id}/checks` |  | no | no | yes | Run a check operator over EVERY row of a version, with no sample cap, and write nothing. |
| `dataworks_get_profile` | Get profile | `GET /api/v1/versions/{version_id}/profile` |  | yes | no | yes | The newest stored profile of a version (404 profile_not_run when none). |
| `dataworks_run_shortcut_audit` | Run shortcut audit | `POST /api/v1/versions/{version_id}/shortcut-audit` |  | no | no | yes | Run the shortcut audit: does any metadata column predict the label on held-out folds, above chance and a permuted-label control? Omit label_column to use the labeler's. |
| `dataworks_get_shortcut_audit` | Get shortcut audit | `GET /api/v1/versions/{version_id}/shortcut-audit` |  | yes | no | yes | The stored audit with its warnings evaluated against the level in force now. |
| `dataworks_get_shortcut_cells` | Get shortcut cells | `GET /api/v1/versions/{version_id}/shortcut-audit/cells` |  | yes | no | yes | Seeded sample rows of one (value x label) cell of the audit. |
| `dataworks_run_leakage_check` | Run leakage check | `POST /api/v1/versions/{version_id}/leakage` |  | no | no | yes | Find exact, near (MinHash) and group leakage across the version's splits, and with against_version_ids against other versions' splits. |
| `dataworks_get_leakage_report` | Get leakage report | `GET /api/v1/versions/{version_id}/leakage` |  | yes | no | yes | The newest stored leakage report: crossing pairs counted per split pair. |
| `dataworks_get_leakage_pairs` | Get leakage pairs | `GET /api/v1/versions/{version_id}/leakage/pairs` |  | yes | no | yes | One page of the leakage report's crossing pairs, with excerpts. |
| `dataworks_run_contamination_check` | Run contamination check | `POST /api/v1/versions/{version_id}/contamination` |  | no | no | yes | Measure word n-gram overlap with benchmarks: sources imported at pinned revisions, and/or versions pinned at their logical digest (at least one benchmark). |
| `dataworks_get_contamination` | Get contamination | `GET /api/v1/versions/{version_id}/contamination` |  | yes | no | yes | The newest stored contamination report. |
| `dataworks_validate_trl` | Validate TRL | `POST /api/v1/versions/{version_id}/trl-validation` |  | yes | no | yes | Check a version against the TRL trainer's column contract; rules that could not be evaluated are listed as not checked, never as passed. |
| `dataworks_get_warning_levels` | Get warning levels | `GET /api/v1/settings/shortcut-level` |  | yes | no | yes | The global shortcut warning level and its history. |
| `dataworks_request_warning_level` | Request warning level | `PUT /api/v1/datasets/{dataset_id}/shortcut-level` | `warning_level_write` | no | no | yes | Ask the operator to set a dataset's shortcut-audit warning level (P-09 as amended 2026-11-07). |
| `dataworks_request_warning_level_clear` | Request warning level clear | `DELETE /api/v1/datasets/{dataset_id}/shortcut-level` | `warning_level_write` | no | yes | yes | Ask the operator to clear a dataset's warning level, so it takes the global default again. |
| `dataworks_request_global_warning_level` | Request global warning level | `PUT /api/v1/settings/shortcut-level` | `warning_level_write` | no | no | yes | Ask the operator to set the global shortcut-audit warning level, which every dataset without its own takes. |
| `dataworks_get_dataset_warning_level` | Get dataset warning level | `GET /api/v1/datasets/{dataset_id}/shortcut-level` |  | yes | no | yes | A dataset's effective warning level, its source and its override history. |
| `dataworks_get_model_families` | Get model families | `GET /api/v1/settings/model-families` |  | yes | no | yes | The operator's model-family alias table (TD-027-1): the aliases in force, their history and, given model_id, a preview of the family key that id gives with and without them. |
| `dataworks_request_model_family_alias` | Request model family alias | `PUT /api/v1/settings/model-families/{key}` | `family_alias_write` | no | no | yes | Ask the operator to treat the family key `key` as the family `family` in every judge-independence decision (read a model's key with dataworks_get_model_families' model_id preview). |
| `dataworks_request_model_family_alias_clear` | Request model family alias clear | `DELETE /api/v1/settings/model-families/{key}` | `family_alias_write` | no | yes | yes | Ask the operator to clear the alias of the family key `key`, so it is its own family again; the history keeps the clear. |
| `dataworks_list_benchmarks` | List benchmarks | `GET /api/v1/curation/benchmarks` |  | yes | no | yes | The benchmark catalogue (T-14): pinned revisions and whether each is imported. |

## `settings` (7)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_get_settings` | Get settings | `GET /api/v1/settings` |  | yes | no | yes | Every setting an agent may read. |
| `dataworks_propose_endpoint_role` | Propose endpoint role | `GET /api/v1/endpoint-roles/{role}`<br>`PUT /api/v1/endpoint-roles/{role}` | `config_write` | no | no | yes | Propose a change to an endpoint role (its model, server, protocol, Use setting or price) for the operator to approve: files a config_write approval and returns {"approval_id", "status": "pending", "approval": {...}, "next_steps": [...]}; poll dataworks_get_approval_status. |
| `dataworks_get_environment` | Get environment | `GET /api/v1/settings/environment` |  | yes | no | yes | Every environment setting with the value in force, the environment's value, where the value comes from (env or override), when a change takes effect, and whether an agent may change it; plus the last 50 changes. |
| `dataworks_list_math_fix_reruns` | List math fix reruns | `GET /api/v1/math-fixes/reruns` |  | yes | no | yes | Every stored result computed before an ENH-018 math fix (calibration records, manifest calibration entries, aggregate label runs, same-family judge runs, leakage, contamination and J-Lens overlap reports, old operator versions, wording figures, detector agreement reports). |
| `dataworks_get_thresholds` | Get thresholds | `GET /api/v1/thresholds` |  | yes | no | yes | The threshold register: every gate constant with the value the code holds now, what it gates, and its source (a paper with arXiv id and page, an operator decision, derived, or to be measured by a named experiment). |
| `dataworks_set_environment` | Set environment | `PUT /api/v1/settings/{key}` | `config_write` | no | yes | yes | Change a runtime environment setting (group runtime, agent_writable true). |
| `dataworks_reset_environment` | Reset environment | `DELETE /api/v1/settings/{key}` | `config_write` | no | yes | yes | Return a runtime environment setting to its environment value (removes the override). |

## `labeling` (29)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_list_endpoint_roles` | List endpoint roles | `GET /api/v1/endpoint-roles` |  | yes | no | yes | The four endpoint roles (classifier, judge, generation, embeddings) with protocol, URL and model. |
| `dataworks_fetch_models` | Fetch models | `GET /api/v1/endpoint-roles/{role}/models` |  | yes | no | yes | List the models the role's server serves (OpenAI /v1/models, or TEI /info). |
| `dataworks_list_templates` | List templates | `GET /api/v1/decision-templates` |  | yes | no | yes | List decision templates (the prompt and answer tokens a classifier run uses). |
| `dataworks_save_template` | Save template | `POST /api/v1/decision-templates` |  | no | no | yes | Create a decision template. |
| `dataworks_get_template` | Get template | `GET /api/v1/decision-templates/{template_id}` |  | yes | no | yes | One decision template and its body. |
| `dataworks_clone_template` | Clone template | `POST /api/v1/decision-templates/{template_id}/clone` |  | no | no | yes | Copy a decision template as a new version, optionally with a changed body. |
| `dataworks_list_rubrics` | List rubrics | `GET /api/v1/rubrics` |  | yes | no | yes | List rubrics (what a judge run scores against), optionally only one behaviour's. |
| `dataworks_save_rubric` | Save rubric | `POST /api/v1/rubrics` |  | no | no | yes | Create a rubric. |
| `dataworks_set_rubric_behaviour` | Set rubric behaviour | `PATCH /api/v1/rubrics/{rubric_id}` |  | no | no | yes | Set or clear the behaviour key of a rubric no label run has used (frozen once used: clone it instead). |
| `dataworks_get_rubric` | Get rubric | `GET /api/v1/rubrics/{rubric_id}` |  | yes | no | yes | One rubric and its body. |
| `dataworks_clone_rubric` | Clone rubric | `POST /api/v1/rubrics/{rubric_id}/clone` |  | no | no | yes | Copy a rubric as a new version, optionally with a changed body or behaviour key. |
| `dataworks_test_endpoint_role` | Test endpoint role | `POST /api/v1/endpoint-roles/{role}/test` |  | no | no | yes | Send one test request to the role's endpoint and report what it can do (logprobs, allowed tokens, structured output). |
| `dataworks_request_endpoint_override` | Request endpoint override | `POST /api/v1/endpoint-overrides` | `external_endpoint_override` | no | no | yes | Ask the operator to let ONE refused run send rows of a version marked private_only or sensitive to an external endpoint (ENH-011 Q2b). |
| `dataworks_label_sample` | Label sample | `POST /api/v1/labeling/sample` |  | no | no | yes | Label a few rows now and show each verdict, to check a template or rubric before a run. |
| `dataworks_preview_band` | Preview band | `POST /api/v1/labeling/keep-share` |  | no | no | yes | Estimate the share of rows each threshold band would keep, on a sample. |
| `dataworks_get_keep_share` | Get keep share | `GET /api/v1/labeling/keep-share/{job_id}` |  | yes | no | yes | A keep-share preview's result: kept share per band, on its sample. |
| `dataworks_plan_label_run` | Plan label run | `GET /api/v1/label-runs/plan` |  | yes | no | yes | What a label run would do before starting it: rows to score, rows reused from cache, the agent rows already in the 24-hour window, whether it would wait for approval and which approvals its start files (approval_actions; one paid approval covers both), and (classifier and judge runs) its cost: paid or not, price per call, estimate, the per-run cap, the ceiling and what paid runs have spent. |
| `dataworks_start_label_run` | Start label run | `POST /api/v1/label-runs` | `agent_label_rows` | no | no | yes | Start a label run on a version. |
| `dataworks_list_miserver_probes` | List miServer probes | `GET /api/v1/labeling/probes` |  | yes | no | yes | The probes imported in miServer that a probe-verdict run can score with: what each was fitted on, its head architecture (null = miServer did not say: unknown), its bar and evidence rung, and whether it fits miServer's loaded model. |
| `dataworks_list_label_runs` | List label runs | `GET /api/v1/label-runs` |  | yes | no | yes | List label runs with state, counts and who started them. |
| `dataworks_archive_label_run` | Archive label run | `POST /api/v1/label-runs/{run_id}/archive` |  | no | no | yes | Archive a finished label run: hide it from default lists and pickers. |
| `dataworks_unarchive_label_run` | Unarchive label run | `POST /api/v1/label-runs/{run_id}/unarchive` |  | no | no | yes | Unarchive a label run: list it again. |
| `dataworks_get_label_run` | Get label run | `GET /api/v1/label-runs/{run_id}` |  | yes | no | yes | One label run: configuration, progress, counts per outcome, error, and what it spent (spent_usd: rows scored less rows reused x price; 0 when unpaid). |
| `dataworks_get_label_run_labels` | Get label run labels | `GET /api/v1/label-runs/{run_id}/labels` |  | yes | no | yes | A page of a run's labels: row key, verdict, probability and outcome. |
| `dataworks_get_label_run_agreement` | Get label run agreement | `GET /api/v1/label-runs/{run_id}/agreement` |  | yes | no | yes | Compare a label run with a label column its data already has (the run's target_column when none is named): confusion counts, agreement, each side's positive share, AUROC from the run's score, and a plain note. |
| `dataworks_review_disagreements` | Review disagreements | `POST /api/v1/label-runs/handoffs/{handoff_id}/review` |  | no | no | yes | Open label-review queues over exactly the rows where the hand-off's runs disagree with their compared column: at most 5,000 rows a queue, every stratum in the first, refused over REVIEW_MAX_QUEUES_PER_HANDOFF. |
| `dataworks_resume_label_run` | Resume label run | `POST /api/v1/label-runs/{run_id}/resume` | `paid_classifier_run` | no | no | yes | Resume a stopped or failed label run from its last chunk. |
| `dataworks_rederive_label_run` | Rederive label run | `POST /api/v1/label-runs/{run_id}/rederive` |  | no | no | yes | Re-derive a classifier run's labels from its stored probabilities with new thresholds. |
| `dataworks_aggregate_judges` | Aggregate judges | `POST /api/v1/label-runs/aggregate` |  | no | no | yes | Combine several judge runs on one version into one verdict per row (plurality with winning share, or Dawid-Skene). |

## `calibration` (11)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_import_calibration_set` | Import calibration set | `POST /api/v1/calibration-sets/import` |  | no | no | yes | Create a calibration set from an imported version's human-label column (FR-006.2 b). |
| `dataworks_build_calibration_set` | Build calibration set | `POST /api/v1/calibration-sets/from-review` |  | no | no | yes | Create a calibration set from a calibration-labeling queue. |
| `dataworks_list_calibration_sets` | List calibration sets | `GET /api/v1/calibration-sets` |  | yes | no | yes | Calibration sets with their counts, licence class and provenance. |
| `dataworks_get_calibration_set` | Get calibration set | `GET /api/v1/calibration-sets/{set_id}` |  | yes | no | yes | One calibration set. |
| `dataworks_get_calibration_label_agreement` | Get calibration label agreement | `POST /api/v1/calibration-sets/{calibration_set_id}/label-agreement` |  | yes | no | yes | Read-only: on the rows of a version a calibration set labelled, how often the human and a label column agree, overall and per stratum (lowest first), split by the column's yes and no rows, each with counts and a 95% Wilson interval; and how many labelled rows the version does not hold. |
| `dataworks_compute_calibration` | Compute calibration | `POST /api/v1/calibration-records` |  | no | no | yes | Start a calibration job: AUROC with its 95% CI, the held-out rater ceiling and the paired difference, pairs, reliability, checks, the ranking gate verdict (AUROC) and, for probability scores, the calibration gate (expected calibration error and kept-positive precision; a note, never a block). |
| `dataworks_list_calibration_records` | List calibration records | `GET /api/v1/calibration-records` |  | yes | no | yes | Calibration records, newest first, each with checks and its ranking gate verdict (AUROC). |
| `dataworks_get_calibration` | Get calibration | `GET /api/v1/calibration-records/{record_id}` |  | yes | no | yes | One calibration record: metrics with sample sizes, every check, the ranking gate verdict (AUROC) and its numbers; numbers.calibration_gate holds the calibration gate. |
| `dataworks_get_gate_verdict` | Get gate verdict | `GET /api/v1/calibration-status` |  | yes | no | yes | The latest ranking gate verdict (AUROC) for a labeler (passes, fails, invalid, insufficient), or none_recorded, with its calibration gate and small-class flag. |
| `dataworks_get_calibration_targets` | Get calibration targets | `GET /api/v1/calibration-targets` |  | yes | no | yes | The operator's gate target for a question and its history; none means the default (C3: CI lower bound 0.70 when no held-out rater ceiling exists). |
| `dataworks_set_calibration_target` | Set calibration target | `PUT /api/v1/calibration-targets` | `gate_target_write` | no | no | yes | Ask to change the gate target for a question. |

## `review` (10)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_preview_calibration_mapping` | Preview calibration mapping | `POST /api/v1/calibration-sets/preview` |  | yes | no | yes | What a calibration mapping yields on a version (counts, sorted-ratings warning, sample rows). |
| `dataworks_list_review_queues` | List review queues | `GET /api/v1/review-queues` |  | yes | no | yes | Review queues with kind, state, size, progress and creator. |
| `dataworks_create_review_queue` | Create review queue | `POST /api/v1/review-queues` |  | no | no | yes | Create a label-review or calibration-labeling queue with its sampled items. |
| `dataworks_get_review_queue` | Get review queue | `GET /api/v1/review-queues/{queue_id}` |  | yes | no | yes | One review queue with its progress. |
| `dataworks_close_review_queue` | Close review queue | `POST /api/v1/review-queues/{queue_id}/close` |  | no | no | yes | Close a review queue you created: it leaves the reviewer's list and takes no more decisions; its decisions are kept. |
| `dataworks_get_review_rows` | Get review rows | `GET /api/v1/review-queues/{queue_id}/items` |  | yes | no | yes | A page of a queue's items with row text and the latest decision. |
| `dataworks_review_decide` | Review decide | `POST /api/v1/review-items/{item_id}/decisions` |  | no | no | yes | Accept the model's label or flag the row for the operator. |
| `dataworks_get_review_decisions` | Get review decisions | `GET /api/v1/review-items/{item_id}/decisions` |  | yes | no | yes | An item's decision history, oldest first, with who decided and why. |
| `dataworks_draw_audit` | Draw audit | `POST /api/v1/versions/{version_id}/audit` |  | no | yes | yes | Draw a version's audit sample (supersedes one in progress). |
| `dataworks_get_audit_status` | Get audit status | `GET /api/v1/versions/{version_id}/audit` |  | yes | no | yes | A version's audit: none, in_progress or complete, with its result. |

## `generation` (21)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_list_generation_templates` | List generation templates | `GET /api/v1/generation-templates` |  | yes | no | yes | List generation templates (expand: seed row → new prompt; respond: prompt → answer). |
| `dataworks_save_generation_template` | Save generation template | `POST /api/v1/generation-templates` |  | no | no | yes | Create a generation template (version 1). |
| `dataworks_get_generation_template` | Get generation template | `GET /api/v1/generation-templates/{template_id}` |  | yes | no | yes | One generation template, its body, hash and placeholders. |
| `dataworks_clone_generation_template` | Clone generation template | `POST /api/v1/generation-templates/{template_id}/clone` |  | no | no | yes | Copy a generation template as the next version, optionally with a changed body or substitutions into it (JSON Pointers, in order). |
| `dataworks_plan_generation` | Plan generation | `POST /api/v1/generation-runs/plan` |  | yes | no | yes | Dry-run a generation run: held-out status, counts, identities and every refusal. |
| `dataworks_start_generation` | Start generation | `POST /api/v1/generation-runs` |  | no | no | yes | Start a generation run from a version with a held-out split: standard, or a carrier mode over a carrier plan (017; slot carriers holding the slot token zero or twice are dropped and counted). |
| `dataworks_start_steered_pairs` | Start steered pairs | `POST /api/v1/generation-runs` |  | no | no | yes | Start a steered-pair run: two settings differing on exactly ONE SAE feature, the same prompt and seed per pair; a pair is kept only when miServer reports both settings applied. |
| `dataworks_list_generation_runs` | List generation runs | `GET /api/v1/generation-runs` |  | yes | no | yes | List generation runs, newest first. |
| `dataworks_archive_generation_run` | Archive generation run | `POST /api/v1/generation-runs/{run_id}/archive` |  | no | no | yes | Archive a finished generation run: hide it from default lists and pickers. |
| `dataworks_unarchive_generation_run` | Unarchive generation run | `POST /api/v1/generation-runs/{run_id}/unarchive` |  | no | no | yes | Unarchive a generation run: list it again. |
| `dataworks_get_generation_run` | Get generation run | `GET /api/v1/generation-runs/{run_id}` |  | yes | no | yes | One generation run: state, counts by outcome, snapshots, identities, pinning, timing (queued, started, finished, durations), the behaviour it is for, its dataset and templates by name, and the candidate versions built from it. |
| `dataworks_get_generation_records` | Get generation records | `GET /api/v1/generation-runs/{run_id}/records` |  | yes | no | yes | A page of generation records: requested and reported steering, check, seed, reason, the text, and on a slot carrier whose token was repaired the copies as written (``slot_repaired_from``). |
| `dataworks_get_generation_breakdown` | Get generation breakdown | `GET /api/v1/generation-runs/{run_id}/breakdown` |  | yes | no | yes | A run's records counted by outcome (generated = kept, discarded, skipped, with each reason) per template and per value of one input column, with kept_share. |
| `dataworks_get_generation_pairs` | Get generation pairs | `GET /api/v1/generation-runs/{run_id}/pairs` |  | yes | no | yes | A page of the steered pairs a run kept (both sides matched). |
| `dataworks_resume_generation` | Resume generation | `POST /api/v1/generation-runs/{run_id}/resume` |  | no | no | yes | Resume a cancelled or failed run with a new job; committed chunks are kept. |
| `dataworks_preview_generation` | Preview generation | `POST /api/v1/generation-runs/preview` |  | no | no | yes | Generate for up to 5 prompts or seed rows now (no lease, refuse-load) and show each response with miServer's reported steering. |
| `dataworks_compare_steering_settings` | Compare steering settings | `POST /api/v1/steering-settings/compare` |  | yes | no | yes | Resolve two steering settings and report which SAE feature indices differ. |
| `dataworks_check_judge_independence` | Check judge independence | `POST /api/v1/generation-runs/independence-check` |  | yes | no | yes | Compare the judge's identity with the generator's (model, revision, steering hash). |
| `dataworks_build_generation_candidate` | Build generation candidate | `POST /api/v1/generation-runs/{run_id}/candidate-build` |  | no | no | yes | Build candidate version C = the input version plus every generated row (no model is called; the build binds the run). |
| `dataworks_get_diversity` | Get diversity | `GET /api/v1/versions/{version_id}/diversity` |  | yes | no | yes | The version's newest diversity report: figures, controls, verdict, method_version. |
| `dataworks_run_diversity_report` | Run diversity report | `POST /api/v1/versions/{version_id}/diversity` |  | no | no | yes | Start a diversity report against the version's reference (a falling verdict warns and refuses nothing). |

## `exports` (21)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_build_version_files` | Build version files | `POST /api/v1/versions/{version_id}/publish-builds` |  | no | no | yes | Build the files a publish uploads (Parquet, card, manifest) and their hashes. |
| `dataworks_get_publish_build` | Get publish build | `GET /api/v1/publish-builds/{build_id}` |  | yes | no | yes | A publish build's state, files and hashes. |
| `dataworks_run_publish_checks` | Run publish checks | `POST /api/v1/versions/{version_id}/publish-checks` |  | no | no | yes | Run the publish checks (licence, terms, personal data, size) for a build and target. |
| `dataworks_get_publish_checks` | Get publish checks | `GET /api/v1/publish-check-runs/{check_run_id}` |  | yes | no | yes | A publish-check run: each check green, amber or red, with the reason. |
| `dataworks_get_card_draft` | Get card draft | `GET /api/v1/versions/{version_id}/card-draft` |  | yes | no | yes | The dataset card a publish would push, generated from the version's provenance. |
| `dataworks_publish_version` | Publish version | `POST /api/v1/publishes` | `hub_push` | no | no | yes | Publish a version's build to the Hugging Face (HF) Hub; with miforge_set_kind, as a miForge set in a private repository (FR-008.68). |
| `dataworks_push_card` | Push card | `POST /api/v1/publishes/{publish_id}/card` | `hub_push` | no | no | yes | Push an updated dataset card to a published repository. |
| `dataworks_verify_hub_hashes` | Verify hub hashes | `POST /api/v1/publishes/{publish_id}/reverify` |  | no | no | yes | Re-read the published files from the Hub and compare their hashes with the build. |
| `dataworks_list_publishes` | List publishes | `GET /api/v1/publishes` |  | yes | no | yes | List publishes with state and `verified` (every file matched the Hub: true; any did not: false; not compared yet: null). |
| `dataworks_get_publish` | Get publish | `GET /api/v1/publishes/{publish_id}` |  | yes | no | yes | One publish: repository, commit, files with hashes and per-file `match`, and `verified` over them. |
| `dataworks_get_version_manifest` | Get version manifest | `GET /api/v1/publish-builds/{build_id}`<br>`GET /api/v1/versions/{version_id}/handoff-manifest`<br>`POST /api/v1/versions/{version_id}/publish-builds` |  | no | no | yes | The handoff manifest (midataworks.dataset-version/v1) that miWorkbench and miForge read. |
| `dataworks_export_trl` | Export TRL | `POST /api/v1/exports` |  | no | no | yes | Export a version as a TRL training set (local files). |
| `dataworks_export_miforge_set` | Export miForge set | `POST /api/v1/exports` |  | no | no | yes | Export a version as a miForge set (local files). |
| `dataworks_export_reward_bundle` | Export reward bundle | `POST /api/v1/exports` |  | no | no | yes | Export a reward bundle for TRL's GRPO trainer from a version (the prompt set it serves): reward.py (standard library), the rubric, a config naming the judge, a README and the manifest. |
| `dataworks_list_exports` | List exports | `GET /api/v1/exports` |  | yes | no | yes | List exports with state and files. |
| `dataworks_get_export` | Get export | `GET /api/v1/exports/{export_id}` |  | yes | no | yes | One export: target, state, files and manifest hash. |
| `dataworks_get_licence_table` | Get licence table | `GET /api/v1/licence-table` |  | yes | no | yes | The licence table: which licences permit a public push, private only, or forbid. |
| `dataworks_get_model_terms` | Get model terms | `GET /api/v1/model-terms/{model_id}` |  | yes | no | yes | A model's terms notes: whether training on its outputs is permitted. |
| `dataworks_save_config_version` | Save config version | `POST /api/v1/config-versions` |  | no | no | yes | Save a new numbered config version (a selector or grader for miForge sets). |
| `dataworks_list_config_versions` | List config versions | `GET /api/v1/config-versions` |  | yes | no | yes | List config versions, one page with the total. |
| `dataworks_get_config_version` | Get config version | `GET /api/v1/config-versions/{config_id}` |  | yes | no | yes | One config version and its body. |

## `detector_sets` (30)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_create_detector_set` | Create detector set | `POST /api/v1/detector-sets` |  | no | no | yes | Create a detector set: training rows, an in-distribution test, out-of-distribution evaluations and calibration negatives bound to version splits; or a training-only set that borrows a sibling's evaluation roles (borrows_from_set_id, for an A/B arm that differs only in training rows). |
| `dataworks_list_detector_sets` | List detector sets | `GET /api/v1/detector-sets` |  | yes | no | yes | Detector sets with their role summary, last send state and last result rung. |
| `dataworks_get_detector_set` | Get detector set | `GET /api/v1/detector-sets/{set_id}` |  | yes | no | yes | One detector set: roles, length profiles, sends. |
| `dataworks_update_detector_set` | Update detector set | `PATCH /api/v1/detector-sets/{set_id}` |  | no | no | yes | Change a set. |
| `dataworks_reread_behaviour_definition` | Reread behaviour definition | `POST /api/v1/detector-sets/{set_id}/behaviour-definition/reread` |  | no | no | yes | Re-read the set's behaviour definition from miWorkbench's catalogue now (ENH-006 G20): the set takes the current definition and its positive meaning; the one it replaces is kept in behaviour_definition.reread.replaced, with who asked. |
| `dataworks_archive_detector_set` | Archive detector set | `POST /api/v1/detector-sets/{set_id}/archive` |  | no | no | yes | Archive a set. |
| `dataworks_unarchive_detector_set` | Unarchive detector set | `POST /api/v1/detector-sets/{set_id}/unarchive` |  | no | no | yes | Bring an archived set back to the default list (ENH-014 D12). |
| `dataworks_check_detector_set` | Check detector set | `POST /api/v1/detector-sets/{set_id}/checks` |  | no | no | yes | Run checks D-1 to D-11 (green, note or refused, each with a reason and next step), and return the label values each mapping must cover and both length profiles (detail=full). |
| `dataworks_plan_leakage_repair` | Plan leakage repair | `POST /api/v1/detector-sets/{set_id}/leakage-repair/plan` |  | no | no | yes | The repair for a D-4 refusal (pairs crossing roles): for each role that gives rows up, how many it loses and a one-step drop_leakage_pairs recipe pinned to the leakage report D-4 read. |
| `dataworks_send_detector_set` | Send detector set | `GET /api/v1/publish-builds/{build_id}`<br>`POST /api/v1/detector-sets/{set_id}/send` | `hub_push` | no | no | yes | Send the set to miWorkbench: publish each version to the Hugging Face Hub, download it into miWorkbench and register every role. |
| `dataworks_send_detector_sets` | Send detector sets | `GET /api/v1/publish-builds/{build_id}`<br>`POST /api/v1/detector-sets/send` | `hub_push` | no | no | yes | Send several detector sets to miWorkbench under ONE approval (017): one send per set sharing a send_group_id; a version the sets share is published once. |
| `dataworks_list_detector_sends` | List detector sends | `GET /api/v1/detector-sends` |  | yes | no | yes | Detector sends of every set, or of one, newest first, one page with the total. |
| `dataworks_get_detector_send` | Get detector send | `GET /api/v1/detector-sends/{send_id}` |  | yes | no | yes | A send's steps (publish, download, register), its checks and notes, and the miWorkbench run-request skeleton once every role is registered. |
| `dataworks_resume_detector_send` | Resume detector send | `POST /api/v1/detector-sends/{send_id}/resume` |  | no | no | yes | Resume a failed or cancelled send; recorded steps are never repeated. |
| `dataworks_refresh_probe_results` | Refresh probe results | `POST /api/v1/detector-sets/{set_id}/results/refresh` |  | no | no | yes | Read miWorkbench's runs, probes and reports for the set into a new snapshot: per-set AUROC with its interval, the rung in miWorkbench's words, firing rates and caveats. |
| `dataworks_get_probe_results` | Get probe results | `GET /api/v1/detector-sets/{set_id}/results` |  | yes | no | yes | A stored results snapshot. |
| `dataworks_mark_reward_probe` | Mark reward probe | `POST /api/v1/reward-marks` |  | no | no | yes | Mark a miWorkbench probe as used as a training reward. |
| `dataworks_list_reward_marks` | List reward marks | `GET /api/v1/reward-marks` |  | yes | no | yes | The probes marked as a training reward, one page with the total. |
| `dataworks_create_reproduction_link` | Create reproduction link | `POST /api/v1/reproduction-links` | `gate_target_write` | no | no | yes | Link a version split to an evaluation miWorkbench already recorded for a probe, so the reproduction gate can run for an imported probe (FR-009.77 option (b)). |
| `dataworks_list_reproduction_links` | List reproduction links | `GET /api/v1/reproduction-links` |  | yes | no | yes | Reproduction links with their checks (content or counts only) and the runs that used them, one page with the total. |
| `dataworks_get_reproduction_link` | Get reproduction link | `GET /api/v1/reproduction-links/{link_id}` |  | yes | no | yes | One reproduction link: the miWorkbench figure, every check and the scoring forms. |
| `dataworks_delete_reproduction_link` | Delete reproduction link | `DELETE /api/v1/reproduction-links/{link_id}` |  | no | yes | yes | Delete a reproduction link no label run has used (a used link is evidence and is refused, link_in_use). |
| `dataworks_create_agreement_report` | Create agreement report | `POST /api/v1/agreement-reports` |  | no | no | yes | Compare a probe-verdict run with a judge run on the same rows: two AUROCs with intervals, agreement and kappa. |
| `dataworks_get_agreement_report` | Get agreement report | `GET /api/v1/agreement-reports/{report_id}` |  | yes | no | yes | One agreement report. |
| `dataworks_plan_minimal_pairs` | Plan minimal pairs | `POST /api/v1/minimal-pair-chains/plan` |  | yes | no | yes | Dry run of a minimal-pair chain: every refusal (held-out seeds, a judge that is the generator, no judge, an unknown verdict), the generation plan and the judge. |
| `dataworks_start_minimal_pairs` | Start minimal pairs | `POST /api/v1/minimal-pair-chains` |  | no | no | yes | Start a minimal-pair chain: a generation run edits each seed, a build keeps the pairs, a judge run with the pinned rubric labels them, and a build keeps only verified flips with a pair_id. |
| `dataworks_list_minimal_pair_chains` | List minimal pair chains | `GET /api/v1/minimal-pair-chains` |  | yes | no | yes | Minimal-pair chains, newest first, each with its stages. |
| `dataworks_get_minimal_pair_chain` | Get minimal pair chain | `GET /api/v1/minimal-pair-chains/{chain_id}` |  | yes | no | yes | One chain: its state, the stage it stands at (or failed at, and why), each stage's run, job and version ID, and the counts of verified and unverified pairs. |
| `dataworks_resume_minimal_pair_chain` | Resume minimal pair chain | `POST /api/v1/minimal-pair-chains/{chain_id}/resume` |  | no | no | yes | Resume a failed or cancelled chain at the stage that stopped. |
| `dataworks_cancel_minimal_pair_chain` | Cancel minimal pair chain | `POST /api/v1/minimal-pair-chains/{chain_id}/cancel` |  | no | yes | yes | Cancel a running chain and the stage that is live. |

## `rule_signals` (13)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_list_validators` | List validators | `GET /api/v1/validators` |  | yes | no | yes | List the validator library: every registered validator version with its reasons, outputs, parameters, superseded_by and how many conformance cases it has. |
| `dataworks_get_validator` | Get validator | `GET /api/v1/validators/{validator_id}/versions/{version}` |  | yes | no | yes | One validator version: its declaration and its cases from rule-signal-cases-v1.json. |
| `dataworks_save_rule_set` | Save rule set | `POST /api/v1/rule-sets` |  | no | no | yes | Save a rule set. |
| `dataworks_validate_rule_set` | Validate rule set | `POST /api/v1/rule-sets/validate` |  | yes | no | yes | Check a rule set without saving: every problem and every failing case, each with the expected and actual outputs, every signal's verdict and the step that decided. |
| `dataworks_preview_rule_set` | Preview rule set | `POST /api/v1/rule-sets/preview` |  | yes | no | yes | Run a rule set on one text: per signal whether it fired, its spans (in characters, i.e. |
| `dataworks_list_rule_sets` | List rule sets | `GET /api/v1/rule-sets` |  | yes | no | yes | List rule sets, one row per name with its latest version, sha256, behaviour key, counts and last validation; archived ones only with include_archived. |
| `dataworks_get_rule_set` | Get rule set | `GET /api/v1/rule-sets/{name}` |  | yes | no | yes | One rule-set version (default the latest): the document, its sha256 (the pin a recipe step uses), its cases, last validation, superseded_by and every build that used it. |
| `dataworks_clone_rule_set` | Clone rule set | `POST /api/v1/rule-sets/{name}/clone` |  | no | no | yes | Copy a rule-set version to another name and behaviour key, applying substitutions (JSON Pointer -> value) to signals and cases. |
| `dataworks_get_rule_set_difference` | Get rule set difference | `GET /api/v1/rule-sets/difference` |  | yes | no | yes | The structured difference between two rule-set versions: each changed path (a JSON Pointer) with its old and new value; signals and cases are matched by id. |
| `dataworks_archive_rule_set` | Archive rule set | `POST /api/v1/rule-sets/{name}/archive` |  | no | no | yes | Archive a rule set: hide it (every version) from lists. |
| `dataworks_unarchive_rule_set` | Unarchive rule set | `POST /api/v1/rule-sets/{name}/unarchive` |  | no | no | yes | Unarchive a rule set: list it again. |
| `dataworks_derive_rule_set` | Derive rule set | `POST /api/v1/rule-derivations` |  | no | no | yes | Derive a draft rule set from a labelled version (a job; poll dataworks_job_status, then read dataworks_get_rule_derivation). |
| `dataworks_get_rule_derivation` | Get rule derivation | `GET /api/v1/rule-derivations/{derivation_id}` |  | yes | no | yes | A rule derivation: its state (measured, low coverage, not measured), held-out precision, recall and coverage per literal and for the draft, the draft document with its provenance, and how many source rows contain each literal. |

## `code_rules` (7)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_get_runner_contract` | Get runner contract | `GET /api/v1/runner/contract` |  | yes | no | yes | The code-rule runner contract as this deployment serves it: language level, the modules a rule may import, the limits floor and the limits in force, the count cap, the reasons a call can end with, the diagnostic length, the dry-run rate and text limit, the caps, and whether code rules are switched on. |
| `dataworks_test_code_rule` | Test code rule | `POST /api/v1/code-rules/test` |  | yes | no | yes | Dry-run a code rule in the isolated runner: its cases and your texts, per function a count or a reason, and - for a function that raised on your own text - the exception type, line and a short message. |
| `dataworks_save_code_rule` | Save code rule | `POST /api/v1/code-rules` | `code_rule_save` | no | no | yes | Save a code rule as version n+1 of its name. |
| `dataworks_list_code_rules` | List code rules | `GET /api/v1/code-rules` |  | yes | no | yes | List code rules, one row per name: latest version, hash, behaviour key, approval state, functions and last case result; archived ones only with include_archived. |
| `dataworks_get_code_rule` | Get code rule | `GET /api/v1/code-rules/{name}/versions/{version}` |  | yes | no | yes | One code-rule version: the document, its hash, its cases, the approval state and history, the contract status (failing under a newer contract minor?) and superseded_by. |
| `dataworks_archive_code_rule` | Archive code rule | `POST /api/v1/code-rules/{name}/archive` |  | no | no | yes | Archive a code rule: hide it (every version) from lists. |
| `dataworks_unarchive_code_rule` | Unarchive code rule | `POST /api/v1/code-rules/{name}/unarchive` |  | no | no | yes | Unarchive a code rule: list it again. |

## `jlens` (15)

| Tool | Title | Calls | Waits for | Read-only | Destructive | Output schema | What it does |
|---|---|---|---|---|---|---|---|
| `dataworks_run_jlens_overlap` | Run jlens overlap | `POST /api/v1/jlens/overlap` |  | no | no | yes | Run the fitting/evaluation overlap check: exact and near duplicates (a leakage check of the fitting version against the evaluation versions) and containment (each evaluation version's contamination against the fitting version, N adapted to each row's length). |
| `dataworks_get_jlens_overlap` | Get jlens overlap | `GET /api/v1/jlens/overlap` |  | yes | no | yes | The overlap block of a fitting version: ``checked`` with exact, near, containment and unmeasured counts, or ``not_checked`` when a report is missing or its pinned rows moved. |
| `dataworks_list_jlens_sets` | List jlens sets | `GET /api/v1/jlens/sets` |  | yes | no | yes | The J-Lens sets on the shelf (versions whose splits carry a J-Lens mark), newest first, one page with the total. |
| `dataworks_get_jlens_set` | Get jlens set | `GET /api/v1/jlens/sets/{version_id}` |  | yes | no | yes | One J-Lens set: its mark per split, the overlap state, the caveats a publish would carry now, its latest publish, and the decontaminate steps that would remove an overlap. |
| `dataworks_send_fit_corpus` | Send fit corpus | `POST /api/v1/jlens/sets/{version_id}/send` |  | no | no | yes | Ask miWorkbench to download a published, non-sensitive fitting corpus at its publish commit. |
| `dataworks_plan_fit_corpus` | Plan fit corpus | `POST /api/v1/jlens/fit-corpus/plan` |  | yes | no | yes | Dry run of a J-Lens fitting corpus from the model's built-in recipe: the character band and where it came from (the recipe's fit default, miWorkbench's measurement, or your entry), the rows inside it against the 100-row floor, and every refusal a build would meet (``buildable``). |
| `dataworks_build_fit_corpus` | Build fit corpus | `POST /api/v1/jlens/fit-corpus` |  | no | no | yes | Build a J-Lens fitting corpus: saves the model's built-in recipe with these parameters and its band (the same parameters give the same recipe and, built again, the same version), then starts the build (202 with the job; 200 with the version an identical request built). |
| `dataworks_run_jlens_token_check` | Run jlens token check | `POST /api/v1/jlens/sets/{version_id}/token-check` |  | no | no | yes | Check that a minimal-pairs set's concept and answer strings (or a control vocabulary's strings) are single tokens of the set's model: one miWorkbench call per 32 strings, stored as a report the set's mark carries. |
| `dataworks_get_jlens_token_check` | Get jlens token check | `GET /api/v1/jlens/sets/{version_id}/token-check` |  | yes | no | yes | The newest stored token check of a set: per string, single token or not, and its id. |
| `dataworks_build_watchlist_calibration_set` | Build watchlist calibration set | `POST /api/v1/jlens/watchlist-calibration-sets` |  | no | no | yes | Build a watchlist calibration set from a labelled version (``label``, ``source_kind``, ``label_origin``): splits threshold_fit, held_out (every row human-labelled) and the real-usage splits. |
| `dataworks_build_control_vocabulary` | Build control vocabulary | `POST /api/v1/jlens/control-vocabularies` |  | no | no | yes | Build a control vocabulary (one split ``control``) from exactly one of a typed list, an uploaded source or a watchlist document. |
| `dataworks_import_annotation_features` | Import annotation features | `POST /api/v1/jlens/annotation-features` |  | no | no | yes | Build an annotation features set (one split ``features``) from uploaded ``rows`` (works without miWorkbench) or by pulling ``sae_id`` from miWorkbench, paged to its total. |
| `dataworks_start_annotation_judging` | Start annotation judging | `POST /api/v1/jlens/annotation-runs` |  | no | no | yes | Bind two or more completed judge label runs over one features version (start them with dataworks_start_label_run, passing subject_model and the import's ``rubric_ids.label_agreement``) and aggregate them. |
| `dataworks_create_annotation_queues` | Create annotation queues | `POST /api/v1/jlens/annotation-queues` |  | no | no | yes | Create four review queues over an annotation labels set in one call: judges disagree, lexical disagree, stratified by workspace class, and a gold queue. |
| `dataworks_build_annotation_labels` | Build annotation labels | `POST /api/v1/jlens/annotation-labels` |  | no | no | yes | Build the annotation labels set (one split ``labels``): each judge's verdict, the aggregate (else the majority), the reviewed label and the four gate columns. |

## Reaching the server, and what every answer looks like

- **Address.** The streamable-HTTP endpoint is `/mcp` on the MCP server; off the cluster it is
  the HTTPS host your Ingress publishes for it (`k8s/base/mcp.yaml`). Every request needs `Authorization: Bearer <token>`; one
  without it, or with a wrong one, is `401` (only `/health` is open).
- **One block per answer.** Every tool answers with exactly one content block. A list is one JSON
  array, and an empty result is the block `[]`, never zero blocks.
- **Whole splits** do not pass through MCP: `dataworks_get_split_download_url` returns a signed,
  expiring URL to fetch with a plain GET.
- **Large files** do not pass through MCP either: `dataworks_get_upload_url` returns a signed,
  single-use URL to send one file to with ONE `curl -T <file> '<url>'` (an HTTP PUT) to the
  miDataworks LAN host only, and only with a URL miDataworks has just issued (operator decision
  2026-11-25). No approval; issuing is recorded.
- **Before a build:** `dataworks_search_hf_datasets`, `dataworks_profile_source` (whole-split
  statistics of an imported source) and `dataworks_plan_build` (validity, labelling-window count and
  approval, cell-balancer caps). None writes anything.
- **Data Designer steps:** see `dataworks_howto("data_designer")`. Validation names the Data
  Designer rule that fails; a failed preview reads `status: failed` with Data Designer's message.
- **Detector sets:** a D-4 refusal names `dataworks_plan_leakage_repair`; `dataworks_send_detector_set`
  waits for the publish builds it starts before filing the approval.

## REST contract for proxies

What miWorkbench's `dataworks_*` proxy (miWorkbench 034 FR-5 to FR-14) and any other caller rely on
(010 FTDD section 5.6). Additive changes only; checked by
`backend/tests/contract/test_miworkbench_proxy_paths_are_served.py`.

| Item | Value |
|---|---|
| Base | Backend under `/api/`, REST under `/api/v1` |
| Health | `GET /api/health`: 200 while the API is up, body `{"status", "dependencies": {name: {"ok", "reason"}}}`; any 2xx is available |
| Success | Plain JSON resources |
| Error | `{"error": {"code", "message", "details"}}` |
| Header | `X-Dataworks-Agent: agent:<name>` (lower case, digits, hyphens; at most 48 characters after `agent:`). This server sends `agent:dataworks-mcp`; miWorkbench's proxy sends `agent:mistudio-mcp`. A malformed or empty header is refused with `400 INVALID_AGENT_IDENTITY` |
| Pending | `202` with `{"approval_id", "status": "pending", "action", "request_digest", "expires_at", "hint"}` |
| Status | `GET /api/v1/approvals/{id}`: `pending`, `executing`, `executed` (with `result_kind`, `result_id`), `failed` (with `error`), `rejected` (with `reason`), `expired` |
| Refusals | An agent approve or reject is `403 AGENT_CANNOT_DECIDE` |
| Gate condition | Every operation carrying `x-approval-action` in the OpenAPI document also carries `x-approval-when` (022): `always` (every agent call waits), `field:body.access_token` (waits when that field is sent), or `state:<name>` (waits on stored state the caller cannot see). Read it from the live document; never copy it |
| Approval actions | `hub_push`, `agent_label_rows`, `version_delete`, `millm_model_load`, `secret_write`, `source_annotate`, `gate_target_write`, `config_write`, `paid_classifier_run` (017: any agent run, start or resume, on a paid classifier endpoint, whatever its size) |
| Counting | The 5,000-row agent labelling window is counted in REST only, per version, never from a caller's number |
| Digest | An approval binds to the exact stored request; a changed request needs a new approval. A send is one approval for the whole send (P-06) |
| Expiry | A pending approval expires after 24 hours |
| OpenAPI | `GET /api/v1/openapi.json` |

### Review queues for applications (miForge, R-03.41; suite tracker 4.1)

The external-queue lifecycle an application codes against. The application identifies itself with
`X-Dataworks-Agent` (miForge sends `agent:miforge`); the queue's `origin_app` is that name.

| Step | Route | Success | Refusals |
|---|---|---|---|
| Create | `POST /api/v1/review-queues` `{"kind": "external", "question", "label_set", "external_ref"?}` | `201` queue, `state: "open"` | `400 ORIGIN_APP_REQUIRED` without the header |
| Post candidates | `POST /api/v1/review-queues/{id}/candidates` `{"candidates": [...]}` (at most 500) | `201 {"items": [{"external_id", "item_id", "created"}]}`; a repeated `external_id` returns its item | `403 ORIGIN_APP_MISMATCH`, `409 QUEUE_CLOSED`, `413 PAYLOAD_TOO_LARGE`, `422 QUEUE_KIND_INVALID` |
| Read back | `GET /api/v1/review-queues/{id}/decisions?external_ids=…&since=…` (no header needed) | `200 {"items": [...]}` with stable decision IDs | `404 QUEUE_NOT_FOUND` |
| Close | `POST /api/v1/review-queues/{id}/close`, body `{}` or `{"reason": "..."}` (at most 2,000 characters) | `200` the queue with `state: "closed"`, `closed_at`, `closed_by`, `closed_by_origin`, `close_reason`. **Idempotent:** closing a closed queue answers `200` with the first close unchanged | `404 QUEUE_NOT_FOUND`; `403 QUEUE_NOT_YOURS` when an agent closes a queue it did not create; `409 AUDIT_IN_PROGRESS` for an audit queue whose audit is running |

A closed queue keeps its items and decisions (read-back still answers), takes no decisions
(`409 QUEUE_CLOSED`) and no candidates, and is left out of the reviewer's list, which asks for
`GET /api/v1/review-queues?state=open`. Without `state` the list returns every queue. There is no
reopen and no delete: close a queue when its work is done and create a new one for new work.
