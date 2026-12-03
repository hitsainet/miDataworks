// Feature 009 routes (FTDD 009 section 5.1).
import { api, json } from '@/api/client';
import type {
  AgreementReport,
  AgreementReportIn,
  ChecksResult,
  DetectorSet,
  DetectorSetReread,
  DetectorSetSummary,
  DetectorSetUpdate,
  GroupSendRequest,
  GroupSendStarted,
  LeakageRepairPlan,
  RewardMark,
  ResultsSnapshot,
  RoleIn,
  SendDetail,
  SendStarted,
  SendSummary,
} from '@/types/detectorSets';

const enc = encodeURIComponent;

export const detectorSetsApi = {
  /** ENH-014 PW2 FR-PW2.15: archived sets are left out unless `includeArchived`. */
  list: (behaviourKey?: string, includeArchived = false) =>
    api<{ items: DetectorSetSummary[]; total: number }>(
      `/api/v1/detector-sets?limit=200${includeArchived ? '' : '&archived=false'}${behaviourKey ? `&behaviour_key=${encodeURIComponent(behaviourKey)}` : ''}`,
    ),
  get: (id: string) => api<DetectorSet>(`/api/v1/detector-sets/${enc(id)}`),
  create: (body: { name: string; description?: string; positive_meaning?: string; behaviour_key?: string; roles: RoleIn[]; monitored_ref?: unknown }) =>
    api<DetectorSet>('/api/v1/detector-sets', json('POST', body)),
  update: (id: string, body: DetectorSetUpdate) => api<DetectorSet>(`/api/v1/detector-sets/${enc(id)}`, json('PATCH', body)),
  archive: (id: string) => api<DetectorSet>(`/api/v1/detector-sets/${enc(id)}/archive`, json('POST')),
  /** ENH-014 PW2 D12: the inverse of archive; answers the set with `archived: false`. */
  unarchive: (id: string) => api<DetectorSet>(`/api/v1/detector-sets/${enc(id)}/unarchive`, json('POST')),
  /** ENH-006 G20: take miWorkbench's catalogue's current definition (refused, naming why, without it). */
  rereadDefinition: (id: string) =>
    api<DetectorSetReread>(`/api/v1/detector-sets/${enc(id)}/behaviour-definition/reread`, json('POST')),
  /** The repair D-4 names; records D-4's leakage report when it is the first read at these parameters. */
  planLeakageRepair: (id: string) => api<LeakageRepairPlan>(`/api/v1/detector-sets/${enc(id)}/leakage-repair/plan`, json('POST')),
  /** 017 TD-017.29: several sets of one behaviour under one send. */
  sendGroup: (body: GroupSendRequest) => api<GroupSendStarted>('/api/v1/detector-sets/send', json('POST', body)),
  /** FR-009.52: a probe compared with a judge on the same rows. */
  createAgreementReport: (body: AgreementReportIn) => api<AgreementReport>('/api/v1/agreement-reports', json('POST', body)),
  checks: (id: string) => api<ChecksResult>(`/api/v1/detector-sets/${enc(id)}/checks`, json('POST')),
  send: (id: string, body: { namespace?: string | null; repositories?: Record<string, string>; visibility: 'private' | 'public' }) =>
    api<SendStarted>(`/api/v1/detector-sets/${enc(id)}/send`, json('POST', body)),
  sends: (id: string) => api<{ items: SendSummary[] }>(`/api/v1/detector-sets/${enc(id)}/sends`),
  sendDetail: (sendId: string) => api<SendDetail>(`/api/v1/detector-sends/${enc(sendId)}`),
  resume: (sendId: string) => api<SendStarted>(`/api/v1/detector-sends/${enc(sendId)}/resume`, json('POST')),
  cancel: (sendId: string) => api<{ status: string }>(`/api/v1/detector-sends/${enc(sendId)}/cancel`, json('POST')),
  refresh: (id: string) => api<ResultsSnapshot>(`/api/v1/detector-sets/${enc(id)}/results/refresh`, json('POST')),
  results: (id: string) => api<ResultsSnapshot>(`/api/v1/detector-sets/${enc(id)}/results`),
  markReward: (probeId: string, reason: string) =>
    api<RewardMark>('/api/v1/reward-marks', json('POST', { mistudio_probe_id: probeId, reason })),
};
