// The Code rules screen's state (feature 018, FR-018.44). Server state is authoritative: each
// mutation is ONE request, then the list and the open version are read again. A refused Revoke or
// Approve again keeps the server's code, message and details (a failing case under the current
// contract, the runner unavailable), so the screen can say exactly what happened; nothing changed.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { codeRulesApi } from '@/api/codeRules';
import type {
  CaseResult,
  CodeRuleApprovalState,
  CodeRuleDetail,
  CodeRuleDryRun,
  CodeRuleSaved,
  CodeRuleSaveRequest,
  CodeRuleSummary,
  CodeRuleTestRequest,
} from '@/types/codeRules';

export interface CodeRuleRefusal {
  status: number;
  code: string;
  message: string;
  details: Record<string, unknown>;
}

interface CodeRulesState {
  items: CodeRuleSummary[];
  filter: { behaviourKey: string; includeArchived: boolean };
  current: CodeRuleDetail | null;
  /** Code rules switched on in this deployment; null while unknown. */
  enabled: boolean | null;
  error: string | null;
  /** The last Revoke / Approve again refusal, as the server gave it. */
  refusal: CodeRuleRefusal | null;
  /** Case results the last successful Approve again ran. */
  lastCaseResults: CaseResult[] | null;
  notice: string | null;
  fetchList: (behaviourKey: string, includeArchived: boolean) => Promise<void>;
  open: (name: string, version: number) => Promise<void>;
  fetchContract: () => Promise<void>;
  revoke: (sha: string, reason: string) => Promise<boolean>;
  approveAgain: (sha: string, reason: string) => Promise<boolean>;
  archive: (name: string) => Promise<void>;
  unarchive: (name: string) => Promise<void>;
  clearRefusal: () => void;
  // --- the editor (ENH-014 PW2) ---
  /** The last dry run's refusal (the runner unavailable, a timeout, an invalid document). */
  testRefusal: CodeRuleRefusal | null;
  /** The last save's refusal (PIN_REQUIRED when the PIN prompt was cancelled, a revoked hash, ...). */
  saveRefusal: CodeRuleRefusal | null;
  /** One POST /code-rules/test; null when refused (testRefusal says why). */
  testRule: (body: CodeRuleTestRequest) => Promise<CodeRuleDryRun | null>;
  /** One POST /code-rules; then the list and the saved version are read. */
  save: (body: CodeRuleSaveRequest) => Promise<CodeRuleSaved | null>;
  /** The latest stored version of a name (archived included), for the review's difference. */
  previousVersion: (name: string) => Promise<CodeRuleDetail | null>;
  /** A hash's approval state now (the review reads it fresh). */
  approvalStateOf: (sha: string) => Promise<CodeRuleApprovalState | null>;
}

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));
const refusalOf = (e: unknown): CodeRuleRefusal =>
  e instanceof ApiError
    ? { status: e.status, code: e.code, message: e.message, details: e.details }
    : { status: 0, code: 'ERROR', message: message(e), details: {} };

export const useCodeRulesStore = create<CodeRulesState>((set, get) => {
  const refresh = async () => {
    const { behaviourKey, includeArchived } = get().filter;
    await get().fetchList(behaviourKey, includeArchived);
    const current = get().current;
    if (current) await get().open(current.name, current.version);
  };
  const decide = async (kind: 'revoke' | 'approveAgain', sha: string, reason: string) => {
    set({ refusal: null, notice: null, lastCaseResults: null });
    try {
      const out = await codeRulesApi[kind](sha, reason.trim());
      set({
        lastCaseResults: out.case_results ?? null,
        notice: out.changed
          ? kind === 'revoke'
            ? `Revoked ${out.name} version ${out.version}. Rule set previews and builds refuse this code from now on.`
            : `Approved ${out.name} version ${out.version} again; every stored case passed.`
          : `Nothing changed: the code is ${out.state}.`,
      });
      await refresh();
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  };
  return {
    items: [],
    filter: { behaviourKey: '', includeArchived: false },
    current: null,
    enabled: null,
    error: null,
    refusal: null,
    lastCaseResults: null,
    notice: null,
    fetchList: async (behaviourKey, includeArchived) => {
      set({ filter: { behaviourKey, includeArchived } });
      try {
        const out = await codeRulesApi.list({ behaviourKey: behaviourKey.trim() || undefined, includeArchived });
        set({ items: out.items, error: null });
      } catch (e) {
        set({ error: message(e) });
      }
    },
    open: async (name, version) => {
      try {
        set({ current: await codeRulesApi.get(name, version), error: null });
      } catch (e) {
        set({ error: message(e) });
      }
    },
    fetchContract: async () => {
      try {
        set({ enabled: (await codeRulesApi.contract()).code_rules_enabled });
      } catch {
        set({ enabled: null });
      }
    },
    revoke: (sha, reason) => decide('revoke', sha, reason),
    approveAgain: (sha, reason) => decide('approveAgain', sha, reason),
    archive: async (name) => {
      try {
        await codeRulesApi.archive(name);
        await refresh();
      } catch (e) {
        set({ error: message(e) });
      }
    },
    unarchive: async (name) => {
      try {
        await codeRulesApi.unarchive(name);
        await refresh();
      } catch (e) {
        set({ error: message(e) });
      }
    },
    clearRefusal: () => set({ refusal: null }),
    testRefusal: null,
    saveRefusal: null,
    testRule: async (body) => {
      set({ testRefusal: null });
      try {
        return await codeRulesApi.test(body);
      } catch (e) {
        set({ testRefusal: refusalOf(e) });
        return null;
      }
    },
    save: async (body) => {
      set({ saveRefusal: null, notice: null });
      try {
        const out = await codeRulesApi.save(body);
        set({
          notice: out.created
            ? `Saved ${out.name} version ${out.version}; its approval state is ${out.approval_state}.`
            : `Nothing new was stored: this code and its cases are ${out.name} version ${out.version}, whose approval state is ${out.approval_state}.`,
        });
        const { behaviourKey, includeArchived } = get().filter;
        await get().fetchList(behaviourKey, includeArchived);
        await get().open(out.name, out.version);
        return out;
      } catch (e) {
        set({ saveRefusal: refusalOf(e) });
        return null;
      }
    },
    previousVersion: async (name) => {
      try {
        const listed = (await codeRulesApi.list({ includeArchived: true })).items.find((r) => r.name === name);
        return listed?.version ? await codeRulesApi.get(name, listed.version) : null;
      } catch {
        return null;
      }
    },
    approvalStateOf: async (sha) => {
      try {
        return (await codeRulesApi.approvalState(sha)).state;
      } catch {
        return null;
      }
    },
  };
});
