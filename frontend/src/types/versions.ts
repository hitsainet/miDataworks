// Feature 002's wire types (FTDD 002 section 5). Mirrors backend/src/schemas/{datasets,versions}.py.
import type { Census, HeldOutProof, RecordedDefinition } from '@/components/behaviour/Behaviour017';

import type { ArchiveFields } from './archive';

export interface DatasetsMeta {
  target_types: string[];
  default_content_columns: Record<string, string[]>;
  event_kinds: string[];
  version_states: string[];
  input_kinds: string[];
  column_roles: string[];
  rowkey_schemes: string[];
  default_rowkey_scheme: string;
  binding_kinds: string[];
  guided_steps: string[];
}

export interface DatasetSummary extends ArchiveFields {
  id: string;
  name: string;
  target_type: string;
  description: string | null;
  head_number: number | null;
  head_version_id: string | null;
  parent_version_id: string | null;
  versions: number;
  rows: number | null;
  bytes: number | null;
  warnings_count: number;
  state: string;
  created_by: string;
  created_at: string;
}

export interface VersionSummary {
  id: string;
  dataset_id: string;
  dataset_name: string;
  target_type: string;
  number: number;
  state: string;
  is_head: boolean;
  /** FU-7a gap (k): a later version built from this one or rebuilding it; null for a sibling. */
  superseded_by: number | null;
  /** The dataset's head version number. */
  head_number?: number | null;
  parent_version_id: string | null;
  total_rows: number;
  total_bytes: number;
  warnings_count: number;
  recipe_hash: string;
  seed: number;
  created_by: string;
  created_at: string;
}

export interface Dataset extends DatasetSummary {
  version_list: VersionSummary[];
}

/** 021 FR-021.25: a split's weight-space programming (WSP) mark, as the version stores it. */
export interface WspMark {
  role:
    | 'wsp_practice'
    | 'wsp_heldout'
    | 'wsp_validation'
    | 'wsp_calibration'
    | 'wsp_hidden_regression';
  set_kind: string;
  text_column: string;
  min_chars: number;
  /** Measured over the version's file at build time (a manifest's `length` is the shipped one). */
  version_length: { unit: 'characters'; min: number; max: number; median: number };
  /** A2 (D31): the bootstrap's group unit and column; absent or null resamples rows. */
  group_key?: { kind: string; column: string } | null;
}

export type Sensitivity = 'sensitive' | 'not_sensitive';

export interface SensitivityBasis {
  floor?: Sensitivity | null;
  declared?: Sensitivity | null;
  raised_by?: Array<{ kind: string; source_id: string }>;
  inputs?: Array<Record<string, unknown>>;
}

export interface SplitInfo {
  name: string;
  held_out: boolean;
  /** 021 FR-021.25: null when the split is not a WSP partition. */
  wsp?: WspMark | null;
  /** 017 FR-017.2: a value-directed held-out split's disjointness proof. */
  proof?: HeldOutProof | null;
  rows: number;
  bytes: number;
  file_sha256: string;
  logical_digest: string;
  path: string;
}

export interface ReasonCount {
  kind: string;
  reason_code: string;
  count: number;
  example: string | null;
}

export interface DropStep {
  step_index: number;
  operator: string;
  operator_version: string;
  reused: boolean;
  rows_in: number;
  rows_out: number;
  dropped: number;
  changed: number;
  added: number;
  split_assigned: number;
  reasons: ReasonCount[];
}

export interface VersionWarning {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface Version extends Omit<VersionSummary, 'warnings_count'> {
  request_digest: string;
  inputs: Array<Record<string, unknown>>;
  recipe_revision_id: string;
  recipe_id: string | null;
  bindings: Array<{ kind: string; id: string }>;
  rowkey_scheme: string;
  column_roles: Record<string, string>;
  splits: SplitInfo[];
  held_out_origin_version_id: string | null;
  warnings: VersionWarning[];
  drop_summary: DropStep[];
  manifest_sha256: string;
  build_job_id: string;
  created_by_origin: string;
  deleted_by?: string | null;
  deleted_at?: string | null;
  delete_reason?: string | null;
  /** 017 FR-017.11, FR-017.17: what a behaviour build recorded; absent on other versions. */
  behaviour_definition?: RecordedDefinition | null;
  behaviour_census?: Census | null;
  /** 021 FR-021.20, FR-021.24: the value NOW; null = not declared (read as sensitive). */
  sensitivity?: Sensitivity | null;
  sensitivity_basis?: SensitivityBasis | null;
  sensitivity_published_below?: string[];
  /** ENH-011 DW-2: private_only = never sent to an external endpoint without the operator's
   * one-run override, never published publicly; null = no floor. */
  visibility_floor?: 'private_only' | null;
}

/** ENH-014 FR-PW2.27: POST /versions/{id}/splits/{split}/download-url (SplitDownloadUrl). */
export interface SplitDownloadUrl {
  url: string;
  /** Relative to this origin: what the UI opens (url may be absolute only when PUBLIC_API_URL is set). */
  path: string;
  absolute: boolean;
  expires_at: number;
  version_id: string;
  split: string;
  rows: number;
  columns: string[] | null;
  format: 'parquet' | 'jsonl';
  served: 'version_file' | 'published_file' | 'projection';
  sha256: string | null;
}

/** ENH-014 FR-PW2.28: POST /results/{kind}/{id}/download-url (ResultDownloadAnswer). */
export interface ResultDownloadUrl {
  url: string;
  /** Relative to this origin: what the UI opens. */
  path: string;
  absolute: boolean;
  expires_at: number;
  kind: 'census' | 'agreement' | 'proof' | 'labels';
  id: string;
  options: Record<string, unknown>;
  rows: number;
  format: string;
  note: string | null;
}

export interface BuildAccepted {
  job_id: string;
  existing_job: boolean;
  seed: number;
  request_digest: string;
}

export type InputRef = { kind: 'source'; source_id: string } | { kind: 'version'; version_id: string };

export interface BuildRequest {
  dataset_id: string;
  inputs: InputRef[];
  seed?: number | null;
  bindings?: Array<{ kind: string; id: string }>;
  column_roles?: Record<string, 'content' | 'metadata'>;
}

export interface RowPage {
  items: Array<Record<string, unknown>>;
  total: number;
  page: number;
  limit: number;
  columns: string[];
}

export interface TrailEntry {
  version_id: string;
  version_number: number;
  step_index: number;
  operator: string | null;
  operator_version: string | null;
  kind: string;
  from_key: string;
  to_key: string | null;
  reason_code: string;
  reason: string;
  statistic_name: string | null;
  statistic_value: number | null;
  statistic_text: string | null;
  threshold: Record<string, unknown> | null;
}

export interface RowHistory {
  row_key: string;
  status: 'present' | 'dropped' | 'not_found';
  present_in: Array<{ version_id: string; split: string; occurrence: number }>;
  dropped_at: TrailEntry | null;
  trail: TrailEntry[];
  origin: { source_id?: string; source_locator?: string; generated?: boolean; parent_keys?: string[] } | null;
  searched: string[];
  version_deleted: boolean;
}

export interface Lineage {
  version_id: string;
  inputs: Array<Record<string, unknown>>;
  parent_version_id: string | null;
  children: Array<{ version_id: string; number: number; state: string }>;
  steps: Array<{
    index: number;
    execution_id: string;
    kind: string;
    operator: string | null;
    operator_version: string | null;
    identity: string;
    reused: boolean;
    step_seed: number | null;
    rows_in: number | null;
  }>;
  held_out_origin_version_id: string | null;
  recipe_hash: string;
  recipe_revision_id: string;
  seed: number;
  rowkey_scheme: string;
  splits: SplitInfo[];
  /** 004 FR-004.56: label-balancer steps in this version and its ancestors, with the warning. */
  label_balancing?: LabelBalancingStep[];
}

export interface LabelBalancingStep {
  version_id: string;
  version_number: number;
  inherited: boolean;
  step_index: number;
  operator_version: string | null;
  label_column: string;
  rows_dropped: number | null;
  warning: { code: string; message: string };
}

export interface Histogram {
  column: string;
  kind: 'length' | 'numeric';
  bins: number[];
  a: number[];
  b: number[];
  n_a: number;
  n_b: number;
}

export interface TopValues {
  column: string;
  kind: 'categorical';
  values: string[];
  a: Record<string, number>;
  b: Record<string, number>;
  n_a: number;
  n_b: number;
}

export interface CompareReport {
  version_a: { id: string; number: number; total_rows: number };
  version_b: { id: string; number: number; total_rows: number };
  splits: Array<{
    split: string;
    rows_a: number;
    rows_b: number;
    difference: number;
    label_balance: Record<string, { a: Record<string, number>; b: Record<string, number> }>;
  }>;
  keys: { added: number; removed: number; kept: number; changed: number; n_a: number; n_b: number };
  drop_log: Array<{ operator: string; reason_code: string; a: number; b: number; difference: number }>;
  distributions: Array<Histogram | TopValues>;
  cached: boolean;
}
