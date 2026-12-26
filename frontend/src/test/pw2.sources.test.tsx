// ENH-014 PW2 FR-PW2.35 - .37 on the real Datasets screen, sources store and API client over a fetch
// stub: Search the Hub (picking a result sends no preview), Make an index source, Profile a source.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { DatasetsPanel } from '@/components/panels/DatasetsPanel';
import { SourceDetailDrawer } from '@/components/sources/SourceDetailDrawer';
import { getPanel } from '@/config/panels';
import { useSourcesStore } from '@/stores/sourcesStore';
import { mockFetch } from '@/test/fetchMock';
import { DETAIL, META, SOURCE } from '@/test/fixtures001';

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path.split('?')[0] === path);

const initial = useSourcesStore.getState();
beforeEach(() => useSourcesStore.setState({ ...initial, imports: {}, sources: [], selected: null, meta: META, preview: null, previewStatus: 'idle', searchError: null }, true));
afterEach(() => vi.unstubAllGlobals());

const base = (extra: Record<string, unknown> = {}) =>
  mockFetch({
    'GET /api/v1/datasets': { items: [], total: 0, page: 1, limit: 200 },
    'GET /api/v1/sources/meta': META,
    'GET /api/v1/sources': { items: [], total: 0, page: 1, limit: 100 },
    ...extra,
  });
const renderScreen = async () => {
  await act(async () => {
    render(<DatasetsPanel panel={getPanel('datasets')} />);
  });
};

describe('FR-PW2.35 Search the Hub', () => {
  const ITEM = { repo_id: 'org/jokes', licence: 'mit', licences: ['mit'], downloads: 1200, likes: 3, last_modified: null, gated: false, private: false, size_category: '10K<n<100K', task_categories: [], languages: ['en'], description: null };

  it('sends one POST /sources/hf/search with the query and licences; picking a result fills Repository ID and sends no preview', async () => {
    const { calls } = base({ 'POST /api/v1/sources/hf/search': { query: 'jokes', licences: ['mit', 'cc-by-4.0'], items: [ITEM], total: 1, next_step: 'preview it' } });
    await renderScreen();
    const box = screen.getByTestId('hub-search');
    fireEvent.change(within(box).getByLabelText('Search the Hub for'), { target: { value: ' jokes ' } });
    fireEvent.change(within(box).getByLabelText('Licences'), { target: { value: 'mit, cc-by-4.0,' } });
    fireEvent.click(within(box).getByRole('button', { name: 'Search the Hub' }));
    const results = await within(box).findByTestId('hub-search-results');
    expect(results).toHaveTextContent('org/jokes');
    expect(results).toHaveTextContent('1,200 downloads');
    const searches = only(calls, 'POST', '/api/v1/sources/hf/search');
    expect(searches).toHaveLength(1);
    expect(searches[0].body).toEqual({ query: 'jokes', licences: ['mit', 'cc-by-4.0'] });
    const before = calls.length;
    fireEvent.click(within(results).getByRole('button', { name: 'Use org/jokes' }));
    expect(screen.getByLabelText('Repository ID')).toHaveValue('org/jokes');
    expect(calls.slice(before)).toEqual([]);
    expect(only(calls, 'POST', '/api/v1/sources/hf/preview')).toHaveLength(0);
    expect(only(calls, 'POST', '/api/v1/sources/hf')).toHaveLength(0);
  });

  it('Enter in the search box searches and never submits the import', async () => {
    const { calls } = base({ 'POST /api/v1/sources/hf/search': { query: 'x', licences: [], items: [], total: 0, next_step: '' } });
    await renderScreen();
    const input = screen.getByLabelText('Search the Hub for');
    fireEvent.change(input, { target: { value: 'x' } });
    // Enter's default action in a form is to submit it (implicit submission): it must be prevented.
    expect(fireEvent.keyDown(input, { key: 'Enter' })).toBe(false);
    expect(await screen.findByText('No dataset on the Hub matches.')).toBeInTheDocument();
    expect(only(calls, 'POST', '/api/v1/sources/hf/search')[0].body).toEqual({ query: 'x' });
    expect(only(calls, 'POST', '/api/v1/sources/hf')).toHaveLength(0);
  });

  it("shows the server's refusal", async () => {
    base({ 'POST /api/v1/sources/hf/search': () => ({ status: 504, json: { error: { code: 'search_timeout', message: 'The search took longer than 30 s. Try again.', details: {} } } }) });
    await renderScreen();
    fireEvent.change(screen.getByLabelText('Search the Hub for'), { target: { value: 'slow' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search the Hub' }));
    expect(await screen.findByText('The search took longer than 30 s. Try again.')).toBeInTheDocument();
  });
});

describe('FR-PW2.36 Make an index source', () => {
  it('sends one POST /sources/index with rows, column, start and split, and tracks the import job', async () => {
    const { calls } = base({ 'POST /api/v1/sources/index': () => ({ status: 202, json: { job_id: 'job_ix', source_id: null, existing_job: false } }) });
    await renderScreen();
    const form = screen.getByTestId('index-source-form');
    fireEvent.change(within(form).getByLabelText('Index rows'), { target: { value: '5000' } });
    fireEvent.change(within(form).getByLabelText('Index column'), { target: { value: 'n' } });
    fireEvent.change(within(form).getByLabelText('Index start'), { target: { value: '10' } });
    fireEvent.change(within(form).getByLabelText('Index split'), { target: { value: 'pool' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Make an index source' }));
    await waitFor(() => expect(useSourcesStore.getState().imports.job_ix).toBeDefined());
    const posts = only(calls, 'POST', '/api/v1/sources/index');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ rows: 5000, column: 'n', start: 10, split: 'pool' });
  });

  it.each([['0'], ['10000001'], ['12.5'], ['']])('rows %j is refused locally and nothing is sent', async (rows) => {
    const { calls } = base();
    await renderScreen();
    const form = screen.getByTestId('index-source-form');
    fireEvent.change(within(form).getByLabelText('Index rows'), { target: { value: rows } });
    expect(within(form).getByTestId('index-local-refusal')).toHaveTextContent('Rows is a whole number from 1 to 10,000,000.');
    const button = within(form).getByRole('button', { name: 'Make an index source' });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(only(calls, 'POST', '/api/v1/sources/index')).toHaveLength(0);
  });

  it('10,000,000 rows is accepted locally (the upper bound is inclusive), and a server refusal shows', async () => {
    const { calls } = base({
      'POST /api/v1/sources/index': () => ({ status: 413, json: { error: { code: 'upload_too_large', message: '10,000,000 rows make a 80,000,000-byte file, over the upload limit.', details: {} } } }),
    });
    await renderScreen();
    const form = screen.getByTestId('index-source-form');
    fireEvent.change(within(form).getByLabelText('Index rows'), { target: { value: '10000000' } });
    expect(within(form).queryByTestId('index-local-refusal')).toBeNull();
    fireEvent.click(within(form).getByRole('button', { name: 'Make an index source' }));
    expect(await within(form).findByTestId('index-refusal')).toHaveTextContent('over the upload limit');
    expect(only(calls, 'POST', '/api/v1/sources/index')).toHaveLength(1);
  });
});

describe('FR-PW2.37 Profile a source', () => {
  const PROFILE = {
    source_id: SOURCE.id, display_name: SOURCE.display_name, cap_rows: 5000000,
    splits: {
      train: {
        rows: 200000, nulls: { text: 0, humor: 12 },
        values: { humor: { distinct: 2, top: [{ value: 'true', rows: 100000, share: 0.5 }, { value: 'false', rows: 99988, share: 0.49994 }], other_rows: 0, other_share: 0 } },
        lengths: { text: { unit: 'characters', quantiles: { p0: 3, p5: 20, p25: 40, p50: 61, p75: 80, p95: 120, p100: 400 }, mean: 62.1, empty_or_null: 0 } },
      },
    },
  };

  it('sends one POST /sources/{id}/profile with the split and value columns, and shows the whole-split profile', async () => {
    const { calls } = mockFetch({ [`POST /api/v1/sources/${SOURCE.id}/profile`]: PROFILE });
    useSourcesStore.setState({ selected: { ...DETAIL, detection: { ...DETAIL.detection!, label_columns: [] } } });
    await act(async () => {
      render(<SourceDetailDrawer />);
    });
    const section = screen.getByTestId('source-profile');
    fireEvent.change(within(section).getByLabelText('Split to profile'), { target: { value: 'train' } });
    fireEvent.click(within(section).getByLabelText('Count the values of humor'));
    fireEvent.click(within(section).getByRole('button', { name: 'Profile' }));
    const result = await within(section).findByTestId('source-profile-result');
    expect(result).toHaveTextContent('train: 200,000 rows');
    expect(result).toHaveTextContent('Empty values: humor 12 of 200,000');
    expect(result).toHaveTextContent('true 100,000 (50.0% of rows)');
    expect(result).toHaveTextContent('text length in characters: median 61');
    const posts = only(calls, 'POST', `/api/v1/sources/${SOURCE.id}/profile`);
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ split: 'train', value_columns: ['humor'] });
    expect(calls).toHaveLength(1);
  });

  it('is not offered on a source that is not ready', async () => {
    mockFetch({});
    useSourcesStore.setState({ selected: { ...DETAIL, state: 'importing' } });
    await act(async () => {
      render(<SourceDetailDrawer />);
    });
    expect(screen.queryByTestId('source-profile')).toBeNull();
  });
});
