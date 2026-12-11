// ENH-014 PW2 (FR-PW2.16 to FR-PW2.19, and the UI half of FR-PW2.20): label-run and labeling actions
// through the real panels, stores and API client over the fetch stub. Each test asserts the method,
// path and exact body of exactly one request.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LabelRunsPanel } from '@/components/panels/LabelRunsPanel';
import { getPanel } from '@/config/panels';
import { useLabelRunsStore } from '@/stores/labelRunsStore';
import { useLabelingStore } from '@/stores/labelingStore';
import { useReviewStore } from '@/stores/reviewStore';
import { mockFetch } from '@/test/fetchMock';
import LINK from '@/test/captured009/reproduction_link.json';
import REFUSAL from '@/test/captured009/reproduction_refusal.json';
import { TEMPLATE, run } from '@/test/fixtures005';
import type { DecisionTemplate, ReproductionLink, ReproductionRefusal } from '@/types/labeling';

import { LinkList, ReproductionRefusalBlock } from './LinkEvaluation';

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => {
  const hits = calls.filter((c) => c.method === method && c.path === path);
  expect(hits).toHaveLength(1);
  return hits[0];
};
const refusal = (status: number, code: string, message: string) => () => ({ status, json: { error: { code, message, details: {} } } });

const LIST = (items: unknown[]) => ({ items, total: items.length, page: 1, limit: 50 });

beforeEach(() => {
  useLabelRunsStore.setState({ list: [], byId: {}, labels: {}, live: {}, selectedId: null, error: null, includeArchived: false, behaviourKey: '', aggregateError: null, handoffReviews: {}, handoffError: null, downloadError: null });
  useLabelingStore.setState({ templates: [], rubrics: [], templateError: null, links: [], linksError: null, error: null });
  window.history.replaceState(null, '', '#/label-runs');
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('FR-PW2.16 Decision-template library', () => {
  const BODY = {
    kind: 'openai_scoring', variant: 'completions', render: 'jev.noul_bare_v1', input_fields: ['text'], label_set: ['false', 'true'],
    positive_class: 'true', decision_kind: 'noul', verbalizer_ids: [1, 2], slots: { noul: [0, 1] }, bias: [0, 0], temperature: { noul: 1 },
    bound_model_id: 'JEV-9B-decision',
  };
  const saved = (over: Partial<DecisionTemplate>): DecisionTemplate => ({ ...TEMPLATE, id: 'dt_new', ...over });

  async function openLibrary(extra: Record<string, unknown> = {}) {
    const fetched = mockFetch({ 'GET /api/v1/label-runs': LIST([]), 'GET /api/v1/decision-templates': [TEMPLATE], 'GET /api/v1/rubrics': [], ...extra });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    fireEvent.click(screen.getByRole('button', { name: 'Decision templates' }));
    await screen.findByText('jev/noul-bare-v1@1');
    return fetched;
  }

  it('New template sends one POST with the name and the body as typed', async () => {
    const { calls } = await openLibrary({ 'POST /api/v1/decision-templates': () => ({ status: 201, json: saved({ name: 'jev/tone', ref: 'jev/tone@1' }) }) });
    fireEvent.click(screen.getByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Template name'), { target: { value: 'jev/tone' } });
    fireEvent.change(screen.getByLabelText('Template body'), { target: { value: JSON.stringify(BODY) } });
    expect(screen.getByTestId('template-form')).toHaveTextContent('refused when it starts, not here');
    fireEvent.click(screen.getByRole('button', { name: 'Save template' }));
    expect(await screen.findByTestId('template-notice')).toHaveTextContent('Saved jev/tone@1');
    expect(only(calls, 'POST', '/api/v1/decision-templates').body).toEqual({ name: 'jev/tone', body: BODY });
  });

  it('a body that is not JSON is refused before any request; a backend refusal shows its field problems', async () => {
    const { calls } = await openLibrary({
      'POST /api/v1/decision-templates': () => ({ status: 422, json: { error: { code: 'VALIDATION_ERROR', message: 'The request is not valid.', details: { errors: [{ loc: ['body', 'body', 'openai_scoring', 'render'], msg: 'Field required' }] } } } }),
    });
    fireEvent.click(screen.getByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Template name'), { target: { value: 'jev/tone' } });
    fireEvent.change(screen.getByLabelText('Template body'), { target: { value: '{kind:' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save template' }));
    expect(await screen.findByTestId('template-refusal')).toHaveTextContent('not valid JSON');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
    fireEvent.change(screen.getByLabelText('Template body'), { target: { value: '{"kind": "openai_scoring"}' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save template' }));
    await waitFor(() => expect(screen.getByTestId('template-refusal')).toHaveTextContent('body.openai_scoring.render: Field required'));
  });

  it('Import template file sends the file as read, in one POST to /import', async () => {
    const doc = { format: 'midataworks.decision-template/v1', name: 'jev/imported', version: 1, body: BODY };
    const { calls } = await openLibrary({ 'POST /api/v1/decision-templates/import': () => ({ status: 201, json: saved({ name: 'jev/imported', ref: 'jev/imported@1' }) }) });
    const file = new File([JSON.stringify(doc)], 'tmpl.json', { type: 'application/json' });
    fireEvent.change(screen.getByLabelText('Template file to import'), { target: { files: [file] } });
    expect(await screen.findByTestId('template-notice')).toHaveTextContent('Imported jev/imported@1');
    expect(only(calls, 'POST', '/api/v1/decision-templates/import').body).toEqual(doc);
  });

  it('Clone sends one POST: the edited body, or {} to keep it', async () => {
    const { calls } = await openLibrary({ 'POST /api/v1/decision-templates/dt_1/clone': () => ({ status: 201, json: saved({ version: 2, ref: 'jev/noul-bare-v1@2' }) }) });
    fireEvent.click(screen.getByRole('button', { name: 'Clone jev/noul-bare-v1@1' }));
    const box = screen.getByLabelText('Template body') as HTMLTextAreaElement;
    expect(JSON.parse(box.value)).toEqual(TEMPLATE.body);
    fireEvent.change(box, { target: { value: JSON.stringify(BODY) } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the clone' }));
    expect(await screen.findByTestId('template-notice')).toHaveTextContent('Saved jev/noul-bare-v1@2');
    expect(only(calls, 'POST', '/api/v1/decision-templates/dt_1/clone').body).toEqual({ body: BODY });
    fireEvent.click(screen.getByRole('button', { name: 'Clone jev/noul-bare-v1@1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Clone with the body unchanged' }));
    await waitFor(() => expect(calls.filter((c) => c.path === '/api/v1/decision-templates/dt_1/clone')).toHaveLength(2));
    expect(calls.filter((c) => c.path === '/api/v1/decision-templates/dt_1/clone')[1].body).toEqual({});
  });
});

describe('FR-PW2.17 Aggregate runs', () => {
  it('sends one POST whose run_ids are exactly the chosen judge runs, in the order chosen; the new run opens', async () => {
    const a = run({ id: 'lr_a', kind: 'judge', state: 'completed' });
    const b = run({ id: 'lr_b', kind: 'judge', state: 'completed' });
    const c = run({ id: 'lr_c', kind: 'judge', state: 'completed' });
    const cls = run({ id: 'lr_x', kind: 'classifier', state: 'completed' });
    const child = run({ id: 'lr_agg', kind: 'aggregate', state: 'queued', parent_run_ids: ['lr_c', 'lr_a'] });
    const { calls } = mockFetch({
      'GET /api/v1/label-runs': LIST([a, b, c, cls]),
      'POST /api/v1/label-runs/aggregate': () => ({ status: 201, json: child }),
      'GET /api/v1/label-runs/lr_agg': child,
      'GET /api/v1/label-runs/lr_agg/labels': LIST([]),
    });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    await screen.findByLabelText('Choose lr_c to aggregate');
    expect(screen.queryByLabelText('Choose lr_x to aggregate')).toBeNull();
    fireEvent.click(screen.getByLabelText('Choose lr_c to aggregate'));
    expect(screen.getByRole('button', { name: 'Aggregate runs' })).toBeDisabled();
    fireEvent.click(screen.getByLabelText('Choose lr_a to aggregate'));
    expect(screen.getByTestId('aggregate-bar')).toHaveTextContent('1. lr_c, 2. lr_a');
    fireEvent.click(screen.getByRole('button', { name: 'Aggregate runs' }));
    await screen.findByText(/Run lr_agg/);
    expect(only(calls, 'POST', '/api/v1/label-runs/aggregate').body).toEqual({ run_ids: ['lr_c', 'lr_a'] });
    expect(useLabelRunsStore.getState().selectedId).toBe('lr_agg');
  });

  it('a refusal is shown', async () => {
    mockFetch({
      'GET /api/v1/label-runs': LIST([run({ id: 'lr_a', kind: 'judge', state: 'completed' }), run({ id: 'lr_b', kind: 'judge', state: 'completed' })]),
      'POST /api/v1/label-runs/aggregate': refusal(409, 'RUN_NOT_AGGREGATABLE', 'The judge runs label different versions; aggregate runs over the same rows.'),
    });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    fireEvent.click(await screen.findByLabelText('Choose lr_a to aggregate'));
    fireEvent.click(screen.getByLabelText('Choose lr_b to aggregate'));
    fireEvent.click(screen.getByRole('button', { name: 'Aggregate runs' }));
    expect(await screen.findByTestId('aggregate-refusal')).toHaveTextContent('label different versions');
  });
});

describe('FR-PW2.18 Review disagreements of a hand-off', () => {
  const HANDOFF = run({ id: 'lr_h', kind: 'judge', state: 'completed', handoff_id: 'ho_1' });
  const open = async (extra: Record<string, unknown>) => {
    const fetched = mockFetch({ 'GET /api/v1/label-runs': LIST([HANDOFF]), 'GET /api/v1/label-runs/lr_h/labels': LIST([]), ...extra });
    useLabelRunsStore.setState({ selectedId: 'lr_h' });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    await screen.findByTestId('handoff-review');
    return fetched;
  };

  it('sends one POST and links each queue it opened to Review', async () => {
    const answer = {
      handoff_id: 'ho_1', disagreements: 37, queues: 1, note: 'Every stratum is in the first queue.',
      runs: [{ label_run_id: 'lr_h', target_column: 'is_pii', positive_value: 'true', by: ['genre'], disagreements: 37, strata: { news: 37 }, queues: [{ queue_id: 'rq_7', rows: 37 }] }],
    };
    const { calls } = await open({ 'POST /api/v1/label-runs/handoffs/ho_1/review': () => ({ status: 201, json: answer }) });
    fireEvent.click(screen.getByRole('button', { name: 'Review disagreements' }));
    const queues = await screen.findByTestId('handoff-queues');
    expect(queues).toHaveTextContent('37 disagreeing rows in 1 queue');
    expect(only(calls, 'POST', '/api/v1/label-runs/handoffs/ho_1/review').body).toBeUndefined();
    fireEvent.click(within(queues).getByRole('button', { name: 'Open queue rq_7 in Review' }));
    expect(useReviewStore.getState().selectedQueueId).toBe('rq_7');
    expect(window.location.hash).toBe('#/review');
  });

  it('the over-the-cap refusal is shown', async () => {
    await open({ 'POST /api/v1/label-runs/handoffs/ho_1/review': refusal(409, 'too_many_queues', 'This hand-off needs 12 queues; at most REVIEW_MAX_QUEUES_PER_HANDOFF = 10.') });
    fireEvent.click(screen.getByRole('button', { name: 'Review disagreements' }));
    expect(await screen.findByTestId('handoff-refusal')).toHaveTextContent('REVIEW_MAX_QUEUES_PER_HANDOFF');
  });

  it('a run outside a hand-off has no such action', async () => {
    mockFetch({ 'GET /api/v1/label-runs': LIST([run({ id: 'lr_n', state: 'completed' })]), 'GET /api/v1/label-runs/lr_n/labels': LIST([]) });
    useLabelRunsStore.setState({ selectedId: 'lr_n' });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    await screen.findByTestId('run-downloads');
    expect(screen.queryByRole('button', { name: 'Review disagreements' })).toBeNull();
  });
});

describe('FR-PW2.19 Download labels / agreement table: the relative path, never the absolute url', () => {
  const answer = (kind: string) => ({
    url: `https://another-host.example/api/v1/downloads/tok_${kind}`, path: `/api/v1/downloads/tok_${kind}`, absolute: true,
    expires_at: 1, kind, id: 'lr_d', options: {}, rows: 10, format: 'jsonl', note: null,
  });

  it('each click mints one link and opens its path on this origin', async () => {
    const opened = vi.spyOn(window, 'open').mockImplementation(() => null);
    const { calls } = mockFetch({
      'GET /api/v1/label-runs': LIST([run({ id: 'lr_d', state: 'completed' })]),
      'GET /api/v1/label-runs/lr_d/labels': LIST([]),
      'POST /api/v1/results/labels/lr_d/download-url': answer('labels'),
      'POST /api/v1/results/agreement/lr_d/download-url': answer('agreement'),
    });
    useLabelRunsStore.setState({ selectedId: 'lr_d' });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Download labels' }));
    await waitFor(() => expect(opened).toHaveBeenCalledTimes(1));
    expect(only(calls, 'POST', '/api/v1/results/labels/lr_d/download-url').body).toEqual({});
    expect(opened).toHaveBeenLastCalledWith('/api/v1/downloads/tok_labels', '_blank', 'noopener');
    fireEvent.click(screen.getByRole('button', { name: 'Download agreement table' }));
    await waitFor(() => expect(opened).toHaveBeenCalledTimes(2));
    expect(only(calls, 'POST', '/api/v1/results/agreement/lr_d/download-url').body).toEqual({});
    expect(opened).toHaveBeenLastCalledWith('/api/v1/downloads/tok_agreement', '_blank', 'noopener');
    for (const [where] of opened.mock.calls) expect(String(where)).not.toContain('another-host');
  });

  it('a refused link opens nothing and says why', async () => {
    const opened = vi.spyOn(window, 'open').mockImplementation(() => null);
    mockFetch({
      'GET /api/v1/label-runs': LIST([run({ id: 'lr_d', state: 'completed' })]),
      'GET /api/v1/label-runs/lr_d/labels': LIST([]),
      'POST /api/v1/results/agreement/lr_d/download-url': refusal(422, 'column_required', 'Name the column to compare with: the run has no target column.'),
    });
    useLabelRunsStore.setState({ selectedId: 'lr_d' });
    render(<LabelRunsPanel panel={getPanel('label-runs')} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Download agreement table' }));
    expect(await screen.findByTestId('download-refusal')).toHaveTextContent('Name the column to compare with');
    expect(opened).not.toHaveBeenCalled();
  });
});

describe('FR-PW2.20 (UI) Delete an unused reproduction link', () => {
  const used = { ...(LINK as unknown as ReproductionLink), id: 'rl_used', used_by_label_runs: ['lr_1'] };
  const unused = { ...(LINK as unknown as ReproductionLink), id: 'rl_free', used_by_label_runs: [] };
  const probe = (LINK as unknown as ReproductionLink).mistudio_probe_id;

  it('offers Delete only on a link no run has used, and sends one DELETE with no acknowledgement parameter', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/reproduction-links': { items: [used, unused], total: 2 },
      'DELETE /api/v1/reproduction-links/rl_free': () => ({ status: 204 }),
    });
    // Mounted where the operator meets links: the reproduction refusal on the Label step.
    const shown = { ...(REFUSAL.error.details as unknown as ReproductionRefusal), message: REFUSAL.error.message };
    render(<ReproductionRefusalBlock refusal={shown} onLinked={vi.fn()} />);
    const free = await screen.findByTestId('link-rl_free');
    expect(screen.getByTestId('reproduction-refusal').contains(screen.getByTestId('link-list'))).toBe(true);
    expect(within(screen.getByTestId('link-rl_used')).queryByRole('button')).toBeNull();
    expect(screen.getByTestId('link-rl_used')).toHaveTextContent('kept as evidence');
    fireEvent.click(within(free).getByRole('button', { name: 'Delete link rl_free' }));
    fireEvent.click(within(free).getByRole('button', { name: 'Delete this link permanently' }));
    await waitFor(() => expect(screen.queryByTestId('link-rl_free')).toBeNull());
    const del = only(calls, 'DELETE', '/api/v1/reproduction-links/rl_free');
    expect(del.body).toBeUndefined();
    expect(calls.filter((c) => c.method === 'DELETE').every((c) => !c.path.includes('?'))).toBe(true);
    expect(calls.find((c) => c.method === 'GET')!.path).toBe(`/api/v1/reproduction-links?mistudio_probe_id=${encodeURIComponent(probe)}`);
  });

  it('the in-use refusal is shown and the link stays', async () => {
    mockFetch({
      'GET /api/v1/reproduction-links': { items: [unused], total: 1 },
      'DELETE /api/v1/reproduction-links/rl_free': refusal(409, 'link_in_use', 'A label run has used this link; it is kept as evidence.'),
    });
    render(<LinkList probeId={probe} />);
    const free = await screen.findByTestId('link-rl_free');
    fireEvent.click(within(free).getByRole('button', { name: 'Delete link rl_free' }));
    fireEvent.click(within(free).getByRole('button', { name: 'Delete this link permanently' }));
    expect(await screen.findByTestId('link-delete-refusal')).toHaveTextContent('kept as evidence');
    expect(screen.getByTestId('link-rl_free')).toBeInTheDocument();
  });
});
