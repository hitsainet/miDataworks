// Feature 026 (J-Lens sets): every /api/v1/jlens route, one function each.
import { api, json } from '@/api/client';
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
  runTokenCheck: (versionId: string) => api<TokenCheckAnswer>(`${base}/sets/${enc(versionId)}/token-check`, json('POST')),
  readTokenCheck: (versionId: string) => api<TokenCheckAnswer>(`${base}/sets/${enc(versionId)}/token-check`),
  buildWatchlistCalibration: (body: WatchlistCalibrationRequest) =>
    api<WatchlistCalibrationAnswer>(`${base}/watchlist-calibration-sets`, json('POST', body)),
  buildControlVocabulary: (body: ControlVocabularyRequest) =>
    api<ControlVocabularyAnswer>(`${base}/control-vocabularies`, json('POST', body)),
  importAnnotationFeatures: (body: AnnotationFeaturesRequest) =>
    api<AnnotationBuildAnswer>(`${base}/annotation-features`, json('POST', body)),
  startAnnotationJudging: (body: AnnotationJudgingRequest) =>
    api<AnnotationJudgingAnswer>(`${base}/annotation-runs`, json('POST', body)),
  createAnnotationQueues: (body: AnnotationQueuesRequest) =>
    api<AnnotationQueuesAnswer>(`${base}/annotation-queues`, json('POST', body)),
  buildAnnotationLabels: (body: AnnotationLabelsRequest) =>
    api<AnnotationBuildAnswer>(`${base}/annotation-labels`, json('POST', body)),
};
