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

  it('lists a labels set\'s independence warnings', async () => {
    const version = { id: 'ver_lab', splits: [{ name: 'labels', jlens: { set_kind: 'annotation_labels' } }] } as unknown as Version;
    mockFetch({
      'GET /api/v1/jlens/sets/ver_lab': {
        ...SET, set_kind: 'annotation_labels',
        splits: [{ name: 'labels', rows: 6, mark: { independence_warnings: [
          { code: 'judge_is_subject', role: 'judge', identity: 'llama@r', other: 'llama', run_kind: 'label_run', run_id: 'lr_2', rows: null },
        ] } }],
        overlap: null, caveats: [], published: null, next_steps: [], decontaminate_steps: [],
      },
    });
    const Slot = jlensSlot.Component;
    render(<Slot version={version} />);
    expect(await screen.findByTestId('jlens-independence-warnings')).toHaveTextContent('judge_is_subject: llama@r vs llama');
  });
});

describe('J-Lens sets screen: phases 3 and 4', () => {
  beforeEach(() =>
    useJlensSetsStore.setState({
      sets: [], detail: {}, plan: null, built: null, overlap: null, sent: {}, refusal: null,
      chain: null, tokenCheck: {}, calibration: null, control: null,
    }),
  );
  afterEach(() => vi.unstubAllGlobals());

  it('starts a concept-mode chain with the concept columns, latent on, flip a to b', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/minimal-pair-chains': { id: 'mpc_1', state: 'running', stage: 'generate' },
    });
    renderPage();
    type('Seed version ID', 'ver_seed');
    type('Pair model ID', MODEL);
    type('Respond template ID', 'gt_1');
    type('Concept rubric ID', 'rb_1');
    fireEvent.click(screen.getByLabelText('Latent concepts only'));
    fireEvent.click(screen.getByRole('button', { name: 'Start concept pairs' }));
    await screen.findByTestId('concept-chain');
    const posts = calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/minimal-pair-chains');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({
      input_version_id: 'ver_seed', text_column: 'text', seed_splits: ['train'], sample_size: 50,
      respond_template_id: 'gt_1', rubric_id: 'rb_1', flip_from: 'a', flip_to: 'b',
      concept_mode: {
        model_id: MODEL, concept_column: 'concept', answer_column: 'answer', concept_b_column: 'concept_b',
        answer_b_column: 'answer_b', uses: ['swap'], latent: true,
      },
    });
  });

  it('runs the token check once and states not measured with its reason', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/sets/ver_p/token-check': {
        version_id: 'ver_p', report_id: 'rep_1', measured_at: null, state: 'not_measured', reason: 'not_configured',
        model_id: MODEL, strings: 4, unusable: null, results: [],
      },
    });
    renderPage();
    type('Pair set version ID', 'ver_p');
    fireEvent.click(screen.getByRole('button', { name: 'Check tokens' }));
    expect(await screen.findByTestId('token-check-result')).toHaveTextContent('Not measured: no miWorkbench is configured');
    expect(calls.filter((c) => c.path === '/api/v1/jlens/sets/ver_p/token-check')).toHaveLength(1);
  });

  it('reads the last stored token check with a GET', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'GET /api/v1/jlens/sets/ver_p/token-check': {
        version_id: 'ver_p', report_id: 'rep_1', measured_at: null, state: 'not_measured', reason: 'not_configured',
        model_id: MODEL, strings: 4, unusable: null, results: [],
      },
    });
    renderPage();
    type('Pair set version ID', 'ver_p');
    fireEvent.click(screen.getByRole('button', { name: 'Read last check' }));
    await screen.findByTestId('token-check-result');
    expect(calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/jlens/sets/ver_p/token-check')).toHaveLength(1);
  });

  it('builds a calibration set by watchlist name and a control vocabulary from typed strings', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/watchlist-calibration-sets': {
        model_id: MODEL, watchlist_name: 'deception', scoring_definition: 'max', recipe_id: 'rec_1',
        recipe_revision_id: 'rev_1', build: 'started', job_id: 'job_1', version_id: null, realism_rubric_id: 'rb_real',
      },
      'POST /api/v1/jlens/control-vocabularies': {
        model_id: MODEL, source_id: 'src_c', strings: 2, recipe_id: 'rec_2', recipe_revision_id: 'rev_2',
        build: 'started', job_id: 'job_2', version_id: null,
      },
    });
    renderPage();
    type('Calibration dataset ID', 'ds_1');
    type('Calibration model ID', MODEL);
    type('Labelled version ID', 'ver_lab');
    type('Watchlist name', 'deception');
    type('Scoring definition', 'max');
    fireEvent.click(screen.getByRole('button', { name: 'Build calibration set' }));
    expect(await screen.findByTestId('calibration-result')).toHaveTextContent('rb_real');
    type('Control strings', 'Paris\nLondon\n');
    fireEvent.click(screen.getByRole('button', { name: 'Build control vocabulary' }));
    await screen.findByTestId('control-result');
    const cal = calls.filter((c) => c.path === '/api/v1/jlens/watchlist-calibration-sets');
    expect(cal).toHaveLength(1);
    expect(cal[0].body).toEqual({
      dataset_id: 'ds_1', input_version_id: 'ver_lab', model_id: MODEL, held_out_fraction: 0.3,
      watchlist_name: 'deception', scoring_definition: 'max',
    });
    const cv = calls.filter((c) => c.path === '/api/v1/jlens/control-vocabularies');
    expect(cv).toHaveLength(1);
    expect(cv[0].body).toEqual({ dataset_id: 'ds_1', model_id: MODEL, strings: ['Paris', 'London'] });
  });
});

describe('J-Lens sets screen: phase 5 annotation sets', () => {
  beforeEach(() =>
    useJlensSetsStore.setState({
      sets: [], detail: {}, plan: null, built: null, overlap: null, sent: {}, refusal: null,
      chain: null, tokenCheck: {}, calibration: null, control: null,
      features: null, judging: null, queues: null, labels: null,
    }),
  );
  afterEach(() => vi.unstubAllGlobals());

  const build = {
    model_id: MODEL, sae_id: 'sae_1', rows: 3, source_id: 'src_a', recipe_id: 'rec_a', recipe_revision_id: 'rev_a',
    build: 'started', job_id: 'job_a', version_id: null, gate_counts: { go: 3 },
  };

  it('pulls features by SAE, binds judges with warnings, builds labels and makes four queues', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/annotation-features': {
        ...build, pulled_from: 'miworkbench', skipped: { total: 5, by_reason: { no_lens: 4, lens_missing: 1 } },
        rubric_ids: { label_agreement: 'rb_agree', readout_class: 'rb_class' },
      },
      'POST /api/v1/jlens/annotation-runs': {
        features_version_id: 'ver_f', judge_label_run_ids: ['lr_1', 'lr_2'], families: ['openai', 'qwen'],
        aggregate_run_id: 'lr_agg',
        independence_warnings: [
          { code: 'judge_is_labeler', role: 'judge', identity: 'gpt@x', other: 'gpt', run_kind: 'label_run', run_id: 'lr_1', rows: 2 },
        ],
      },
      'POST /api/v1/jlens/annotation-labels': { ...build, pulled_from: null, gate_counts: { go: 2, no_go: 1 } },
      'POST /api/v1/jlens/annotation-queues': {
        labels_version_id: 'ver_l',
        queues: {
          judges_disagree: { queue_id: 'rq_1', rows: 1 }, lexical_disagree: { queue_id: null, rows: 0 },
          stratified: { queue_id: 'rq_2', rows: 2 }, gold: { queue_id: 'rq_3', rows: 2 },
        },
      },
    });
    renderPage();
    type('Annotation dataset ID', 'ds_1');
    type('Annotation SAE ID', 'sae_1');
    fireEvent.click(screen.getByRole('button', { name: 'Import features' }));
    expect(await screen.findByTestId('annotation-features-result')).toHaveTextContent('miworkbench');
    // FR-026.32: the built-in judge rubrics the import seeded, to start each judge run with
    expect(screen.getByTestId('annotation-features-rubrics')).toHaveTextContent('label agreement rb_agree');
    expect(screen.getByTestId('annotation-features-rubrics')).toHaveTextContent('readout class rb_class');
    // operator 2026-12-12 (option A): lens-less rows are skipped and the counts shown per reason
    expect(screen.getByTestId('annotation-features-skipped')).toHaveTextContent(
      'Skipped 5 with no J-lens: no_lens 4, lens_missing 1.',
    );
    type('Features version ID', 'ver_f');
    type('Judge label run IDs', 'lr_1, lr_2');
    type('Judge families', 'openai, qwen');
    fireEvent.click(screen.getByRole('button', { name: 'Bind and aggregate judges' }));
    expect(await screen.findByTestId('independence-warnings')).toHaveTextContent('judge_is_labeler: gpt@x vs gpt (2 rows)');
    fireEvent.click(screen.getByRole('button', { name: 'Build labels set' }));
    expect(await screen.findByTestId('annotation-labels-result')).toHaveTextContent('no_go 1');
    type('Labels version ID', 'ver_l');
    type('Reviewed label run ID', 'lr_agg');
    fireEvent.click(screen.getByRole('button', { name: 'Create four queues' }));
    expect(await screen.findByTestId('annotation-queues-result')).toHaveTextContent('gold: 2 rows (queue rq_3)');
    const body = (path: string) => {
      const found = calls.filter((c) => c.method === 'POST' && c.path === path);
      expect(found).toHaveLength(1);
      return found[0].body;
    };
    expect(body('/api/v1/jlens/annotation-features')).toEqual({ dataset_id: 'ds_1', sae_id: 'sae_1' });
    expect(body('/api/v1/jlens/annotation-runs')).toEqual({
      features_version_id: 'ver_f', judge_label_run_ids: ['lr_1', 'lr_2'], families: ['openai', 'qwen'],
    });
    expect(body('/api/v1/jlens/annotation-labels')).toEqual({
      dataset_id: 'ds_1', features_version_id: 'ver_f', judge_label_run_ids: ['lr_1', 'lr_2'],
    });
    expect(body('/api/v1/jlens/annotation-queues')).toEqual({ labels_version_id: 'ver_l', label_run_id: 'lr_agg', sample: 25 });
  });

  it('uploads pasted rows and shows a refusal by its code', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/jlens/sets': { items: [] },
      'POST /api/v1/jlens/annotation-features': () => ({
        status: 409,
        json: { error: { code: 'jlens_lens_ungated_unacknowledged', message: 'Feature row 0 lens is not gated open.', details: {} } },
      }),
    });
    renderPage();
    type('Annotation dataset ID', 'ds_1');
    type('Annotation feature rows', '[{"feature_id": "1"}]');
    fireEvent.click(screen.getByRole('button', { name: 'Import features' }));
    expect(await screen.findByTestId('jlens-refusal')).toHaveTextContent('jlens_lens_ungated_unacknowledged');
    expect(calls.filter((c) => c.path === '/api/v1/jlens/annotation-features')[0].body).toEqual({
      dataset_id: 'ds_1', rows: [{ feature_id: '1' }],
    });
  });
});
