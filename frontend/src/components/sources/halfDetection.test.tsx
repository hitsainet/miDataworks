// Operator, 2026-12-29: on the Datasets screen, clicking the source "midataworks.annotation-features/v1
// (64 rows)" replaced the page with "Something went wrong". The J-Lens annotation-features import
// stored a half detection ({text_columns, label_columns}); the drawer's DetectionPanel read
// detection.reasons.filter and detection.chat_format.replace on it and threw. The answer below is
// the live source detail's shape (2026-12-29), driven through the screen inside the app's boundary.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';

import ErrorBoundary from '@/components/common/ErrorBoundary';
import { DatasetsPanel } from '@/components/panels/DatasetsPanel';
import { getPanel } from '@/config/panels';
import { useSourcesStore } from '@/stores/sourcesStore';
import { mockFetch } from '@/test/fetchMock';
import { META } from '@/test/fixtures001';
import type { SourceDetail, SourceSummary } from '@/types/sources';

const SUMMARY: SourceSummary = {
  id: '54f2aed2-0641-4071-9f94-a0c72ab93b49',
  kind: 'upload',
  state: 'ready',
  display_name: 'midataworks.annotation-features/v1 (64 rows)',
  repo_id: null,
  config: null,
  split_selection: null,
  requested_ref: null,
  resolved_commit: null,
  content_hash: 'b66fef3c42eac5b2b149fb81f5cb22408df68613a1c423c738c8d6f310f96cd1',
  licence_display: 'not stated',
  licence_origin: 'none',
  gated: null,
  token_tier: null,
  rows: 64,
  splits: ['features'],
  suggested_target: null,
  import_job_id: null,
  created_by: 'agent:dataworks-mcp',
  created_at: '2026-12-26T11:31:42.286944Z',
  ready_at: '2026-12-26T11:31:42.312767Z',
} as SourceSummary;

const HALF: SourceDetail = {
  ...SUMMARY,
  files: [
    {
      split: 'features',
      path: `sources/${SUMMARY.id}/features.parquet`,
      rows: 64,
      bytes: 11157,
      sha256: '42106a406354a8c4a3b8ae33c477ef17917200bb7c73733240d2a7ad18e53f95',
      columns: [{ name: 'feature_id', type: 'string' }, { name: 'existing_label', type: 'string' }, { name: 'layer', type: 'int64' }],
      original_name: null,
      original_sha256: null,
    },
  ],
  licence: { raw: null, display: 'not stated', origin: 'none', gated: null, redistribution: null, terms_status: 'not recorded', history: [] },
  // Exactly what the import stored: nothing but the two column lists.
  detection: { text_columns: ['existing_label'], label_columns: [] },
  library_versions: { pyarrow: '26.0.0' },
  error: null,
  deleted_by: null,
  deleted_at: null,
} as SourceDetail;

const initial = useSourcesStore.getState();
beforeEach(() => useSourcesStore.setState({ ...initial, imports: {}, sources: [], selected: null, meta: META, preview: null, previewStatus: 'idle' }, true));

describe('a source stored with a half detection', () => {
  it('opens its drawer from the Datasets screen instead of the error page', async () => {
    mockFetch({
      'GET /api/v1/datasets': { items: [], total: 0, page: 1, limit: 50 },
      'GET /api/v1/sources/meta': META,
      'GET /api/v1/sources': { items: [SUMMARY], total: 1, page: 1, limit: 100 },
      [`GET /api/v1/sources/${SUMMARY.id}`]: HALF,
    });
    await act(async () => {
      render(
        <ErrorBoundary>
          <DatasetsPanel panel={getPanel('datasets')} />
        </ErrorBoundary>,
      );
    });
    const name = await screen.findByRole('button', { name: `Open source ${SUMMARY.display_name}` });
    fireEvent.click(name);
    const drawer = await screen.findByTestId('source-drawer');
    expect(screen.queryByText('Something went wrong')).toBeNull();
    const detection = within(drawer).getByTestId('detection-panel');
    expect(within(detection).getByText('existing_label')).toBeInTheDocument();
    expect(within(detection).getAllByText('not recorded').length).toBeGreaterThan(0);
    await waitFor(() => expect(within(drawer).getByText('Build a version from this source')).toBeInTheDocument());
  });
});
