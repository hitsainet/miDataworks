// Feature 002's dataset and version calls. Stores call these; components call stores.
import type {
  BuildAccepted,
  BuildRequest,
  CompareReport,
  Dataset,
  DatasetSummary,
  DatasetsMeta,
  Lineage,
  RowHistory,
  ResultDownloadUrl,
  RowPage,
  SplitDownloadUrl,
  Version,
  VersionSummary,
} from '@/types/versions';

import { api, json } from './client';

const q = (params: Record<string, string | number | undefined | null>) => {
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') search.set(k, String(v));
  const s = search.toString();
  return s ? `?${s}` : '';
};

export const datasetsApi = {
  meta: () => api<DatasetsMeta>('/api/v1/datasets/meta'),
  list: (params: { q?: string; target_type?: string; include_archived?: boolean } = {}) =>
    api<{ items: DatasetSummary[]; total: number }>(
      `/api/v1/datasets${q({ ...params, include_archived: params.include_archived ? 'true' : undefined, limit: 200 })}`,
    ),
  archive: (id: string) => api<Dataset>(`/api/v1/datasets/${encodeURIComponent(id)}/archive`, json('POST', {})),
  unarchive: (id: string) => api<Dataset>(`/api/v1/datasets/${encodeURIComponent(id)}/unarchive`, json('POST', {})),
  get: (id: string) => api<Dataset>(`/api/v1/datasets/${encodeURIComponent(id)}`),
  create: (body: { name: string; target_type: string; description?: string }) =>
    api<Dataset>('/api/v1/datasets', json('POST', body)),
  patch: (id: string, body: { target_type?: string; description?: string }) =>
    api<Dataset>(`/api/v1/datasets/${encodeURIComponent(id)}`, json('PATCH', body)),
};

const v = (id: string) => `/api/v1/versions/${encodeURIComponent(id)}`;

export const versionsApi = {
  // order=recent: newest version first across datasets, so a just-built version is never cut off
  // behind 200 older ones sorted by dataset name (novice walk 2026-10-19, finding 5).
  list: (datasetId?: string) => api<{ items: VersionSummary[]; total: number }>(`/api/v1/versions${q({ dataset_id: datasetId, order: 'recent', limit: 200 })}`),
  get: (id: string) => api<Version>(v(id)),
  build: (body: BuildRequest & { recipe_revision_id: string }) => api<Version | BuildAccepted>('/api/v1/versions', json('POST', body)),
  rows: (id: string, params: { split?: string; q?: string; page?: number; limit?: number } = {}) =>
    api<RowPage>(`${v(id)}/rows${q(params)}`),
  history: (id: string, params: { row_key?: string; q?: string }) =>
    api<{ query: string | null; results: RowHistory[] }>(`${v(id)}/rows/history${q(params)}`),
  lineage: (id: string) => api<Lineage>(`${v(id)}/lineage`),
  compare: (id: string, other?: string) => api<CompareReport>(`${v(id)}/compare${q({ with: other })}`),
  verify: (id: string) => api<{ job_id: string }>(`${v(id)}/verify-rebuild`, json('POST')),
  remove: (id: string, reason: string) => api<Version>(v(id), json('DELETE', { reason })),
  // ENH-014 FR-PW2.27: a signed, expiring link to one split; the UI opens its RELATIVE path.
  splitDownloadUrl: (id: string, split: string, body: { format?: 'parquet' | 'jsonl' } = {}) =>
    api<SplitDownloadUrl>(`${v(id)}/splits/${encodeURIComponent(split)}/download-url`, json('POST', body)),
  // ENH-014 FR-PW2.28: a signed link to a behaviour version's whole census or proof table (JSON Lines).
  censusDownloadUrl: (id: string) =>
    api<ResultDownloadUrl>(`/api/v1/results/census/${encodeURIComponent(id)}/download-url`, json('POST', {})),
  proofDownloadUrl: (id: string) =>
    api<ResultDownloadUrl>(`/api/v1/results/proof/${encodeURIComponent(id)}/download-url`, json('POST', {})),
};
