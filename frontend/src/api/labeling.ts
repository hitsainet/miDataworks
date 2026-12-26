// Feature 005's REST calls (FTDD 005 section 5.1). One function per route.
import { api, json } from '@/api/client';
import type {
  ApprovalAccepted,
  CalibrationStatus,
  DecisionTemplate,
  DecisionTemplateCreate,
  HandoffReviewAnswer,
  EndpointTestResult,
  KeepShareResult,
  LabelAgreement,
  LabelPage,
  LabelRun,
  LabelRunList,
  LabelRunStart,
  Plan,
  ProbeList,
  ReproductionLink,
  ReproductionLinkStart,
  ResultDownload,
  Rubric,
  RubricBody,
  RubricCreate,
  RubricExport,
  SampleResult,
} from '@/types/labeling';

const runs = '/api/v1/label-runs';
const enc = encodeURIComponent;

export const labelingApi = {
  templates: () => api<DecisionTemplate[]>('/api/v1/decision-templates'),
  /** ENH-014 PW2 FR-PW2.16: a new template, or the next version of a name. */
  createTemplate: (body: DecisionTemplateCreate) => api<DecisionTemplate>('/api/v1/decision-templates', json('POST', body)),
  /** A `midataworks.decision-template/v1` document, sent as read from the file. */
  importTemplate: (document: unknown) => api<DecisionTemplate>('/api/v1/decision-templates/import', json('POST', document)),
  /** The next version of a template; a null body keeps the source's body. */
  cloneTemplate: (id: string, body: Record<string, unknown> | null) =>
    api<DecisionTemplate>(`/api/v1/decision-templates/${enc(id)}/clone`, json('POST', body === null ? {} : { body })),
  rubrics: () => api<Rubric[]>('/api/v1/rubrics'),
  createRubric: (body: RubricCreate) => api<Rubric>('/api/v1/rubrics', json('POST', body)),
  /** The document is sent as read from the file; the backend validates it before saving. */
  importRubric: (document: unknown) => api<Rubric>('/api/v1/rubrics/import', json('POST', document)),
  cloneRubric: (id: string, body: RubricBody | null) => api<Rubric>(`/api/v1/rubrics/${id}/clone`, json('POST', { body })),
  /** 015 C4: the only in-place change, on an unused rubric (null clears the key). */
  setRubricBehaviour: (id: string, behaviourKey: string | null) =>
    api<Rubric>(`/api/v1/rubrics/${id}`, json('PATCH', { behaviour_key: behaviourKey })),
  exportRubric: (id: string) => api<RubricExport>(`/api/v1/rubrics/${id}/export`),
  probes: () => api<ProbeList>('/api/v1/labeling/probes'),
  testEndpoint: (role: string) => api<EndpointTestResult>(`/api/v1/endpoint-roles/${role}/test`, json('POST')),
  sample: (body: Record<string, unknown>) => api<SampleResult>('/api/v1/labeling/sample', json('POST', body)),
  startKeepShare: (body: Record<string, unknown>) =>
    api<{ job_id: string; room: string }>('/api/v1/labeling/keep-share', json('POST', body)),
  keepShare: (jobId: string) => api<KeepShareResult>(`/api/v1/labeling/keep-share/${jobId}`),
  plan: (body: LabelRunStart) => api<Plan>(`${runs}/plan?request=${encodeURIComponent(JSON.stringify(body))}`),
  start: (body: LabelRunStart) => api<LabelRun | ApprovalAccepted>(runs, json('POST', body)),
  list: (params: { input_version_id?: string; page?: number; include_archived?: boolean; behaviour_key?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.behaviour_key) q.set('behaviour_key', params.behaviour_key);
    if (params.input_version_id) q.set('input_version_id', params.input_version_id);
    if (params.page) q.set('page', String(params.page));
    if (params.include_archived) q.set('include_archived', 'true');
    const qs = q.toString();
    return api<LabelRunList>(qs ? `${runs}?${qs}` : runs);
  },
  get: (id: string) => api<LabelRun>(`${runs}/${id}`),
  labels: (id: string, outcome?: string, page = 1) =>
    api<LabelPage>(`${runs}/${id}/labels?limit=500&page=${page}${outcome ? `&outcome=${encodeURIComponent(outcome)}` : ''}`),
  agreement: (id: string, column?: string | null, positiveValue?: string | null) => {
    const q = new URLSearchParams();
    if (column) q.set('column', column);
    if (positiveValue) q.set('positive_value', positiveValue);
    const qs = q.toString();
    return api<LabelAgreement>(`${runs}/${id}/agreement${qs ? `?${qs}` : ''}`);
  },
  cancel: (id: string) => api<LabelRun>(`${runs}/${id}/cancel`, json('POST')),
  /** ENH-014 PW2 FR-PW2.17: combine completed judge runs over one version, in the order given. */
  aggregate: (runIds: string[]) => api<LabelRun>('/api/v1/label-runs/aggregate', json('POST', { run_ids: runIds })),
  /** FR-PW2.18 (017 FR-017.44): open review queues over a hand-off's disagreements. */
  reviewHandoff: (handoffId: string, body?: { column?: string; positive_value?: string; by?: string[] }) =>
    api<HandoffReviewAnswer>(`/api/v1/label-runs/handoffs/${enc(handoffId)}/review`, json('POST', body)),
  /** FR-PW2.19: a signed link to the run's whole labels table. */
  labelsDownloadUrl: (runId: string) => api<ResultDownload>(`/api/v1/results/labels/${enc(runId)}/download-url`, json('POST', {})),
  /** FR-PW2.19: a signed link to the run's whole agreement table. */
  agreementDownloadUrl: (runId: string) => api<ResultDownload>(`/api/v1/results/agreement/${enc(runId)}/download-url`, json('POST', {})),
  archive: (id: string) => api<LabelRun>(`${runs}/${id}/archive`, json('POST', {})),
  unarchive: (id: string) => api<LabelRun>(`${runs}/${id}/unarchive`, json('POST', {})),
  resume: (id: string) => api<LabelRun>(`${runs}/${id}/resume`, json('POST')),
  rederive: (id: string, body: { threshold_positive: number; threshold_negative: number }) =>
    api<LabelRun>(`${runs}/${id}/rederive`, json('POST', body)),
  createLink: (body: ReproductionLinkStart) => api<ReproductionLink | ApprovalAccepted>('/api/v1/reproduction-links', json('POST', body)),
  /** ENH-014 PW2 FR-PW2.20: an unused link only (a used one is refused `link_in_use`). */
  deleteLink: (id: string) => api<void>(`/api/v1/reproduction-links/${enc(id)}`, json('DELETE')),
  links: (mistudioProbeId: string) =>
    api<{ items: ReproductionLink[] }>(`/api/v1/reproduction-links?mistudio_probe_id=${encodeURIComponent(mistudioProbeId)}`),
  calibrationStatus: (labelerIdentityHash: string) =>
    api<CalibrationStatus>(`/api/v1/calibration-status?labeler=${encodeURIComponent(labelerIdentityHash)}`),
};
