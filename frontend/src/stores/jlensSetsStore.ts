// Feature 026 (J-Lens sets): the shelf, the fitting corpus's plan and build, the overlap check and
// the send. A refusal is kept with its code and details, never folded into a generic error.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { jlensApi } from '@/api/jlens';
import type {
  FitCorpusBuild,
  FitCorpusPlan,
  FitCorpusRequest,
  JlensSendAnswer,
  JlensSetDetail,
  JlensSetSummary,
  OverlapRunAnswer,
} from '@/types/jlens';

export interface JlensRefusal {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

interface JlensSetsState {
  sets: JlensSetSummary[];
  detail: Record<string, JlensSetDetail>;
  plan: FitCorpusPlan | null;
  built: FitCorpusBuild | null;
  overlap: OverlapRunAnswer | null;
  sent: Record<string, JlensSendAnswer>;
  refusal: JlensRefusal | null;
  loadSets: () => Promise<void>;
  loadSet: (versionId: string) => Promise<void>;
  planFitCorpus: (body: FitCorpusRequest) => Promise<boolean>;
  buildFitCorpus: (body: FitCorpusRequest) => Promise<boolean>;
  runOverlap: (fitVersionId: string, evalVersionIds: string[]) => Promise<boolean>;
  send: (versionId: string) => Promise<boolean>;
}

function refusalOf(e: unknown): JlensRefusal {
  if (e instanceof ApiError) return { code: e.code, message: e.message, details: e.details };
  return { code: 'error', message: e instanceof Error ? e.message : String(e), details: {} };
}

export const useJlensSetsStore = create<JlensSetsState>((set, get) => ({
  sets: [],
  detail: {},
  plan: null,
  built: null,
  overlap: null,
  sent: {},
  refusal: null,
  loadSets: async () => {
    try {
      const page = await jlensApi.listSets();
      set({ sets: page.items });
    } catch (e) {
      set({ refusal: refusalOf(e) });
    }
  },
  loadSet: async (versionId) => {
    try {
      const detail = await jlensApi.getSet(versionId);
      set({ detail: { ...get().detail, [versionId]: detail } });
    } catch (e) {
      set({ refusal: refusalOf(e) });
    }
  },
  planFitCorpus: async (body) => {
    set({ plan: null, built: null, refusal: null });
    try {
      set({ plan: await jlensApi.planFitCorpus(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  buildFitCorpus: async (body) => {
    set({ built: null, refusal: null });
    try {
      set({ built: await jlensApi.buildFitCorpus(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  runOverlap: async (fitVersionId, evalVersionIds) => {
    set({ overlap: null, refusal: null });
    try {
      set({ overlap: await jlensApi.runOverlap(fitVersionId, evalVersionIds) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  send: async (versionId) => {
    set({ refusal: null });
    try {
      const answer = await jlensApi.send(versionId);
      set({ sent: { ...get().sent, [versionId]: answer } });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
}));
