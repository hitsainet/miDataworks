// Label runs (FTDD 005 section 7.2): the list, runs by id, and the events of a followed run. The
// socket subscription and the polling fallback live in hooks/useLabelRun.ts.
import { isBehaviourKey } from '@/components/behaviour/Behaviour017';
import { create } from 'zustand';

import { labelingApi } from '@/api/labeling';
import { ApiError } from '@/api/client';
import { formRefusal } from '@/api/refusal';
import type { FormRefusal } from '@/api/refusal';
import type { HandoffReviewAnswer, Label, LabelRun } from '@/types/labeling';

export interface LiveProgress {
  rows_done: number;
  rows_total: number;
  rows_per_second: number | null;
  eta_seconds: number | null;
  counts: Record<string, number>;
}

interface LabelRunsState {
  list: LabelRun[];
  byId: Record<string, LabelRun>;
  labels: Record<string, Label[]>;
  live: Record<string, LiveProgress>;
  selectedId: string | null;
  error: string | null;
  /** The list's "Show archived" toggle; archived runs are left out until it is on. */
  includeArchived: boolean;
  setIncludeArchived: (value: boolean) => Promise<void>;
  /** 017 FR-017.53: only one behaviour's runs when set. */
  behaviourKey: string;
  setBehaviourKey: (key: string) => Promise<void>;
  archiveRun: (id: string) => Promise<void>;
  unarchiveRun: (id: string) => Promise<void>;
  /** `quiet`: the page's own poll (hooks/useListPoll), which neither shows nor clears an error. */
  fetchRuns: (opts?: { quiet?: boolean }) => Promise<void>;
  fetchRun: (id: string) => Promise<LabelRun | null>;
  fetchLabels: (id: string) => Promise<void>;
  selectRun: (id: string | null) => void;
  cancelRun: (id: string) => Promise<void>;
  resumeRun: (id: string) => Promise<void>;
  rederiveRun: (id: string, positive: number, negative: number) => Promise<LabelRun | null>;
  applyEvent: (runId: string, event: string, data: Record<string, unknown>) => void;
  // --- ENH-014 PW2 ---------------------------------------------------------------------------
  /** FR-PW2.17: combine the judge runs, in this order; the new run opens. */
  aggregateRuns: (runIds: string[]) => Promise<LabelRun | null>;
  aggregateError: FormRefusal | null;
  /** FR-PW2.18: the queues a hand-off's review opened, by hand-off id, and the last refusal. */
  handoffReviews: Record<string, HandoffReviewAnswer>;
  handoffError: { handoffId: string; refusal: FormRefusal } | null;
  reviewDisagreements: (handoffId: string) => Promise<HandoffReviewAnswer | null>;
  /** FR-PW2.19: mint a signed link and open its RELATIVE path on this origin (never `url`). */
  downloadTable: (kind: 'labels' | 'agreement', runId: string) => Promise<boolean>;
  downloadError: { runId: string; refusal: FormRefusal } | null;
}

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export const useLabelRunsStore = create<LabelRunsState>((set, get) => ({
  list: [],
  byId: {},
  labels: {},
  live: {},
  selectedId: null,
  error: null,
  aggregateError: null,
  handoffReviews: {},
  handoffError: null,
  downloadError: null,
  behaviourKey: '',
  setBehaviourKey: async (key) => {
    set({ behaviourKey: key });
    if (key === '' || isBehaviourKey(key)) await get().fetchRuns();
  },
  includeArchived: false,
  setIncludeArchived: async (value) => {
    set({ includeArchived: value });
    await get().fetchRuns();
  },
  archiveRun: async (id) => {
    try {
      const run = await labelingApi.archive(id);
      set((s) => ({ byId: { ...s.byId, [id]: run }, error: null }));
    } catch (e) {
      set({ error: message(e) });
      return;
    }
    await get().fetchRuns();
  },
  unarchiveRun: async (id) => {
    try {
      const run = await labelingApi.unarchive(id);
      set((s) => ({ byId: { ...s.byId, [id]: run }, error: null }));
    } catch (e) {
      set({ error: message(e) });
      return;
    }
    await get().fetchRuns();
  },
  fetchRuns: async (opts) => {
    const quiet = opts?.quiet === true;
    const key = get().behaviourKey;
    const archived = get().includeArchived;
    try {
      const page = await labelingApi.list({
        include_archived: archived,
        behaviour_key: key && isBehaviourKey(key) ? key : undefined,
      });
      // A poll answered after a filter changed is for the other list; drop it.
      if (quiet && (get().behaviourKey !== key || get().includeArchived !== archived)) return;
      set((s) => ({
        list: page.items,
        byId: { ...s.byId, ...Object.fromEntries(page.items.map((r) => [r.id, r])) },
        ...(quiet ? {} : { error: null }),
      }));
    } catch (e) {
      if (!quiet) set({ error: message(e) });
    }
  },
  fetchRun: async (id) => {
    try {
      const run = await labelingApi.get(id);
      set((s) => ({ byId: { ...s.byId, [id]: run }, list: s.list.map((r) => (r.id === id ? run : r)) }));
      return run;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  fetchLabels: async (id) => {
    try {
      const page = await labelingApi.labels(id);
      set((s) => ({ labels: { ...s.labels, [id]: page.items } }));
    } catch (e) {
      set({ error: message(e) });
    }
  },
  selectRun: (id) => set({ selectedId: id }),
  cancelRun: async (id) => {
    try {
      const run = await labelingApi.cancel(id);
      set((s) => ({ byId: { ...s.byId, [id]: run }, list: s.list.map((r) => (r.id === id ? run : r)), error: null }));
    } catch (e) {
      set({ error: message(e) });
    }
  },
  resumeRun: async (id) => {
    try {
      const run = await labelingApi.resume(id);
      set((s) => ({ byId: { ...s.byId, [id]: run }, list: s.list.map((r) => (r.id === id ? run : r)), error: null }));
    } catch (e) {
      set({ error: message(e) });
    }
  },
  rederiveRun: async (id, positive, negative) => {
    try {
      const child = await labelingApi.rederive(id, { threshold_positive: positive, threshold_negative: negative });
      set((s) => ({ list: [child, ...s.list], byId: { ...s.byId, [child.id]: child }, selectedId: child.id, error: null }));
      return child;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  applyEvent: (runId, event, data) => {
    if (event === 'label_run:progress') {
      set((s) => ({ live: { ...s.live, [runId]: data as unknown as LiveProgress } }));
      return;
    }
    // completed / failed / cancelled: the run record is the truth; read it.
    void get().fetchRun(runId);
  },
  aggregateRuns: async (runIds) => {
    set({ aggregateError: null });
    try {
      const child = await labelingApi.aggregate(runIds);
      set((s) => ({ list: [child, ...s.list.filter((r) => r.id !== child.id)], byId: { ...s.byId, [child.id]: child }, selectedId: child.id }));
      return child;
    } catch (e) {
      set({ aggregateError: formRefusal(e) });
      return null;
    }
  },
  reviewDisagreements: async (handoffId) => {
    set({ handoffError: null });
    try {
      const answer = await labelingApi.reviewHandoff(handoffId);
      set((s) => ({ handoffReviews: { ...s.handoffReviews, [handoffId]: answer } }));
      return answer;
    } catch (e) {
      set({ handoffError: { handoffId, refusal: formRefusal(e) } });
      return null;
    }
  },
  downloadTable: async (kind, runId) => {
    set({ downloadError: null });
    try {
      const link = kind === 'labels' ? await labelingApi.labelsDownloadUrl(runId) : await labelingApi.agreementDownloadUrl(runId);
      // The path is on this page's own origin; `url` may name a host the browser cannot reach
      // (PUBLIC_API_URL set to another address, services/split_download.py).
      window.open(link.path, '_blank', 'noopener');
      return true;
    } catch (e) {
      set({ downloadError: { runId, refusal: formRefusal(e) } });
      return false;
    }
  },
}));
