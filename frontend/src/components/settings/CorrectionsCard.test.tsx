import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { mockFetch } from '@/test/fetchMock';

import { CorrectionsCard } from './CorrectionsCard';

const item = {
  kind: 'calibration_record',
  id: 'cr_1',
  title: 'Calibration record cr_1',
  fix_ids: ['DW-027-F01'],
  computed_with: 'dw.calibration/v1',
  current: 'dw.calibration/v2',
  label: 'Computed before ENH-018 fix DW-027-F01. No calibration gate was measured. Re-run: Calibration → record → Compute again.',
  action: { ui_path: 'Calibration → record → Compute again', mcp_tool: 'dataworks_compute_calibration', mcp_args: {} },
  created_at: '2026-12-01T00:00:00Z',
};

describe('CorrectionsCard', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('lists each computed-before result with its label and both actions', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/math-fixes/reruns': { items: [item], counts_by_kind: { calibration_record: 1, leakage_report: 0 }, total: 1, page: 1, limit: 50 },
    });
    render(<CorrectionsCard />);
    const row = await screen.findByTestId('correction-item');
    expect(row).toHaveTextContent('Computed before ENH-018 fix DW-027-F01');
    expect(row).toHaveTextContent('In the app: Calibration → record → Compute again');
    expect(row).toHaveTextContent('dataworks_compute_calibration');
    expect(screen.getByTestId('corrections-counts')).toHaveTextContent('1 result to compute again: calibration record 1.');
    expect(calls).toEqual([{ method: 'GET', path: '/api/v1/math-fixes/reruns?page=1&limit=50', body: undefined }]);
  });

  it('says when nothing needs computing again', async () => {
    mockFetch({ 'GET /api/v1/math-fixes/reruns': { items: [], counts_by_kind: {}, total: 0, page: 1, limit: 50 } });
    render(<CorrectionsCard />);
    expect(await screen.findByTestId('corrections-none')).toHaveTextContent('Nothing to compute again');
  });

  it('shows a refusal instead of an empty list', async () => {
    mockFetch({});
    render(<CorrectionsCard />);
    expect(await screen.findByRole('alert')).toHaveTextContent('The list cannot be read');
  });
});
