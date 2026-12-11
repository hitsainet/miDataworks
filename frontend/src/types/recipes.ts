// Feature 002's recipe wire types (FTDD 002 section 5.3). Mirrors backend/src/schemas/recipes.py.

export interface RecipeStep {
  operator: string;
  version: string;
  params: Record<string, unknown>;
}

/** Recipe-level declarations (not steps); each is omitted from a body when absent (021 FTID I16). */
export interface RecipeLevel {
  visibility_floor?: 'private_only';
  sensitivity?: 'sensitive' | 'not_sensitive';
}

export interface RecipeBody extends RecipeLevel {
  format: 'dw.recipe/v1';
  steps: RecipeStep[];
}

export interface StepError {
  code: string;
  message: string;
}

export interface Validation {
  valid: boolean;
  body_errors: StepError[];
  steps: Array<{ index: number; operator: string | null; version: string | null; errors: StepError[] }>;
}

export interface RecipeRevision {
  id: string;
  recipe_id: string;
  revision_number: number;
  recipe_hash: string;
  body: RecipeBody;
  step_labels: string[];
  cloned_from_revision_id: string | null;
  imported: boolean;
  created_by: string;
  created_by_origin: string;
  created_at: string;
  versions_built: number;
  /** 021 FR-021.30: recipe-level declarations the revision before this one had and this one does not. */
  dropped_declarations?: string[];
  /** Train D4: on a draft's save answer, the declarations the draft lacked and the save kept from the head. */
  carried_declarations?: string[];
}

export interface RecipeSummary {
  id: string;
  name: string;
  description: string | null;
  archived: boolean;
  head_revision_id: string | null;
  head_hash: string | null;
  step_count: number;
  providers: string[];
  revision_count: number;
  versions_built: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface Recipe extends RecipeSummary {
  revisions: RecipeRevision[];
}

export interface ImportResult {
  outcome: 'created' | 'already_present' | 'refused';
  hash: string | null;
  recipe: Recipe | null;
  reasons: StepError[];
  notes: string[];
}

export interface RecipeDraft {
  id: string;
  recipe_id: string | null;
  dataset_id: string | null;
  name: string | null;
  body: Partial<RecipeBody>;
  step_labels: string[];
  inputs: Array<Record<string, unknown>>;
  flow_state: { step?: string; choices?: Record<string, unknown> };
  updated_by: string;
  updated_at: string;
}

export type DraftWrite = Omit<RecipeDraft, 'id' | 'updated_by' | 'updated_at'>;

// --- ENH-014 PW2 (FR-PW2.24 - .26) -------------------------------------------------------------

/** POST /versions/plan (BuildPlanAnswer): a dry run of the build; writes nothing. */
export interface BuildPlan {
  dataset_id: string;
  recipe_revision_id: string;
  valid: boolean;
  validation: Validation;
  rows_in: number;
  column_roles: Record<string, string> | null;
  column_roles_error?: { code: string; message: string } | null;
  bindings_error?: { code: string; message: string; details: Record<string, unknown> | null };
  labelling: {
    counted_steps: Array<{ step: number; operator: string; why: string }>;
    rows_per_step: number;
    rows_counted: number;
    scope: string | null;
    window_hours: number;
    window_total_now: number;
    threshold: number;
    agent_needs_approval: boolean;
    approval_action: 'agent_label_rows';
    rule: string;
  };
  balancers: Array<{
    step: number;
    column: string;
    label_column: string;
    rule: string;
    computable: boolean;
    reason?: string | null;
    refused?: { code: string; message: string } | null;
    exact?: boolean | null;
    cap?: number | null;
    rows_in?: number | null;
    rows_kept?: number | null;
    rows_dropped?: number | null;
  }>;
  writes: string;
}

/** POST /operators/upgrade-plan (OperatorUpgradePlanAnswer). */
export interface UpgradePlan {
  steps: Array<{
    index: number;
    operator: string;
    from: string;
    to: string | null;
    changes: boolean;
    params_valid: boolean;
    errors: Array<{ pointer: string; message: string; code?: string }>;
    conformance_note: string | null;
  }>;
}

/** POST /differences (CloneDifferenceAnswer): every difference from a to b, RFC 6901 paths. */
export interface CloneDifference {
  kind: 'recipe' | 'generation_template';
  a: { id: string; name: string };
  b: { id: string; name: string };
  compared: string[];
  difference: Array<{ op: string; path: string; old?: unknown; new?: unknown }>;
  same: boolean;
}
