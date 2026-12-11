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

export interface FitCorpusPlan {
  model_id: string;
  recipe: string;
  n: number;
  seed: number;
  concept_share_cap: number;
  band: FitBand;
  rows_available: number;
  floor: number;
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
