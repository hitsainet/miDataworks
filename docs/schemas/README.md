Shared contracts owned by miDataworks (ADR-017). This directory ships in the public mirror, so each
file's `$id` resolves.

| File | Contract | Consumers | Source and writer |
|---|---|---|---|
| `midataworks-dataset-version-v1.json` | `midataworks.dataset-version/v1`, the handoff manifest written beside every published or exported version (feature 008) | miWorkbench (034 FR-24–26), miForge (BRD-02 R-02.37); both vendor it byte-identical | generated from `backend/src/schemas/dataset_version.py` by `cd backend && python -m scripts.write_dataset_version_schema`, never edited by hand; pinned by `backend/tests/unit/contract/test_dataset_version_schema_sync.py` |
| `midataworks-rubric-v1.json` | `midataworks.rubric/v1`, a judge rubric as exported by `GET /api/v1/rubrics/{id}/export` (feature 005; published by feature 015, FR-015.18), with the optional `behaviour` key (D37) | miWorkbench's judge-prompt library import (miWorkbench 037 FR-15b vendors it byte-identical) | generated from `RubricExport` in `backend/src/schemas/labeling.py` by `cd backend && python -m scripts.write_rubric_schema`, never edited by hand; pinned by `backend/tests/unit/contract/test_rubric_schema_sync.py` |
| `hf-repo-id-cases.json` | the Hugging Face repository ID rule's shared test cases (feature 001) | the backend and frontend tests | hand-written |
| `midataworks-calibration-ref-cases.json` | accept and refuse cases for the calibration and J-Lens overlap keys 027 adds within `midataworks.dataset-version/v1` (ENH-018 FR-027.14): pre-027 and 027 `CalibrationRef` entries, `paired_rater`, the `CalibrationGate` shape, `JlensOverlap.method` | miWorkbench (027-DV-W) and miForge (027-DV-F) vendor it byte-identical beside the dataset-version schema and run every case through their own validator | hand-written; run against the generated schema by `backend/tests/unit/contract/test_calibration_ref_cases.py` |
| `rule-signal-cases-v1.json` | `midataworks.rule-signal-cases/v1`, the conformance vectors of the rule-signal library: validator cases by validator version, rule-kind cases (pattern dialect, proximity, lexical weights, composition, vetoes, renderings, refusals) and rule-set identity bytes (RFC 8785 canonical JSON, D38-4; feature 016, FR-016.6) | miWorkbench 040 and miServer 039 vendor it byte-identical and run it through their own evaluators | hand-written; formatted by `cd backend && python -m scripts.format_rule_signal_cases` (also writes the packaged copy `backend/src/schemas/data/`); pinned by `backend/tests/unit/contract/test_rule_signal_cases_file.py`, `test_rule_signal_coverage.py`, `test_rule_signal_conformance.py`, `test_rule_signal_cases_append_only.py`, `test_rule_signal_cases_vendored.py`, `test_rule_set_identity_other_language.py` (a JavaScript JCS recomputes every identity case from the file alone) and `backend/tests/unit/rules/test_public_values.py` (every string, D38-2) |
| `midataworks-rule-set-v1.json` | `midataworks.rule-set/v1`, a rule set (signals, expressions, outputs, vetoes, renderings, decoys, cases) with its semantics in prose, and `$defs.RuleSetListing` for `extensions["midataworks.rule-sets/v1"]` (feature 016, FR-016.10) | miWorkbench 040 and miServer 039 vendor it byte-identical | generated from `RuleSetDocument` in `backend/src/rules/rule_set.py` by `cd backend && python -m scripts.write_rule_set_schema`, never edited by hand; pinned by `backend/tests/unit/contract/test_rule_set_schema_sync.py` and `test_rule_signal_cases_vendored.py`. Since D53 (2026-11-08) a document may state `match` `{version: 1, any_of}`, its positive; consumers that validate against this schema refuse a document carrying it until they re-vendor, so miDataworks pushes first and no rule set with `match` is sent to them before they do |
| `midataworks-runner-v1.json` | `midataworks.runner/v1`, the isolated-runner contract (feature 018, FR-018.1): the WebAssembly guest bundle (CPython `wasm32-wasip1` custom-linked with a shim and pre-initialised by Wizer into a snapshot published by SHA-256), Table W (the host's own WASI surface), the guest request/reply grammar, the limits floor, the eight reasons, the hash rule and the `$defs.CodeRuleListing` manifest extension | miWorkbench 040 and miServer 039 vendor it byte-identical and implement their own host | generated from `backend/src/runner_contract/` by `cd backend && python -m scripts.write_runner_contract`, never edited by hand; pinned by `backend/tests/unit/contract/test_runner_contract_sync.py` and `test_runner_contract_vendored.py` |
| `runner-cases-v1.json` | `midataworks.runner-cases/v1`, the runner's conformance, hostile, hash, import and limit vectors (feature 018, FR-018.10): every host runs them through its own runner and must produce each count or reason exactly. The hostile escape-form vectors (reaching a socket, files, the environment, a process, the clock or the random source past the prelude; classes 1–4, 9) and the guest-source marker/forge vectors (17–19) were added on 2026-11-29 (018 19.1, operator CS-0.3), so `src/runner_contract/coverage.py` `PENDING_HOSTILE_CLASSES` is empty; `runner/tests/test_escape_vectors.py` runs them with planted sentinels | miWorkbench 040 and miServer 039 vendor it byte-identical and run it through their own hosts | hand-written; formatted by `cd backend && python -m scripts.format_runner_cases` (also writes the packaged copy); pinned by `backend/tests/unit/contract/test_runner_cases_file.py`, `test_runner_cases_append_only.py`, `test_runner_contract_vendored.py`, `backend/tests/unit/runner_contract/test_runner_coverage.py` and `test_runner_public_values.py`, and run through the real runner by `runner/tests/test_vectors.py` and `runner/tests/test_escape_vectors.py` |
| `midataworks-answers-v1.json` | `midataworks.answer-contract/v1`, every answer miDataworks serves: per route and 2xx status its JSON body schema (`required` means always sent; extra keys allowed), the routes with no JSON body (`excluded`, with media type and reason), the error envelope, the published documents the answers reference (`external`), coverage counts, a `revision` and a content digest (feature 023, BRD-MIDATAWORKS-SHAPES-001; miServer 044's layout) | miWorkbench (`backend/src/mcp_server/vendored/`) vendors it byte-identical since its 046-3 (`vendored` from 023-2: a missing copy fails); miAssist (`docs/schemas/`) since its 006-2 (`vendored` from 023-3) | generated from the live app's OpenAPI document by `backend/src/schemas/answers_contract.py` through `cd backend && python -m scripts.generate_output_schemas --write` (the writer refuses a breaking change, which needs `midataworks-answers-v2.json`), never edited by hand; pinned by `backend/tests/unit/contract/test_answers_contract_sync.py` and `test_answers_contract_coverage.py` |
| `mistudio-result-language-v1.json` | `mistudio.result-language/v1`, the suite's shared result language (the `approval` object, the `next_step` element, `unavailable`, `error_code`), NOT owned here: vendored byte-identical from its owner, the suite's front-door app (feature 022; ADR-028 as amended) | read by this repository's tests only (no runtime path); miDataworks emits `approval` and `next_steps` in its shape | copied with `cp` from the owner, never edited; pinned by `backend/tests/unit/contract/test_result_language_vendored.py` |
| `mistudio-mcp-client-approval-v1.json` | `mistudio.mcp-client-approval/v1` (ENH-015, suite BRD-SUITE-MCPAUTH-001): how an MCP client connects with one Approve click (the authorization server's routes, metadata, error answers, token format and the client-connection approval), NOT owned here: vendored byte-identical from the suite repository (source commit `471ab2e2`, revision 2) | this repository's tests; miWorkbench and miForge vendor the same file | copied with `cp` from the suite, never edited; pinned by `backend/tests/unit/contract/test_mcp_client_approval_contract.py` (committed form and digest, byte-identity, the source commit on the suite's `origin/main`) |
| `mistudio-mcp-client-approval-cases-v1.json` | `mistudio.mcp-client-approval-cases/v1`, the contract's 41 conformance cases, vendored as above | `backend/tests/unit/mcp_auth/test_conformance.py` runs every case against miDataworks' routes and stores | copied with `cp` from the suite; pinned by the same test |

**`GET /api/v1/versions/{id}/manifest` is `excluded` on purpose** (decision D4-R2, 2026-11-29): it serves the version's internal build manifest (`dw.version-manifest/v1`), not `midataworks.dataset-version/v1`; read the handoff manifest, typed with a `$ref` to that document, from `GET /api/v1/versions/{id}/handoff-manifest`.

**Weight-space programming (WSP) partitions and sensitivity in `midataworks.dataset-version/v1` (feature
021).** Two fields were added within v1, additively: a split's `wsp` and the top-level `sensitivity`.
Each is required in the writer's model (every manifest written since 021 states both, `null` when
unknown) and absent from the file's `required`, so a manifest written before 021 still validates.
Reading rules:

- `sensitivity` is `"sensitive"`, `"not_sensitive"` or `null`. **Absent and `null` mean the same:
  unknown, which a consumer treats as sensitive.** `extensions.sensitivity_basis` says how it was
  reached (`floor`, `declared`, `inputs`, `raised_by`); it is informational.
- **A manifest's `sensitivity` is a snapshot; the live value is authoritative.** A consumer MUST
  re-read `GET /api/v1/versions/{id}` (`sensitivity`) before it puts the version's data anywhere an
  external model may read it, and MUST read "unknown" when miDataworks cannot be reached. A source
  marked as recorded user traffic after a publish raises the live value; the stored manifest does
  not change (`sensitivity_published_below` lists such publishes). A sensitive version publishes
  and sends privately only.
- `content.splits[].wsp` is `null` for a split that is not a WSP partition, else `{role, set_kind,
  text_column, min_chars, length}`. The schema pairs the role with `held_out`: `wsp_heldout` ⇔
  `held_out: true`, `wsp_practice` ⇔ `held_out: false` (a split with `wsp: null` keeps either).
  A `wsp_heldout` partition is evaluated on, never fitted on: miDataworks refuses a build in which
  any of its rows (exact duplicates, by row key) appears in a split that is not `wsp_heldout`, in
  the version or a child, and refuses generated rows in it.
- **A2 (021 FR-021.34, FR-021.1 amended; 2026-12-13), additive within v1.** `wsp.role` gains three
  **protected** roles beside `wsp_heldout`: `wsp_validation` (miForge scores it during a run; the
  editor sees aggregates only), `wsp_calibration` (sets null thresholds only) and
  `wsp_hidden_regression` (read only by miForge's submission gate). Each implies `held_out: true` and
  carries every `wsp_heldout` refusal; an inherited protected split never changes role
  (`wsp_protected_role_changed`). A consumer that does not know a role MUST refuse it, never treat
  it as practice. `wsp.group_key` is `null` (the bootstrap resamples rows) or `{kind, column}`, kind
  one of `source`, `template`, `camera`, `location`, `sequence`: the unit miForge's paired
  bootstrap (FR-016.28) resamples by, recorded as `resample_unit: group:<kind>`; finalize refuses a
  build where the column is missing or empty on a row. A practice partition has no group key.
- `length` counts Unicode code points (what Python's `len` counts) of `text_column` over the rows
  that ship in this manifest's file; `min_chars` is a floor every row meets; a
  `long_untruncated` partition states a floor of at least 1. A version's own lengths are
  `version_length` on `GET /api/v1/versions/{id}/wsp-partitions`.
- **Three pushes.** Push 1 changed the file and no manifest; miWorkbench and miForge then
  re-vendored the file; push 3 began emitting both keys.

**Open extensions of `midataworks.dataset-version/v1` (feature 017).** A value-directed held-out
split carries its disjointness proof as `content.splits[].extensions.held_out_proof` (the record
`GET /api/v1/versions/{id}` returns as `splits[].proof`; recomputed from the published files by
`backend/scripts/check_held_out_proof.py`), and a manifest whose such split holds generated rows
carries the caveat `generated_held_out` (severity `note`, its `detail.splits` naming each split, its
columns, held-out values and counts). `extensions` is an open object, so the proof is a convention,
not a byte-pinned schema.

A behaviour version's manifest also carries, in its top-level `extensions` (feature 017):

- `extensions.behaviour_definition` — the definition the version was built against, as
  `GET /api/v1/versions/{id}` returns it in `behaviour_definition`: `key`, `definition_version`,
  `positive_meaning`, `verified` (true only when miWorkbench's behaviour catalogue served it), `source`
  (`catalogue` or `supplied`) and `read_at`. Left out for a version that is no behaviour build.
- `extensions.breakdown_columns` — the column names a consumer may group a breakdown by (the
  provenance columns, `pair_id`, `planned_*`, every `sq_*`, `deployed_truth`, `label_conflict` and
  its reason, and the fact columns the build's rule sets wrote), in the version's column order;
  every role's published split keeps them. Names only; the values are behaviour data.
- `extensions.evidence_spans` (ENH-006 G39) — each published column that holds a rule set's span output:
  `{column, text_column, unit: "code_points", rule_set: "<name>@<version>"}`. Per row the column holds the
  half-open offsets of the evidence in `text_column` (`[[start, end], ...]`, `[]` for none). Left out when
  the version has none, and for a rule set with a signal that reads the element (its offsets may index the
  element, not the text).

All three are conventions inside the open `extensions` object, like the proof: no byte pin.

**The vector is the truth (FR-016.9).** A case in `rule-signal-cases-v1.json` with an external
source outranks every implementation, miDataworks' included: when code disagrees with it, the code is
fixed. A gap a consumer finds lands here first, as a new case (cases are append-only per validator
version; a changed verdict is a new validator version); it is red in whichever app is wrong, and the
consumers then re-vendor. miDataworks pushes first, consumers follow in their own pushes.
