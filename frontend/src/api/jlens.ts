// Feature 026 (J-Lens sets): every /api/v1/jlens route, one function each.
import { api, json } from '@/api/client';
import type {
  FitCorpusBuild,
  FitCorpusPlan,
  FitCorpusRequest,
  JlensSendAnswer,
  JlensSetDetail,
  JlensSetSummary,
  OverlapRunAnswer,
} from '@/types/jlens';

const base = '/api/v1/jlens';
const enc = encodeURIComponent;

export const jlensApi = {
  planFitCorpus: (body: FitCorpusRequest) => api<FitCorpusPlan>(`${base}/fit-corpus/plan`, json('POST', body)),
  buildFitCorpus: (body: FitCorpusRequest) => api<FitCorpusBuild>(`${base}/fit-corpus`, json('POST', body)),
  runOverlap: (fitVersionId: string, evalVersionIds: string[]) =>
    api<OverlapRunAnswer>(`${base}/overlap`, json('POST', { fit_version_id: fitVersionId, eval_version_ids: evalVersionIds })),
  listSets: () => api<{ items: JlensSetSummary[] }>(`${base}/sets?page=1&limit=100`),
  getSet: (versionId: string) => api<JlensSetDetail>(`${base}/sets/${enc(versionId)}`),
  send: (versionId: string) => api<JlensSendAnswer>(`${base}/sets/${enc(versionId)}/send`, json('POST')),
};
