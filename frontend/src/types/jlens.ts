// Feature 026 (J-Lens sets): the answers of the /api/v1/jlens routes (backend schemas/jlens.py).

export type FitInput = { kind: 'source'; source_id: string } | { kind: 'version'; version_id: string };

export interface FitBandEntry {
  min_chars: number;
  max_chars: number;
  reason: string;
  reference: string;
  tokenizer_revision?: string | null;
}

export interface FitCorpusRequest {
  model_id: string;
  inputs: FitInput[];
  n?: number;
  seed?: number;
  band?: FitBandEntry;
  overlap_with?: string[];
  /** Build only. */
  dataset_id?: string;
}

export interface BandBasis {
  source: 'miworkbench_fit_default' | 'miworkbench_measurement' | 'operator_entered';
  reason: string;
  reference: string | null;
  tokenizer_revision: string | null;
  upstream_max_chars: number | null;
}

export interface FitBand {
  min_chars: number;
  max_chars: number;
  band_basis: BandBasis;
  miworkbench_read: string | null;
}

export interface FitRefusal {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface FitSensitivity {
  value: 'sensitive' | 'not_sensitive';
  inputs: { source_id?: string | null; version_id?: string | null; public: boolean; why: string }[];
}

export interface FitCorpusPlan {
  model_id: string;
  recipe: string;
  n: number;
  seed: number;
  concept_share_cap: number;
  band: FitBand;
  rows_available: number;
  floor: number;
  sensitivity?: FitSensitivity;
  buildable: boolean;
  refusals: FitRefusal[];
}

export interface FitCorpusBuild {
  model_id: string;
  recipe_id: string;
  recipe_revision_id: string;
  band: FitBand;
  build: 'started' | 'running' | 'existing';
  job_id: string | null;
  version_id: string | null;
  seed: number;
  request_digest: string;
}

export interface JlensOverlap {
  state: 'checked' | 'not_checked';
  against: string[];
  report_ids: string[];
  counts: Record<string, number> | null;
}

export interface OverlapRunAnswer {
  fit_version_id: string;
  leakage: Record<string, unknown>;
  contamination: Record<string, Record<string, unknown>>;
  overlap: JlensOverlap | null;
}

export interface JlensSetSummary {
  version_id: string;
  dataset_id: string;
  number: number;
  state: string;
  sensitivity: string | null;
  set_kind: string;
  model_id: string;
  splits: string[];
  created_at: string | null;
}

export interface JlensSetDetail {
  version_id: string;
  dataset_id: string;
  number: number;
  state: string;
  sensitivity: string | null;
  set_kind: string;
  model_id: string;
  splits: Array<{ name: string; rows: number; mark: Record<string, unknown> }>;
  overlap: JlensOverlap | null;
  caveats: Array<Record<string, unknown>>;
  published: { repo_id: string; commit: string | null } | null;
  next_steps: Array<{ tool: string; args?: Record<string, unknown>; why?: string }>;
  decontaminate_steps: Array<Record<string, unknown>>;
}

export interface JlensSendAnswer {
  version_id: string;
  request: Record<string, unknown>;
  mistudio: Record<string, unknown>;
}

/** `POST`/`GET /jlens/sets/{id}/token-check` (FR-026.23). */
export interface TokenCheckString {
  string: string;
  role?: string;
  single_token: boolean | null;
  token_id?: number | null;
}
export interface TokenCheckAnswer {
  version_id: string;
  report_id: string;
  measured_at: string | null;
  state: 'measured' | 'not_measured';
  reason: 'not_configured' | 'route_not_served' | 'model_not_in_miworkbench' | null;
  model_id: string;
  strings: number;
  unusable: number | null;
  results: TokenCheckString[];
}

/** `POST /jlens/watchlist-calibration-sets` (FR-026.25). */
export interface WatchlistCalibrationRequest {
  dataset_id: string;
  input_version_id: string;
  model_id: string;
  watchlist_name?: string;
  scoring_definition?: string;
  watchlist?: Record<string, unknown>;
  held_out_fraction?: number;
  seed?: number;
}
export interface WatchlistCalibrationAnswer {
  model_id: string;
  watchlist_name: string;
  scoring_definition: string;
  recipe_id: string;
  recipe_revision_id: string;
  build: 'started' | 'running' | 'existing';
  job_id: string | null;
  version_id: string | null;
  realism_rubric_id: string;
}

/** `POST /jlens/control-vocabularies` (FR-026.30): exactly one of strings, source_id, watchlist. */
export interface ControlVocabularyRequest {
  dataset_id: string;
  model_id: string;
  strings?: string[];
  source_id?: string;
  watchlist?: Record<string, unknown>;
}
export interface ControlVocabularyAnswer {
  model_id: string;
  source_id: string;
  strings: number | null;
  recipe_id: string;
  recipe_revision_id: string;
  build: 'started' | 'running' | 'existing';
  job_id: string | null;
  version_id: string | null;
}

// --- phase 5: annotation sets (FR-026.31 - .35) ------------------------------------------------

export interface AnnotationFeaturesRequest {
  dataset_id: string;
  rows?: Record<string, unknown>[];
  sae_id?: string;
  model_id?: string;
  subject_model?: string;
}

export interface AnnotationBuildAnswer {
  model_id: string;
  sae_id: string;
  rows: number;
  source_id: string;
  recipe_id: string;
  recipe_revision_id: string;
  build: 'started' | 'running' | 'existing';
  job_id: string | null;
  version_id: string | null;
  pulled_from: 'upload' | 'miworkbench' | null;
  gate_counts: Record<string, number>;
  /** features set: rows skipped for having no J-lens (null on a labels set) */
  skipped?: { total: number; by_reason: Record<string, number> } | null;
  /** features set: the built-in judge rubrics (label_agreement, readout_class; null on a labels set) */
  rubric_ids?: Record<string, string> | null;
}

export interface IndependenceWarning {
  code: 'judge_is_subject' | 'judge_is_labeler' | 'judge_not_reported';
  role: string;
  identity: string;
  other: string;
  run_kind: string;
  run_id: string;
  rows: number | null;
}

export interface AnnotationJudgingRequest {
  features_version_id: string;
  judge_label_run_ids: string[];
  families: string[];
}

export interface AnnotationJudgingAnswer {
  features_version_id: string;
  judge_label_run_ids: string[];
  families: string[];
  aggregate_run_id: string;
  independence_warnings: IndependenceWarning[];
}

export interface AnnotationQueuesRequest {
  labels_version_id: string;
  label_run_id: string;
  sample?: number;
  seed?: number;
}

export interface AnnotationQueuesAnswer {
  labels_version_id: string;
  queues: Record<string, { queue_id: string | null; rows: number }>;
}

export interface AnnotationLabelsRequest {
  dataset_id: string;
  features_version_id: string;
  judge_label_run_ids: string[];
  aggregate_run_id?: string;
}
