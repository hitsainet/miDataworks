// The Rule signals screen's state (feature 016). Server state is authoritative. The preview runs ONLY
// when the operator clicks Preview; no effect sends the text as it is typed. ENH-014 PW2 (Q-PW2-1 (a))
// adds the authoring actions: validate, preview and save an unsaved document, clone, archive,
// unarchive and derive. Each is ONE request; a refusal keeps the server's code, message and details.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { formRefusal, type FormRefusal } from '@/api/refusal';
import { ruleSignalsApi } from '@/api/ruleSignals';
import type {
  CloneRequest,
  DeriveRequest,
  PreviewResult,
  RuleSetCloned,
  RuleSetSaved,
  RuleSetValidation,
  RuleDerivation,
  RuleSetDetail,
  RuleSetSummary,
  ValidatorDetail,
  ValidatorSummary,
} from '@/types/ruleSignals';

interface RuleSignalsState {
  ruleSets: RuleSetSummary[];
  current: RuleSetDetail | null;
  validators: ValidatorSummary[];
  validator: ValidatorDetail | null;
  preview: PreviewResult | null;
  derivation: RuleDerivation | null;
  error: string | null;
  fetchRuleSets: (behaviourKey: string, includeArchived: boolean) => Promise<void>;
  openRuleSet: (name: string) => Promise<void>;
  /** Close the open rule set's detail (its link again, the X or Escape; operator 2026-10-31). */
  closeRuleSet: () => void;
  fetchValidators: () => Promise<void>;
  openValidator: (id: string, version: number) => Promise<void>;
  closeValidator: () => void;
  runPreview: (text: string) => Promise<void>;
  openDerivation: (id: string) => Promise<void>;
  // --- authoring (ENH-014 PW2) ---
  /** The list's last filter, so a write reads the same list again. */
  filter: { behaviourKey: string; includeArchived: boolean };
  /** The editor's last refusal (validate, preview, save), as the server gave it. */
  editorRefusal: FormRefusal | null;
  editorPreview: PreviewResult | null;
  cloneRefusal: FormRefusal | null;
  deriveRefusal: FormRefusal | null;
  /** A stored version for the editor's "Start from"; does not open it. */
  fetchVersion: (name: string, version?: number) => Promise<RuleSetDetail | null>;
  validateDocument: (document: Record<string, unknown>) => Promise<RuleSetValidation | null>;
  previewDocument: (document: Record<string, unknown>, text: string) => Promise<void>;
  saveDocument: (document: Record<string, unknown>) => Promise<RuleSetSaved | null>;
  archiveRuleSet: (name: string) => Promise<void>;
  unarchiveRuleSet: (name: string) => Promise<void>;
  cloneRuleSet: (name: string, body: CloneRequest) => Promise<RuleSetCloned | null>;
  /** Starts a derivation, then reads it by the id the start answered. */
  deriveRuleSet: (body: DeriveRequest) => Promise<string | null>;
  clearEditor: () => void;
}

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export const useRuleSignalsStore = create<RuleSignalsState>((set, get) => ({
  ruleSets: [],
  current: null,
  validators: [],
  validator: null,
  preview: null,
  derivation: null,
  error: null,
  filter: { behaviourKey: '', includeArchived: false },
  editorRefusal: null,
  editorPreview: null,
  cloneRefusal: null,
  deriveRefusal: null,
  fetchRuleSets: async (behaviourKey, includeArchived) => {
    set({ filter: { behaviourKey, includeArchived } });
    try {
      const out = await ruleSignalsApi.listRuleSets({ behaviourKey: behaviourKey.trim() || undefined, includeArchived });
      set({ ruleSets: out.items, error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  openRuleSet: async (name) => {
    try {
      set({ current: await ruleSignalsApi.getRuleSet(name), preview: null, error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  closeRuleSet: () => set({ current: null, preview: null }),
  fetchValidators: async () => {
    try {
      set({ validators: (await ruleSignalsApi.listValidators()).items, error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  openValidator: async (id, version) => {
    try {
      set({ validator: await ruleSignalsApi.getValidator(id, version), error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  closeValidator: () => set({ validator: null }),
  openDerivation: async (id) => {
    try {
      set({ derivation: await ruleSignalsApi.getDerivation(id.trim()), error: null });
    } catch (e) {
      set({ error: message(e), derivation: null });
    }
  },
  runPreview: async (text) => {
    const current = get().current;
    if (!current) return;
    try {
      set({ preview: await ruleSignalsApi.preview(current.name, current.version, text), error: null });
    } catch (e) {
      set({ error: message(e), preview: null });
    }
  },
  fetchVersion: async (name, version) => {
    try {
      const detail = await ruleSignalsApi.getRuleSet(name, version);
      set({ editorRefusal: null });
      return detail;
    } catch (e) {
      set({ editorRefusal: formRefusal(e) });
      return null;
    }
  },
  validateDocument: async (document) => {
    try {
      const out = await ruleSignalsApi.validate(document);
      set({ editorRefusal: null });
      return out;
    } catch (e) {
      set({ editorRefusal: formRefusal(e) });
      return null;
    }
  },
  previewDocument: async (document, text) => {
    try {
      set({ editorPreview: await ruleSignalsApi.previewDocument(document, text), editorRefusal: null });
    } catch (e) {
      set({ editorPreview: null, editorRefusal: formRefusal(e) });
    }
  },
  saveDocument: async (document) => {
    try {
      const out = await ruleSignalsApi.save(document);
      set({ editorRefusal: null });
      await refreshAfterWrite(out.name);
      return out;
    } catch (e) {
      set({ editorRefusal: formRefusal(e) });
      return null;
    }
  },
  archiveRuleSet: async (name) => {
    try {
      await ruleSignalsApi.archive(name);
      await refreshAfterWrite(name);
    } catch (e) {
      set({ error: message(e) });
    }
  },
  unarchiveRuleSet: async (name) => {
    try {
      await ruleSignalsApi.unarchive(name);
      await refreshAfterWrite(name);
    } catch (e) {
      set({ error: message(e) });
    }
  },
  cloneRuleSet: async (name, body) => {
    try {
      const out = await ruleSignalsApi.clone(name, body);
      set({ cloneRefusal: null });
      await refreshAfterWrite(out.name);
      return out;
    } catch (e) {
      set({ cloneRefusal: formRefusal(e) });
      return null;
    }
  },
  deriveRuleSet: async (body) => {
    try {
      const started = await ruleSignalsApi.derive(body);
      set({ deriveRefusal: null });
      await get().openDerivation(started.derivation_id);
      return started.derivation_id;
    } catch (e) {
      set({ deriveRefusal: formRefusal(e) });
      return null;
    }
  },
  clearEditor: () => set({ editorRefusal: null, editorPreview: null, cloneRefusal: null }),
}));

/** After a write: the list again (same filter), and the open detail again when it is that set. */
async function refreshAfterWrite(name: string): Promise<void> {
  const { filter, current, fetchRuleSets, openRuleSet } = useRuleSignalsStore.getState();
  await fetchRuleSets(filter.behaviourKey, filter.includeArchived);
  if (current?.name === name) await openRuleSet(name);
}
