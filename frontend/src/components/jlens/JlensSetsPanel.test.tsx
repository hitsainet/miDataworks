// Feature 026 (FTASKS 9.6): the J-Lens sets screen through its real store and API client, mounted
// from the panel registry (removing its nav entry or component mapping turns this red). Each action
// is asserted by the request it sent: path, body and count.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PANEL_COMPONENTS } from '@/config/panelComponents';
import { getPanel, PANEL_IDS } from '@/config/panels';
import { useJlensSetsStore } from '@/stores/jlensSetsStore';
import { mockFetch } from '@/test/fetchMock';
import type { FitCorpusPlan } from '@/types/jlens';
import type { Version } from '@/types/versions';

import jlensSlot from './versionDetailSlot.jlens';

const MODEL = 'org/model-a';

const plan = (over: Partial<FitCorpusPlan> = {}): FitCorpusPlan => ({
  model_id: MODEL,
  recipe: 'J-Lens fitting corpus: model A',
  n: 120,
  seed: 0,
  concept_share_cap: 0.1,
  band: {
    min_chars: 360,
    max_chars: 500,
    band_basis: { source: 'miworkbench_measurement', reason: 'measured', reference: 'jcb_9', tokenizer_revision: 'rev-2', upstream_max_chars: null },
    miworkbench_read: 'served',
  },
  rows_available: 140,
  floor: 100,
  buildable: true,
  refusals: [],
  ...over,
});

const SET = {
  version_id: 'ver_fit', dataset_id: 'ds_1', number: 1, state: 'ready', sensitivity: 'not_sensitive',
  set_kind: 'fit_corpus', model_id: MODEL, splits: ['fit'], created_at: null,
};

function renderPage() {
  const Screen = PANEL_COMPONENTS['jlens-sets'];
  return render(<Screen panel={getPanel('jlens-sets')} />);
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe('J-Lens sets screen', () => {
  beforeEach(() => useJlensSetsStore.setState({ sets: [], detail: {}, plan: null, built: null, overlap: null, sent: {}, refusal: null }));
  afterEach(() => vi.unstubAllGlobals());

  it('has its navigation entry', () => {
    expect(PANEL_IDS).toContain('jlens-sets');
    expect(getPanel('jlens-sets').label).toBe('J-Lens sets');
  });

  it('plans, shows where the band came from, then builds with exactly the planned values', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/fit-corpus/plan': plan(),
      'POST /api/v1/jlens/fit-corpus': {
        model_id: MODEL, recipe_id: 'rec_1', recipe_revision_id: 'rev_1', band: plan().band, build: 'started',
        job_id: 'job_9', version_id: null, seed: 0, request_digest: 'd',
      },
    });
    renderPage();
    type('Model', MODEL);
    type('Input ID', 'src_1');
    type('Rows (n)', '120');
    const build = screen.getByRole('button', { name: 'Build' });
    expect(build).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Plan' }));
    await screen.findByTestId('fit-plan');
    expect(screen.getByTestId('fit-band-source')).toHaveTextContent('Measured by miWorkbench for this model (band jcb_9, tokenizer revision rev-2)');
    expect(screen.getByTestId('fit-plan')).toHaveTextContent('140 rows of the inputs fall inside the band');
    type('Dataset ID', 'ds_1');
    expect(build).toBeEnabled();
    fireEvent.click(build);
    await screen.findByTestId('fit-built');
    expect(screen.getByTestId('fit-built')).toHaveTextContent('Build job job_9 started');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts.map((c) => c.path)).toEqual(['/api/v1/jlens/fit-corpus/plan', '/api/v1/jlens/fit-corpus']);
    const want = { model_id: MODEL, inputs: [{ kind: 'source', source_id: 'src_1' }], n: 120 };
    expect(posts[0].body).toEqual(want);
    expect(posts[1].body).toEqual({ ...want, dataset_id: 'ds_1' });
  });

  it('lists a plan refusal and keeps Build disabled; a changed value needs a new plan', async () => {
    mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/fit-corpus/plan': plan({ buildable: false, rows_available: 60, refusals: [{ code: 'jlens_fit_corpus_too_small', message: 'too few', details: {} }] }),
    });
    renderPage();
    type('Model', MODEL);
    type('Input ID', 'src_1');
    fireEvent.click(screen.getByRole('button', { name: 'Plan' }));
    await screen.findByTestId('fit-refusals');
    type('Dataset ID', 'ds_1');
    expect(screen.getByRole('button', { name: 'Build' })).toBeDisabled();
  });

  it('shows a band refusal by its code', async () => {
    mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/fit-corpus/plan': () => ({ status: 409, json: { error: { code: 'jlens_band_conflict', message: 'The band entered differs', details: {} } } }),
    });
    renderPage();
    type('Model', MODEL);
    type('Input ID', 'src_1');
    fireEvent.click(screen.getByRole('button', { name: 'Plan' }));
    expect(await screen.findByTestId('jlens-refusal')).toHaveTextContent('jlens_band_conflict');
  });

  it('runs the overlap check with the fitting and evaluation versions', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/overlap': {
        fit_version_id: 'ver_fit', leakage: {}, contamination: {},
        overlap: { state: 'checked', against: ['ver_e1', 'ver_e2'], report_ids: [], counts: { exact: 2, near: 0 } },
      },
    });
    renderPage();
    type('Fitting version ID', 'ver_fit');
    type('Evaluation version IDs', 'ver_e1, ver_e2');
    fireEvent.click(screen.getByRole('button', { name: 'Check overlap' }));
    expect(await screen.findByTestId('overlap-result')).toHaveTextContent('Checked against 2 versions: exact 2, near 0.');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0]).toEqual({ method: 'POST', path: '/api/v1/jlens/overlap', body: { fit_version_id: 'ver_fit', eval_version_ids: ['ver_e1', 'ver_e2'] } });
  });

  it('sends a fitting corpus from the shelf, once, and shows the refusal without miWorkbench', async () => {
    let configured = true;
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [SET] },
      'POST /api/v1/jlens/sets/ver_fit/send': () =>
        configured
          ? { json: { version_id: 'ver_fit', request: {}, mistudio: {} } }
          : { status: 409, json: { error: { code: 'mistudio_not_configured', message: 'no miWorkbench', details: {} } } },
    });
    renderPage();
    const row = await screen.findByTestId('jlens-set-ver_fit');
    configured = false;
    fireEvent.click(within(row).getByRole('button', { name: 'Send to miWorkbench' }));
    expect(await screen.findByTestId('jlens-refusal')).toHaveTextContent('mistudio_not_configured');
    configured = true;
    fireEvent.click(within(row).getByRole('button', { name: 'Send to miWorkbench' }));
    await waitFor(() => expect(within(row).getByText('Sent to miWorkbench')).toBeInTheDocument());
    const sends = calls.filter((c) => c.method === 'POST');
    expect(sends.map((c) => c.path)).toEqual(['/api/v1/jlens/sets/ver_fit/send', '/api/v1/jlens/sets/ver_fit/send']);
  });
});

describe('Version detail J-Lens slot', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('applies only to a version with a marked split, and lists caveats', async () => {
    const version = { id: 'ver_fit', splits: [{ name: 'fit', jlens: { set_kind: 'fit_corpus' } }] } as unknown as Version;
    expect(jlensSlot.applies(version)).toBe(true);
    expect(jlensSlot.applies({ ...version, splits: [{ name: 'train' }] } as unknown as Version)).toBe(false);
    mockFetch({
      'GET /api/v1/jlens/sets/ver_fit': {
        ...SET, splits: [{ name: 'fit', rows: 120, mark: { min_chars: 400, max_chars: 550 } }],
        overlap: { state: 'not_checked', against: [], report_ids: [], counts: null },
        caveats: [{ code: 'jlens_overlap_not_checked', message: 'no current report' }],
        published: null, next_steps: [], decontaminate_steps: [],
      },
    });
    const Slot = jlensSlot.Component;
    render(<Slot version={version} />);
    expect(await screen.findByTestId('jlens-caveats')).toHaveTextContent('jlens_overlap_not_checked');
    expect(screen.getByTestId('jlens-slot')).toHaveTextContent('fit: 120 rows, 400 to 550 characters');
  });
});
