// Feature 008's wire types. Mirrors backend/src/schemas/publishing.py.

export type Visibility = 'private' | 'public';
export type OutcomeLevel = 'green' | 'note' | 'amber' | 'refused';

export interface SplitFile {
  name: string;
  path: string;
  rows: number;
  bytes: number;
  sha256: string;
  git_blob_sha1: string;
  logical_digest: string;
  label_counts: Record<string, number>;
  held_out: boolean;
  evaluation_only: boolean;
}

export interface PublishBuild {
  id: string;
  version_id: string;
  status: string;
  projection: Record<string, unknown>;
  files: SplitFile[] | null;
  columns: Array<Record<string, unknown>> | null;
  omitted: Record<string, number> | null;
  error: { code: string; message: string } | null;
  job_id: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface BuildAccepted {
  build_id: string;
  job_id: string | null;
  reused: boolean;
  status: string;
}

export interface CheckOutcome {
  check: string;
  outcome: OutcomeLevel;
  reason: string;
  next_step: string;
  evidence: Record<string, unknown>;
}

export interface CheckRun {
  id: string;
  version_id: string;
  build_id: string;
  repo_id: string;
  requested_visibility: Visibility;
  status: string;
  results: CheckOutcome[] | null;
  licence_table_version: number | null;
  job_id: string | null;
  created_at: string;
  completed_at: string | null;
  /** 015 D38: warnings that never block (the session-data warning before a public push). */
  warnings?: PreviewWarning[];
}

export interface PreviewWarning {
  code: string;
  severity: string;
  message: string;
  sources?: Array<{ source_id: string; name: string; basis: string | null }>;
}

export interface PublishFileRow {
  path: string;
  role: string;
  split: string | null;
  bytes: number;
  sha256: string;
  git_blob_sha1: string;
  remote_lfs_sha256: string | null;
  remote_blob_id: string | null;
  match: boolean | null;
}

export interface PublishRecord {
  id: string;
  job_id: string;
  version_id: string;
  build_id: string;
  kind: string;
  repo_id: string;
  requested_visibility: Visibility;
  visibility_after: Visibility | null;
  commit: string | null;
  status: string;
  check_snapshot: CheckOutcome[] | null;
  started_by: string;
  started_by_origin: string;
  send_id: string | null;
  error: { code: string; message: string; details?: Record<string, unknown> } | null;
  created_at: string;
  completed_at: string | null;
  files: PublishFileRow[];
}

export interface PublishAccepted {
  publish_id: string;
  job_id: string;
  request_digest: string;
}

export interface CardDraft {
  front_matter: Record<string, unknown>;
  record_markdown: string;
  prose: string;
  build_id: string;
}

export interface ExportRecord {
  id: string;
  job_id: string | null;
  target: string;
  version_id: string | null;
  params: Record<string, unknown>;
  trl_version: string | null;
  status: string;
  files: Array<{ path: string; role: string; split: string; bytes: number; sha256: string }> | null;
  manifest_sha256: string | null;
  error: { code: string; message: string } | null;
  created_at: string;
}

export interface ExportRequest {
  target: 'trl' | 'miforge_set' | 'reward_bundle';
  version_id: string;
  trl_type?: string;
  miforge_set_kind?: string;
  /** Files of a TRL export or miForge set; a reward bundle has its own layout. */
  format?: 'parquet' | 'jsonl';
  label_column?: string | null;
  /** ENH-014 FR-PW2.31, reward_bundle (008 FR-008.46 - .49): the rubric and judge, each verdict's
   *  reward (derived when every verdict is a number), the question and the base seed. */
  rubric_id?: string;
  judge_model_id?: string;
  verdict_scores?: Record<string, number>;
  question?: string;
  seed?: number;
}

/** ENH-014 FR-PW2.34: POST /config-versions (ConfigVersionIn). */
export interface ConfigVersionIn {
  kind: 'selector' | 'grader';
  name: string;
  body: Record<string, unknown>;
  parent_id?: string | null;
}

/** A stored selector or grader configuration version (ConfigVersionOut). */
export interface ConfigVersion {
  id: string;
  kind: 'selector' | 'grader';
  name: string;
  number: number;
  plugin: string;
  body: Record<string, unknown>;
  body_sha256: string;
  body_format: string;
  parent_id: string | null;
  created_by: string;
  created_by_origin: string;
  created_at: string;
}

/** The server's name rule for a configuration (schemas/publishing.py ConfigVersionIn). */
export const CONFIG_NAME = /^[a-z0-9][a-z0-9-]{0,99}$/;

export interface TermsNote {
  id: string;
  model_id: string;
  training_on_outputs: 'permits' | 'forbids';
  text: string;
  noted_by: string;
  noted_at: string;
}

export interface ModelTerms {
  model_id: string;
  notes: TermsNote[];
  latest: 'permits' | 'forbids' | null;
}

export interface ActiveJob {
  jobId: string;
  kind: 'publish_build' | 'publish_check' | 'publish' | 'export' | 'publish_reverify';
  status: string;
  progress: number;
  message: string | null;
}
