// ENH-014 PW2 FR-PW2.21: "Compare with a label column" on a calibration set's card, through the real
// panel, store and API client. One request with the form's exact body; every figure names its n.
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CalibrationPanel } from '@/components/panels/CalibrationPanel';
import { getPanel } from '@/config/panels';
import { useCalibrationStore } from '@/stores/calibrationStore';
import { mockFetch } from '@/test/fetchMock';
import { QH } from '@/test/fixtures006';

import { agreementText } from './LabelAgreementCompare';

const SET = { id: 'cs_1', version_id: 'v1', question: 'Is it humorous?', question_hash: QH, label_set: ['yes', 'no'], source_kind: 'imported', counts: { labeled: 128 }, ratings_sorted: null, licence_class: 'private_only', created_by: 'Ada', created_at: '' };
const fig = (rows: number, agree: number, lo: number, hi: number) => ({ rows, agree, agreement: agree / rows, ci_low: lo, ci_high: hi });
const ANSWER = {
  calibration_set_id: 'cs_1', version_id: 'v7', split: 'test', label_column: 'is_funny', positive_value: 'true', human_positive: 'yes', by: ['genre'], exclude: {},
  labelled_rows: 128, labelled_rows_found: 120, labelled_rows_not_found: 8, rows_read: 120, rows_excluded: 0, rows_no_value: 2,
  column_values: { true: 60, false: 58 },
  overall: { ...fig(118, 100, 0.77, 0.9), column_yes: fig(60, 55, 0.82, 0.96), column_no: fig(58, 45, 0.65, 0.86) },
  strata: [{ ...fig(40, 30, 0.6, 0.86), column_yes: fig(20, 16, 0.58, 0.92), column_no: fig(20, 14, 0.48, 0.85), values: { genre: 'news' } }],
  strata_total: 3, strata_truncated: true, note: 'Rows the column leaves empty are left out.',
};

function routes(extra: Record<string, unknown> = {}) {
  return mockFetch({
    'GET /api/v1/calibration-records': { items: [], total: 0 },
    'GET /api/v1/calibration-sets': { items: [SET], total: 1 },
    'GET /api/v1/review-queues': { items: [], total: 0 },
    ...extra,
  });
}

beforeEach(() => useCalibrationStore.setState({ records: [], sets: [], labelAgreements: {}, labelAgreementError: null, error: null }));
afterEach(() => vi.unstubAllGlobals());

describe('FR-PW2.21 Compare a calibration set with a label column', () => {
  it('sends one POST with the version, column, positive value and split; the figures render with their n', async () => {
    const { calls } = routes({ 'POST /api/v1/calibration-sets/cs_1/label-agreement': ANSWER });
    render(<CalibrationPanel panel={getPanel('calibration')} />);
    const card = await screen.findByTestId('calibration-set-cs_1');
    fireEvent.click(within(card).getByRole('button', { name: 'Compare with a label column' }));
    expect(screen.getByLabelText('Compared version ID')).toHaveValue('v1');
    const go = screen.getByRole('button', { name: 'Compare the labels' });
    expect(go).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Compared version ID'), { target: { value: 'v7' } });
    fireEvent.change(screen.getByLabelText('Compared label column'), { target: { value: 'is_funny' } });
    fireEvent.change(screen.getByLabelText('Compared positive value'), { target: { value: 'true' } });
    fireEvent.change(screen.getByLabelText('Compared split'), { target: { value: 'test' } });
    fireEvent.click(go);
    const result = await screen.findByTestId('label-agreement-result');
    const posts = calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/calibration-sets/cs_1/label-agreement');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ version_id: 'v7', label_column: 'is_funny', positive_value: 'true', split: 'test' });
    expect(screen.getByTestId('label-agreement-overall')).toHaveTextContent('Overall: 84.7% [0.770, 0.900] (95% Wilson interval), 100 of 118 rows agree.');
    expect(result).toHaveTextContent('Where is_funny = true: 91.7% [0.820, 0.960] (95% Wilson interval), 55 of 60 rows agree.');
    expect(result).toHaveTextContent('120 of 128 human-labelled rows found in version v7 split test');
    expect(screen.getByTestId('label-agreement-strata')).toHaveTextContent('genre news: 75.0%');
    expect(screen.getByTestId('label-agreement-strata')).toHaveTextContent('2 more strata not shown');
  });

  it('leaves the split out when none is given, and shows a refusal naming the column', async () => {
    const { calls } = routes({
      'POST /api/v1/calibration-sets/cs_1/label-agreement': () => ({ status: 404, json: { error: { code: 'column_not_found', message: "Version v1 has no column 'is_funy'.", details: {} } } }),
    });
    render(<CalibrationPanel panel={getPanel('calibration')} />);
    fireEvent.click(within(await screen.findByTestId('calibration-set-cs_1')).getByRole('button', { name: 'Compare with a label column' }));
    fireEvent.change(screen.getByLabelText('Compared label column'), { target: { value: 'is_funy' } });
    fireEvent.change(screen.getByLabelText('Compared positive value'), { target: { value: 'true' } });
    fireEvent.click(screen.getByRole('button', { name: 'Compare the labels' }));
    expect(await screen.findByTestId('label-agreement-refusal')).toHaveTextContent("no column 'is_funy'");
    expect(calls.filter((c) => c.method === 'POST')[0].body).toEqual({ version_id: 'v1', label_column: 'is_funy', positive_value: 'true' });
  });

  it('names the sample when there is nothing to compare', () => {
    expect(agreementText({ rows: 0, agree: 0, agreement: null, ci_low: null, ci_high: null })).toBe('no rows to compare (n = 0)');
  });
});
