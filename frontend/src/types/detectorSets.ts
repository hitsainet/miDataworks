// Feature 009 detector sets: the shapes the backend returns (FTDD 009 section 5.1).
export type DetectorRole = 'train' | 'id_test' | 'ood_eval' | 'calibration_negatives' | 'extra_eval';
export type MappingTarget = 'positive' | 'negative' | 'excluded';
export type CheckOutcomeName = 'green' | 'note' | 'refused';

export interface NegativesBasis {
  kind: 'labeler_filtered' | 'assumed_negative' | 'human_labelled';
  labeler_identity_hash?: string | null;
  rule?: string | null;
  /** human_labelled: the label column, the values that select the negatives, and who labelled them. */
  label_column?: string | null;
  negative_values?: string[] | null;
  labelled_by?: string | null;
}

export interface RoleIn {
  role: DetectorRole;
  version_id: string;
  split: string;
  input_column: string;
  label_column: string;
  label_mapping: Record<string, MappingTarget>;
  pair_column?: string | null;
  /** Columns the label was computed from: D-3's shortcut audit sets them aside and reports them. */
  label_source_columns?: string[];
  negatives_basis?: NegativesBasis | null;
  display_name?: string | null;
}

export interface DetectorSetRole extends RoleIn {
  id: string;
  role_words: string;
  position: number;
  version_number: number | null;
  version_state: string | null;
  dataset_id: string | null;
  dataset_name: string | null;
  view_name: string;
}

export interface LengthProfile {
  version_id: string;
  split: string;
  column: string;
  unit: string;
  n: number;
  quantiles: Record<string, number>;
  histogram: { edges: number[]; counts: number[] };
  finest_fpr: number | null;
}

export interface DetectorSetSummary {
  id: string;
  name: string;
  description: string;
  positive_meaning: string;
  /** 015: the behaviour miWorkbench's catalogue monitors with this set (sent as `behaviour`). */
  behaviour_key?: string | null;
  /** 017 FR-017.11: the definition the set is made against (ENH-014 PW2: shown and replaced on the detail). */
  behaviour_definition?: SetBehaviourDefinition | null;
  /** 017 TD-017.30: the benchmark sources named for the behaviour. */
  benchmark_source_ids?: string[];
  /** ENH-006 G21: the sibling whose evaluation roles a training-only set borrows. */
  borrows_from_set_id?: string | null;
  archived: boolean;
  role_counts: Partial<Record<DetectorRole, number>>;
  last_send_state: string | null;
  last_send_id: string | null;
  last_rung: { rung: number; rung_language: string | null } | null;
  created_by: string;
  created_by_origin: string;
  created_at: string | null;
}

/** A set's recorded behaviour definition (`SetBehaviourDefinition` in the answers contract). */
export interface SetBehaviourDefinition {
  key: string;
  definition_version?: number | null;
  positive_meaning?: string | null;
  verified: boolean;
  source: string;
  read_at?: string | null;
  reread?: {
    by: string;
    origin: string;
    replaced: { definition_version: number | null; positive_meaning: string | null; read_at: string | null; source: string | null } | null;
    set_positive_meaning_before: string;
  } | null;
}

/** `PATCH /detector-sets/{id}`: only the keys sent are changed (`DetectorSetUpdate`). */
export interface DetectorSetUpdate {
  description?: string;
  positive_meaning?: string;
  behaviour_key?: string;
  roles?: RoleIn[];
  monitored_ref?: MonitoredRefIn;
  behaviour_definition?: Record<string, unknown>;
  benchmark_source_ids?: string[];
  borrows_from_set_id?: string;
}

/** `MonitoredRefIn`: a role of the set, or a version split and column. */
export type MonitoredRefIn =
  | { kind: 'role'; role_id: string }
  | { kind: 'version'; version_id: string; split: string; column: string };

/** `POST /detector-sets/{id}/behaviour-definition/reread` (`DetectorSetReread`). */
export interface DetectorSetReread extends DetectorSet {
  definition_reread: { from_version: number | null; to_version: number | null; positive_meaning_changed: boolean; versions_keep_theirs: boolean };
}

/** `POST /detector-sets/send` (`GroupSendRequest`). */
export interface GroupSendRequest {
  set_ids: string[];
  namespace?: string | null;
  repositories?: Record<string, string>;
  visibility: 'private' | 'public';
}

/** The operator's answer (`GroupSendStarted`), or an agent's pending approval. */
export interface GroupSendStarted {
  send_group_id?: string;
  sends?: Array<{ set_id: string; send_id: string; job_id: string; state: string }>;
  approval_id?: string;
  status?: string;
}

/** `POST /detector-sets/{id}/leakage-repair/plan` (`LeakageRepairPlan`). */
export interface LeakageRepairPlan {
  set_id: string;
  crossing_pairs: number;
  repairs: Array<{
    role_id: string;
    role: DetectorRole;
    role_name: string;
    version_id: string;
    split: string;
    rows_to_drop: number;
    keeps_whole: Array<{ role_id: string; role: DetectorRole }>;
    recipe_body: { format: string; steps: Array<{ operator: string; version: string; params: Record<string, unknown> }> };
  }>;
  message?: string | null;
  leakage_report_id?: string | null;
  rule?: string | null;
}

/** `POST /agreement-reports` (`AgreementReportIn`). */
export interface AgreementReportIn {
  version_id: string;
  split: string;
  probe_label_run_id: string;
  judge_label_run_id: string;
  reference:
    | { kind: 'label_column'; column: string; positive_values: string[]; negative_values: string[] }
    | { kind: 'label_run'; label_run_id: string };
  training_version_id?: string | null;
  send_disagreements_to_review: boolean;
}

/** `AgreementReportAnswer`; `figures` is what `AgreementReportView` renders. */
export interface AgreementReport {
  id: string;
  version_id: string;
  split: string;
  probe_label_run_id: string;
  judge_label_run_id: string;
  figures: {
    rows_compared: number;
    probe_auroc: { value: number; ci_low: number; ci_high: number; n: number } | null;
    judge_auroc: { value: number; ci_low: number; ci_high: number; n: number } | null;
    agreement: number | null;
    kappa: number | null;
    n_agreement: number;
    caveat: string | null;
    disagreements?: string[];
  };
  judge_is_training_labeler: boolean;
  review_queue_id: string | null;
  wording: string;
  created_at: string | null;
}

/** `RewardMarkAnswer`. */
export interface RewardMark {
  id: string;
  mistudio_probe_id: string;
  reason: string;
  marked_by: string;
  marked_at: string | null;
}

export interface SendSummary {
  id: string;
  set_id: string;
  state: string;
  job_id: string;
  visibility: string;
  mistudio_base_url: string;
  started_by: string;
  started_by_origin: string;
  approval_id: string | null;
  created_at: string | null;
  completed_at: string | null;
  error: Record<string, unknown> | null;
}

export interface DetectorSet extends DetectorSetSummary {
  monitored_ref: Record<string, unknown> | null;
  roles: DetectorSetRole[];
  profiles: Record<string, LengthProfile>;
  sends?: SendSummary[];
}

export interface CheckOutcome {
  code: string;
  title: string;
  outcome: CheckOutcomeName;
  figure: string | null;
  reason: string;
  next_step: string | null;
  source: string;
  details: Record<string, unknown>;
}

export interface ChecksResult {
  set_id: string;
  outcomes: CheckOutcome[];
  send_allowed: boolean;
  first_refusal: CheckOutcome | null;
  label_values: Record<string, Record<string, number>>;
  expected_counts: Record<string, Record<string, number>>;
  profiles: Record<string, LengthProfile>;
  monitored: { kind: string; profile: LengthProfile } | null;
  overlap_min: number | null;
}

export interface SendStep {
  step: 'publish' | 'download' | 'register';
  unit_key: string;
  position: number;
  role_ids: string[];
  state: 'pending' | 'running' | 'done' | 'reused' | 'failed';
  publish_id: string | null;
  repo_id: string | null;
  commit: string | null;
  mistudio_dataset_id: string | null;
  probe_dataset_id: string | null;
  expected_counts: Record<string, number> | null;
  registered_counts: Record<string, number> | null;
  /** Feature 011: download steps only; null on other steps and on steps sent before 011. */
  commit_check?: CommitCheck | null;
  commit_check_phrase?: string | null;
  /** 015 FR-015.5: register steps only; whether the behaviour and meaning reached miWorkbench. */
  behaviour?: { sent: boolean; reason: string; reused?: boolean } | null;
  error: { code: string; message: string; next_step?: string | null } | null;
}

/** Feature 011 (D37): did miWorkbench confirm the commit it downloaded? */
export type CommitCheck = 'verified' | 'claimed';

/** Feature 011 (FR-011.8): one role's published commit, as recorded in the snapshot. */
export interface CommitRow {
  role_id: string;
  role: DetectorRole;
  probe_dataset_id: string;
  view_name: string | null;
  repo_id: string | null;
  split: string;
  commit: string | null;
  mistudio_dataset_id: string | null;
  commit_check: CommitCheck | null;
  commit_check_phrase: string;
}

/** Feature 011 (FR-011.11): how a refresh found the set's runs. */
export interface RunDiscovery {
  method: 'filter' | 'scan';
  limit: number;
  note?: string;
}

export interface PairedSkip {
  source: 'mistudio' | 'millm';
  reason: string;
}

export interface RunRequest {
  train_dataset_id: string;
  eval_dataset_ids: string[];
  calibration_dataset_id: string;
}

export interface SendDetail extends SendSummary {
  job_ids: string[];
  snapshot: { set: Record<string, unknown>; roles: DetectorSetRole[]; repositories: Record<string, string> };
  checks: CheckOutcome[];
  notes: CheckOutcome[];
  steps: SendStep[];
  run_request: RunRequest | null;
}

export interface SetFigure {
  probe_dataset_id: string;
  role?: DetectorRole;
  view_name?: string;
  auroc: number | null;
  ci: [number, number] | null;
  n_positive: number;
  n_negative: number;
  firing?: { positives_firing: number; negatives_firing: number; unreachable: boolean; n_positive: number; n_negative: number } | null;
  paired?: {
    available: boolean;
    reason?: string;
    paired?: number;
    ci?: [number, number];
    pairs?: number;
    /** Feature 011 (D19): the source used; absent on an older snapshot. */
    source?: 'mistudio' | 'millm' | null;
    skipped?: PairedSkip[];
  };
  /** Feature 011 (D36): the evaluation behind the figure. */
  evaluation_id?: string;
  label?: string;
}

export interface ProbeFigure {
  probe_id: string;
  run_id: string;
  /** The probe's head (linear, mlp, ...); null or absent = not stated: unknown. */
  architecture?: string | null;
  layer: number;
  rule: string;
  rule_params: Record<string, unknown>;
  selected: boolean;
  threshold: number;
  target_fpr: number;
  realised_fpr: number;
  rung: number;
  rung_language: string | null;
  rung_next_step: string | null;
  sets: SetFigure[];
  not_from_this_set: SetFigure[];
  caveats: { validation_caveat: Record<string, unknown> | null; threshold_transfer_caution: string | null };
  judge_runs: Array<Record<string, unknown>>;
  reward: boolean;
  /** FR-009.71: who may evaluate a reward probe (absent or null on an evaluation). */
  evaluation_slot?: RewardEvaluationSlots | null;
  gone?: boolean;
  label?: string;
}

/** ``reward_marks.evaluation_slot``: a judge, or a detector with its separation verdict. */
export interface EvaluationSlot {
  evaluator: string;
  allowed: boolean;
  reason: string;
  verdict?: 'separate' | 'not_separate' | 'unprovable' | null;
  warnings?: string[] | null;
  /** TD-027-2: ``exact_row_key``, or ``exact_row_key+near_jaccard`` when the near check ran. */
  basis?: string | null;
  /** TD-027-2: ``not_run`` is never a pass. Absent on a snapshot taken before the near check. */
  near_check?: 'passed' | 'found' | 'not_run' | null;
  near_pairs?: number | null;
}

export interface RewardEvaluationSlots {
  judge: EvaluationSlot;
  detectors: EvaluationSlot[];
}

export interface ResultsSnapshot {
  id: string;
  set_id: string;
  send_id: string;
  read_at: string | null;
  read_by: string;
  runs: Array<Record<string, unknown>>;
  evaluations: ProbeFigure[];
  training_reward: ProbeFigure[];
  gone: { runs: unknown[]; probes: string[] };
  /** Feature 011: null or absent on a snapshot taken before the feature ("not recorded"). */
  run_discovery?: RunDiscovery | null;
  commits?: CommitRow[] | null;
}

export interface SendStarted {
  send_id?: string;
  job_id?: string;
  approval_id?: string;
  status?: string;
}
