// The guided flow's draft (FR-002.18, FR-002.48): saved to the backend as the user goes
// (debounced 1 s), with a local copy kept as a convenience only — every storage call is wrapped,
// because a private window or blocked storage must not break the flow.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { draftsApi } from '@/api/drafts';
import { recipesApi } from '@/api/recipes';
import { safeStorage } from '@/stores/safeStorage';
import type { DraftWrite, RecipeDraft, RecipeRevision, Validation } from '@/types/recipes';

export const DRAFT_KEY = 'midataworks-guided-draft';
export const SAVE_DEBOUNCE_MS = 1000;

interface DraftsState {
  draft: RecipeDraft | null;
  saving: boolean;
  error: string | null;
  loadDraft: () => Promise<RecipeDraft | null>;
  /** ENH-014 FR-PW2.23: the saved drafts (GET /recipe-drafts, newest first) and their true total. */
  drafts: RecipeDraft[] | null;
  draftsTotal: number;
  fetchDrafts: () => Promise<void>;
  /** Open one draft (one GET). The draft left is kept: nothing is deleted. `quiet`: a missing
   *  draft is not an error (the locally remembered one may be gone). */
  openDraft: (id: string, opts?: { quiet?: boolean }) => Promise<RecipeDraft | null>;
  /** One new draft (one POST); the current one is kept, unlike "Start over" (discardDraft). */
  startNewDraft: () => Promise<RecipeDraft | null>;
  updateDraft: (patch: Partial<DraftWrite>) => void;
  flushDraft: () => Promise<void>;
  setStep: (step: string) => void;
  saveAsRevision: (recipeName?: string) => Promise<RecipeRevision | null>;
  discardDraft: () => Promise<void>;
  /** The registry's answer for the draft's steps, and the steps it answered for (draftStepsKey). */
  validation: Validation | null;
  validatedKey: string | null;
  validateDraft: () => Promise<Validation | null>;
}

/** The draft's steps and notes as one string: what a validation or a saved revision describes. */
export function draftStepsKey(draft: Pick<RecipeDraft, 'body' | 'step_labels'> | null): string {
  return JSON.stringify({ steps: draft?.body?.steps ?? [], labels: draft?.step_labels ?? [] });
}

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong.');

let timer: ReturnType<typeof setTimeout> | null = null;
let pending: Partial<DraftWrite> = {};

function rememberLocally(draft: RecipeDraft | null): void {
  try {
    if (draft) safeStorage.setItem(DRAFT_KEY, JSON.stringify({ id: draft.id, flow_state: draft.flow_state }));
    else safeStorage.removeItem(DRAFT_KEY);
  } catch {
    // a convenience only
  }
}

function localId(): string | null {
  try {
    const raw = safeStorage.getItem(DRAFT_KEY);
    return typeof raw === 'string' ? ((JSON.parse(raw) as { id?: string }).id ?? null) : null;
  } catch {
    return null;
  }
}

export const useDraftsStore = create<DraftsState>()((set, get) => ({
  draft: null,
  saving: false,
  error: null,
  loadDraft: async () => {
    const id = localId();
    if (id) {
      const opened = await get().openDraft(id, { quiet: true });
      if (opened) return opened;
    }
    try {
      const draft = await draftsApi.create({ flow_state: { step: 'import', choices: {} } });
      set({ draft, error: null });
      rememberLocally(draft);
      return draft;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  drafts: null,
  draftsTotal: 0,
  fetchDrafts: async () => {
    try {
      const { items, total } = await draftsApi.list();
      set({ drafts: items, draftsTotal: total });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  openDraft: async (id, opts = {}) => {
    // An edit still in the debounce belongs to the draft being left: send it first.
    if (get().draft && get().draft?.id !== id) await get().flushDraft();
    try {
      const draft = await draftsApi.get(id);
      // A quiet open (the remembered draft, as a fallback) leaves a standing error on screen: it may
      // say why the draft a link named could not be opened.
      set({ draft, ...(opts.quiet ? {} : { error: null }), validation: null, validatedKey: null });
      rememberLocally(draft);
      return draft;
    } catch (e) {
      if (!opts.quiet) set({ error: e instanceof ApiError && e.status === 404 ? `No saved draft ${id}. It may have been saved as a recipe and removed.` : message(e) });
      return null;
    }
  },
  startNewDraft: async () => {
    await get().flushDraft();
    try {
      const draft = await draftsApi.create({ flow_state: { step: 'import', choices: {} } });
      set({ draft, error: null, validation: null, validatedKey: null });
      rememberLocally(draft);
      return draft;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  updateDraft: (patch) => {
    const draft = get().draft;
    if (!draft) return;
    const merged = { ...draft, ...patch } as RecipeDraft;
    set({ draft: merged });
    rememberLocally(merged);
    pending = { ...pending, ...patch };
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void get().flushDraft(), SAVE_DEBOUNCE_MS);
  },
  flushDraft: async () => {
    const draft = get().draft;
    if (timer) clearTimeout(timer);
    timer = null;
    if (!draft || Object.keys(pending).length === 0) return;
    const body: Partial<DraftWrite> = {
      recipe_id: draft.recipe_id,
      dataset_id: draft.dataset_id,
      name: draft.name,
      body: draft.body,
      step_labels: draft.step_labels,
      inputs: draft.inputs,
      flow_state: draft.flow_state,
    };
    pending = {};
    set({ saving: true });
    try {
      const saved = await draftsApi.update(draft.id, body);
      // An edit made while this PUT was in flight is newer than its answer: keep it on screen and
      // let its own flush send it (train D4: the answer used to overwrite it, and the next flush
      // then sent the older body, so the edit was lost without a word).
      if (Object.keys(pending).length > 0) set({ saving: false, error: null });
      else set({ draft: saved, saving: false, error: null });
    } catch (e) {
      set({ saving: false, error: message(e) });
    }
  },
  setStep: (step) => {
    const draft = get().draft;
    if (!draft) return;
    get().updateDraft({ flow_state: { ...draft.flow_state, step } });
  },
  saveAsRevision: async (recipeName) => {
    await get().flushDraft();
    const draft = get().draft;
    if (!draft) return null;
    try {
      const revision = await draftsApi.save(draft.id, recipeName);
      set({ draft: await draftsApi.get(draft.id), error: null });
      return revision;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  discardDraft: async () => {
    const draft = get().draft;
    if (draft) await draftsApi.remove(draft.id).catch(() => undefined);
    set({ draft: null, validation: null, validatedKey: null });
    rememberLocally(null);
  },
  validation: null,
  validatedKey: null,
  validateDraft: async () => {
    const draft = get().draft;
    const steps = draft?.body?.steps ?? [];
    if (!draft || steps.length === 0) {
      set({ validation: null, validatedKey: null });
      return null;
    }
    const key = draftStepsKey(draft);
    try {
      const validation = await recipesApi.validate({ format: 'dw.recipe/v1', steps });
      // Only the answer for the steps still on screen is kept; a slower, older answer is dropped.
      if (draftStepsKey(get().draft) === key) set({ validation, validatedKey: key });
      return validation;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
}));
