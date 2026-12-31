// Minimal-pair chains (009; operator decision 2026-10-07). The server advances a chain; the screen
// re-reads running chains on a timer and shows each stage, the stage a chain stopped at and why.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { minimalPairsApi } from '@/api/minimalPairs';
import type { ChainCreate, MinimalPairChain, MinimalPairChainPlan } from '@/types/minimalPairs';

export interface ChainRefusal {
  code: string;
  message: string;
}

interface MinimalPairsState {
  chains: MinimalPairChain[];
  refusal: ChainRefusal | null;
  error: string | null;
  /** ENH-014 PW2 FR-PW2.13: the last plan that passed, and the exact body it was made for. */
  plan: MinimalPairChainPlan | null;
  planFor: string | null;
  /** A dry run (`POST /minimal-pair-chains/plan`): every refusal, the generation plan and the judge. */
  planChain: (body: ChainCreate) => Promise<boolean>;
  /** `quiet`: the screen's own poll (hooks/useListPoll), which neither shows nor clears an error. */
  loadChains: (opts?: { quiet?: boolean }) => Promise<void>;
  startChain: (body: ChainCreate) => Promise<MinimalPairChain | null>;
  resumeChain: (id: string) => Promise<void>;
  cancelChain: (id: string) => Promise<void>;
}

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

function replace(list: MinimalPairChain[], chain: MinimalPairChain): MinimalPairChain[] {
  return list.some((c) => c.id === chain.id) ? list.map((c) => (c.id === chain.id ? chain : c)) : [chain, ...list];
}

export const useMinimalPairsStore = create<MinimalPairsState>((set, get) => ({
  chains: [],
  refusal: null,
  error: null,
  plan: null,
  planFor: null,
  planChain: async (body) => {
    set({ plan: null, planFor: null, refusal: null });
    try {
      const plan = await minimalPairsApi.plan(body);
      set({ plan, planFor: JSON.stringify(body), error: null });
      return true;
    } catch (e) {
      if (e instanceof ApiError) set({ refusal: { code: e.code, message: e.message } });
      else set({ error: message(e) });
      return false;
    }
  },
  loadChains: async (opts) => {
    const quiet = opts?.quiet === true;
    try {
      const page = await minimalPairsApi.list();
      set(quiet ? { chains: page.items } : { chains: page.items, error: null });
    } catch (e) {
      if (!quiet) set({ error: message(e) });
    }
  },
  startChain: async (body) => {
    try {
      const chain = await minimalPairsApi.start(body);
      set({ chains: replace(get().chains, chain), refusal: null, error: null, plan: null, planFor: null });
      return chain;
    } catch (e) {
      if (e instanceof ApiError) set({ refusal: { code: e.code, message: e.message } });
      else set({ error: message(e) });
      return null;
    }
  },
  resumeChain: async (id) => {
    try {
      const chain = await minimalPairsApi.resume(id);
      set({ chains: replace(get().chains, chain), error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  cancelChain: async (id) => {
    try {
      const chain = await minimalPairsApi.cancel(id);
      set({ chains: replace(get().chains, chain), error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
}));
