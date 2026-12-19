// ENH-014 PW2 FR-PW2.27, .29, .30: the version-detail slots, discovered by the real slot glob and
// mounted by the real VersionSlotHost, over the real stores and API client. Removing a slot file's
// default export, its store call or its API call turns these red.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { VersionDetailPanel } from '@/components/panels/VersionDetailPanel';
import { VersionSlotHost } from '@/components/versions/VersionSlotHost';
import { discoveredSlots } from '@/components/versions/versionSlots';
import { getPanel } from '@/config/panels';
import { useCurationStore } from '@/stores/curationStore';
import { useVersionsStore } from '@/stores/versionsStore';
import { mockFetch } from '@/test/fetchMock';
import { job } from '@/test/fetchMock';
import { DROP_SHORT } from '@/test/fixtures003';
import { META, VERSION } from '@/test/fixtures002';
import type { Version } from '@/types/versions';

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path.split('?')[0] === path);

const mount = async (ids: string[], version: Version = VERSION) => {
  const slots = discoveredSlots().filter((s) => ids.includes(s.id));
  await act(async () => {
    render(<VersionSlotHost version={version} slots={slots} />);
  });
};

afterEach(() => vi.unstubAllGlobals());
beforeEach(() => useCurationStore.setState({ contaminationByVersion: {}, benchmarks: null, checkOperators: null, running: {}, errors: {} }));

describe('FR-PW2.27 Download split', () => {
  it('is discovered, sends one POST per click and opens the RELATIVE path, not the absolute url', async () => {
    const open = vi.fn();
    vi.stubGlobal('open', open);
    const { calls } = mockFetch({
      'POST /api/v1/versions/v-2/splits/test/download-url': {
        url: 'https://public.example/api/v1/downloads/x?sig=1', path: '/api/v1/downloads/x?sig=1', absolute: true,
        expires_at: 1796140800, version_id: 'v-2', split: 'test', rows: 1090, columns: null, format: 'jsonl', served: 'version_file', sha256: null,
      },
    });
    await mount(['download']);
    const slot = screen.getByTestId('slot-download');
    fireEvent.change(within(slot).getByLabelText('File format'), { target: { value: 'jsonl' } });
    fireEvent.click(within(slot).getByRole('button', { name: 'Download split test' }));
    await waitFor(() => expect(open).toHaveBeenCalledTimes(1));
    expect(open).toHaveBeenCalledWith('/api/v1/downloads/x?sig=1', '_blank', 'noopener');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0]).toEqual({ method: 'POST', path: '/api/v1/versions/v-2/splits/test/download-url', body: { format: 'jsonl' } });
    expect(screen.getByTestId('download-opened')).toHaveTextContent('1,090 rows as JSON Lines');
  });

  it('a deleted version shows no download button', async () => {
    mockFetch({});
    await mount(['download'], { ...VERSION, state: 'deleted' });
    expect(screen.queryByRole('button', { name: /Download split/ })).toBeNull();
  });
});

describe('FR-PW2.29 Run a check over every row', () => {
  const CHECK = { ...DROP_SHORT, name: 'fx_no_carrier', version: '1', ref: 'fx_no_carrier@1', check: true };
  const NOT_CHECK = { ...DROP_SHORT, check: false };

  it('lists only check operators, renders their settings form and posts the chosen operator and parameters once', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/operators': { items: [NOT_CHECK, CHECK], total: 2, page: 1, limit: 200, summary: {} },
      'GET /api/v1/operators/fx_no_carrier/1': CHECK,
      'POST /api/v1/versions/v-2/checks': { job_id: 'job_c', room: 'dataworks/version_check/job_c', operator: 'fx_no_carrier@1' },
      'GET /api/v1/jobs/job_c': job({
        id: 'job_c', kind: 'version_check', status: 'completed',
        result: { version_id: 'v-2', split: 'train', rows_in_scope: 9824, operator: 'fx_no_carrier@1', verdict: 'pass', rows_checked: 9824, reports: [] },
      }),
    });
    await mount(['version-check']);
    const slot = screen.getByTestId('slot-version-check');
    const picker = within(slot).getByLabelText('Check operator');
    expect(within(picker).queryByRole('option', { name: /fx_drop_short/ })).toBeNull();
    fireEvent.change(picker, { target: { value: 'fx_no_carrier@1' } });
    const minimum = await within(slot).findByLabelText(/Minimum length/);
    fireEvent.change(minimum, { target: { value: '25' } });
    fireEvent.change(within(slot).getByLabelText('Split to check'), { target: { value: 'train' } });
    fireEvent.click(within(slot).getByRole('button', { name: 'Run a check' }));
    expect(await within(slot).findByTestId('check-verdict')).toHaveTextContent('Pass: fx_no_carrier@1 read 9,824 of 9,824 rows (train)');
    const posts = only(calls, 'POST', '/api/v1/versions/v-2/checks');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ name: 'fx_no_carrier', version: '1', split: 'train', params: { min_len: 25 } });
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
  });

  it('shows a refusal with its code', async () => {
    mockFetch({
      'GET /api/v1/operators': { items: [CHECK], total: 1, page: 1, limit: 200, summary: {} },
      'GET /api/v1/operators/fx_no_carrier/1': CHECK,
      'POST /api/v1/versions/v-2/checks': { job_id: 'job_c', room: 'r', operator: 'fx_no_carrier@1' },
      'GET /api/v1/jobs/job_c': job({
        id: 'job_c', status: 'completed',
        result: { version_id: 'v-2', split: null, rows_in_scope: 10914, operator: 'fx_no_carrier@1', verdict: 'refused', refusal: { code: 'carrier_crosses', message: 'A carrier id is in two runs.' } },
      }),
    });
    await mount(['version-check']);
    const slot = screen.getByTestId('slot-version-check');
    fireEvent.change(within(slot).getByLabelText('Check operator'), { target: { value: 'fx_no_carrier@1' } });
    await within(slot).findByTestId('schema-form');
    fireEvent.click(within(slot).getByRole('button', { name: 'Run a check' }));
    expect(await within(slot).findByTestId('check-verdict')).toHaveTextContent('Refused by fx_no_carrier@1 (carrier_crosses): A carrier id is in two runs.');
  });
});

describe('FR-PW2.30 Run the contamination check, and show its result', () => {
  const BENCH = { source_id: '11111111-1111-1111-1111-111111111111', repo_id: 'org/bench', config: null, display_name: 'org/bench', revision: 'abc', imported: true, imported_source_id: '11111111-1111-1111-1111-111111111111', named_by_sets: ['humor'] };
  const REPORT = {
    id: 'rep_1', kind: 'contamination', state: 'completed', operator: 'contamination@1', params: {}, inputs: [], seed: 1, artefacts: [], job_id: null,
    started_by: 'Ada', completed_at: '2026-11-30T15:00:00Z',
    result: { n: 13, n_rows: 10914, rows_unmeasured: 0, statistic: 'share of word 13-grams found in the benchmark', benchmarks: [{ source_id: BENCH.source_id, benchmark: 'org/bench', revision: 'abcdef0123456789', items: 500, items_unmeasured: 0, rows_overlapping: 3, rows_unmeasured: 0, max_overlap: 0.42, rows: [] }] },
  };

  it('reads the stored result on mount (the GET has a caller), then one POST and the GET again', async () => {
    let stored = false;
    const { calls } = mockFetch({
      'GET /api/v1/versions/v-2/contamination': () =>
        stored ? { json: REPORT } : { status: 404, json: { error: { code: 'contamination_not_run', message: 'No contamination check has been run.', details: {} } } },
      'GET /api/v1/curation/benchmarks': { items: [BENCH, { ...BENCH, source_id: 'x', display_name: 'missing', imported: false }] },
      'POST /api/v1/versions/v-2/contamination': () => {
        stored = true;
        return { json: { outcome: 'inline', report: REPORT } };
      },
    });
    await mount(['contamination']);
    const slot = screen.getByTestId('slot-contamination');
    expect(await within(slot).findByTestId('contamination-none')).toBeInTheDocument();
    expect(within(slot).getByLabelText('Check against missing')).toBeDisabled();
    const run = within(slot).getByRole('button', { name: 'Run contamination check' });
    expect(run).toBeDisabled();
    fireEvent.click(within(slot).getByLabelText('Check against org/bench'));
    fireEvent.click(run);
    const result = await within(slot).findByTestId('contamination-result');
    expect(result).toHaveTextContent('org/bench@abcdef012345: 3 of 10,914 rows overlap its 500 items');
    const posts = only(calls, 'POST', '/api/v1/versions/v-2/contamination');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ benchmark_source_ids: [BENCH.source_id] });
    const gets = only(calls, 'GET', '/api/v1/versions/v-2/contamination');
    expect(gets).toHaveLength(2);
    expect(calls.indexOf(gets[1])).toBeGreaterThan(calls.indexOf(posts[0]));
  });

  it('renders a stored fixture report', async () => {
    mockFetch({
      'GET /api/v1/versions/v-2/contamination': REPORT,
      'GET /api/v1/curation/benchmarks': { items: [] },
    });
    await mount(['contamination']);
    expect(await screen.findByTestId('contamination-result')).toHaveTextContent('10,914 rows checked for shared 13-word sequences');
    expect(screen.getByText(/No detector set names a benchmark/)).toBeInTheDocument();
  });

  // 026 FR-026.3 (FTASKS 2.6): rows shorter than n were not measured, and the card says so beside
  // the overlap figure, never as a pass; a benchmark's unmatchable short items are named too.
  it('names the rows it could not measure and the short benchmark items', async () => {
    const result = {
      ...REPORT.result,
      rows_unmeasured: 1204,
      benchmarks: [{ ...REPORT.result.benchmarks[0], rows_overlapping: 0, max_overlap: 0, rows_unmeasured: 1204, items_unmeasured: 7 }],
    };
    mockFetch({
      'GET /api/v1/versions/v-2/contamination': { ...REPORT, result },
      'GET /api/v1/curation/benchmarks': { items: [] },
    });
    await mount(['contamination']);
    const card = await screen.findByTestId('contamination-result');
    expect(within(card).getByTestId('contamination-unmeasured')).toHaveTextContent('1,204 rows not measured (shorter than 13 words)');
    expect(card).toHaveTextContent('7 of its 500 items are shorter than 13 words and can never match');
    const line = within(card).getByText(/org\/bench@abcdef012345/);
    expect(line.className).not.toContain('text-green');
  });

  it('says nothing about unmeasured rows when every row was measured', async () => {
    const result = { ...REPORT.result, rows_unmeasured: 0, benchmarks: [{ ...REPORT.result.benchmarks[0], rows_unmeasured: 0, items_unmeasured: 0 }] };
    mockFetch({
      'GET /api/v1/versions/v-2/contamination': { ...REPORT, result },
      'GET /api/v1/curation/benchmarks': { items: [] },
    });
    await mount(['contamination']);
    const card = await screen.findByTestId('contamination-result');
    expect(within(card).queryByTestId('contamination-unmeasured')).toBeNull();
    expect(card).not.toHaveTextContent('can never match');
  });
});

describe('FR-PW2.28 Download the census and proof tables (version page)', () => {
  if (!('ResizeObserver' in globalThis)) {
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
  const PROOF = { passes: true, columns: ['genre'], held_out_values: { genre: ['report'] }, rows: 214, generated_rows: 0, training_splits: ['train'], shared_groups: {}, near_values_count: 0 };
  const cell = (genre: string) => ({ genre, placement: 'whole', framing: 'asks', length_band: 'short', planned: 100, actual: 60, shortfall: 40, short: true });
  const BEHAVIOUR: Version = {
    ...VERSION,
    splits: [...VERSION.splits, { name: 'ood_genre', held_out: true, rows: 214, bytes: 1, file_sha256: 'a'.repeat(64), logical_digest: 'b'.repeat(64), path: 'versions/v-2/ood.parquet', proof: PROOF }],
    behaviour_census: { rows: 1060, planned_rows: 1200, cells_total: 12, cells_short: 12, cells: Array.from({ length: 12 }, (_, i) => cell(`g${i}`)) },
  };
  const LINK = (kind: string) => ({
    url: `https://elsewhere.example/api/v1/results/${kind}/dl?sig=1`, path: `/api/v1/results/${kind}/dl?sig=1`, absolute: true, expires_at: 1796140800,
    kind, id: 'v-2', options: {}, rows: kind === 'census' ? 12 : 214, format: 'jsonl', note: null,
  });
  afterEach(() => useVersionsStore.setState({ selectedId: null, versions: {}, versionList: [], lineage: null, error: null }));

  const renderPage = async () => {
    const mock = mockFetch({
      'GET /api/v1/datasets/meta': META,
      'GET /api/v1/versions': { items: [], total: 0, page: 1, limit: 200 },
      [`GET /api/v1/versions/${BEHAVIOUR.id}`]: BEHAVIOUR,
      'POST /api/v1/results/census/v-2/download-url': LINK('census'),
      'POST /api/v1/results/proof/v-2/download-url': LINK('proof'),
    });
    useVersionsStore.setState({ selectedId: BEHAVIOUR.id, versions: { [BEHAVIOUR.id]: BEHAVIOUR } });
    await act(async () => {
      render(<VersionDetailPanel panel={getPanel('version')} />);
    });
    return mock;
  };

  it('the census download sends one POST and opens the relative path', async () => {
    const open = vi.fn();
    vi.stubGlobal('open', open);
    const { calls } = await renderPage();
    const census = await screen.findByTestId('census');
    fireEvent.click(within(census).getByRole('button', { name: 'Download the whole table: carrier census' }));
    await waitFor(() => expect(open).toHaveBeenCalledTimes(1));
    expect(open).toHaveBeenCalledWith('/api/v1/results/census/dl?sig=1', '_blank', 'noopener');
    const posts = only(calls, 'POST', '/api/v1/results/census/v-2/download-url');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({});
    expect(only(calls, 'POST', '/api/v1/results/proof/v-2/download-url')).toHaveLength(0);
  });

  it('the proof download sends one POST and opens the relative path', async () => {
    const open = vi.fn();
    vi.stubGlobal('open', open);
    const { calls } = await renderPage();
    const proof = await screen.findByTestId('held-out-proof');
    fireEvent.click(within(proof).getByRole('button', { name: 'Download the whole table: held-out proof' }));
    await waitFor(() => expect(open).toHaveBeenCalledWith('/api/v1/results/proof/dl?sig=1', '_blank', 'noopener'));
    expect(only(calls, 'POST', '/api/v1/results/proof/v-2/download-url')).toHaveLength(1);
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("the census note's sentence names a control the census block renders (D10: no pointer to a missing button)", async () => {
    mockFetch({});
    await renderPage();
    const census = await screen.findByTestId('census');
    const sentence = within(census).getByTestId('census-more').textContent ?? '';
    const labels = within(census).getAllByRole('button').map((b) => (b.textContent ?? '').trim()).filter(Boolean);
    expect(labels.length).toBeGreaterThan(0);
    expect(labels.filter((l) => sentence.includes(l))).toEqual(['Download the whole table']);
    expect(sentence).not.toMatch(/dataworks_get_result_download_url|Download on the version's results/);
  });
});
