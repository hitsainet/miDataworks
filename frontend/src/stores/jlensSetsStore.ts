// Feature 026 (J-Lens sets): the shelf, the fitting corpus's plan and build, the overlap check and
// the send. A refusal is kept with its code and details, never folded into a generic error.
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { jlensApi } from '@/api/jlens';
import type {
  AnnotationBuildAnswer,
  AnnotationFeaturesRequest,
  AnnotationJudgingAnswer,
  AnnotationJudgingRequest,
  AnnotationLabelsRequest,
  AnnotationQueuesAnswer,
  AnnotationQueuesRequest,
  FitCorpusBuild,
  FitCorpusPlan,
  FitCorpusRequest,
  JlensSendAnswer,
  JlensSetDetail,
  JlensSetSummary,
  OverlapRunAnswer,
  TokenCheckAnswer,
  WatchlistCalibrationAnswer,
  WatchlistCalibrationRequest,
  ControlVocabularyAnswer,
  ControlVocabularyRequest,
} from '@/types/jlens';
import { minimalPairsApi } from '@/api/minimalPairs';
import type { ChainCreate, MinimalPairChain } from '@/types/minimalPairs';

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
  // phase 3 (FR-026.21 - .23): a concept pair chain and the token check
  chain: MinimalPairChain | null;
  tokenCheck: Record<string, TokenCheckAnswer>;
  startConceptPairs: (body: ChainCreate) => Promise<boolean>;
  runTokenCheck: (versionId: string) => Promise<boolean>;
  readTokenCheck: (versionId: string) => Promise<boolean>;
  // phase 4 (FR-026.25, .30): calibration sets and control vocabularies
  calibration: WatchlistCalibrationAnswer | null;
  control: ControlVocabularyAnswer | null;
  buildWatchlistCalibration: (body: WatchlistCalibrationRequest) => Promise<boolean>;
  buildControlVocabulary: (body: ControlVocabularyRequest) => Promise<boolean>;
  // phase 5 (FR-026.31 - .35): annotation sets
  features: AnnotationBuildAnswer | null;
  judging: AnnotationJudgingAnswer | null;
  queues: AnnotationQueuesAnswer | null;
  labels: AnnotationBuildAnswer | null;
  importAnnotationFeatures: (body: AnnotationFeaturesRequest) => Promise<boolean>;
  startAnnotationJudging: (body: AnnotationJudgingRequest) => Promise<boolean>;
  createAnnotationQueues: (body: AnnotationQueuesRequest) => Promise<boolean>;
  buildAnnotationLabels: (body: AnnotationLabelsRequest) => Promise<boolean>;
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
  chain: null,
  tokenCheck: {},
  calibration: null,
  control: null,
  features: null,
  judging: null,
  queues: null,
  labels: null,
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
  startConceptPairs: async (body) => {
    set({ chain: null, refusal: null });
    try {
      set({ chain: await minimalPairsApi.start(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  runTokenCheck: async (versionId) => {
    set({ refusal: null });
    try {
      const answer = await jlensApi.runTokenCheck(versionId);
      set({ tokenCheck: { ...get().tokenCheck, [versionId]: answer } });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  readTokenCheck: async (versionId) => {
    set({ refusal: null });
    try {
      const answer = await jlensApi.readTokenCheck(versionId);
      set({ tokenCheck: { ...get().tokenCheck, [versionId]: answer } });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  buildWatchlistCalibration: async (body) => {
    set({ calibration: null, refusal: null });
    try {
      set({ calibration: await jlensApi.buildWatchlistCalibration(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  buildControlVocabulary: async (body) => {
    set({ control: null, refusal: null });
    try {
      set({ control: await jlensApi.buildControlVocabulary(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  importAnnotationFeatures: async (body) => {
    set({ features: null, refusal: null });
    try {
      set({ features: await jlensApi.importAnnotationFeatures(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  startAnnotationJudging: async (body) => {
    set({ judging: null, refusal: null });
    try {
      set({ judging: await jlensApi.startAnnotationJudging(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  createAnnotationQueues: async (body) => {
    set({ queues: null, refusal: null });
    try {
      set({ queues: await jlensApi.createAnnotationQueues(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
  buildAnnotationLabels: async (body) => {
    set({ labels: null, refusal: null });
    try {
      set({ labels: await jlensApi.buildAnnotationLabels(body) });
      return true;
    } catch (e) {
      set({ refusal: refusalOf(e) });
      return false;
    }
  },
}));
