// ENH-014 PW2 FR-PW2.23 - .26 on the real New dataset, Recipes and Generation screens, stores and
// API client over a fetch stub: the saved drafts (Open, Start a new draft, a link to one draft),
// Plan build, Check for operator upgrades and Compare with…
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { GenerationPanel } from '@/components/panels/GenerationPanel';
import { NewDatasetPanel } from '@/components/panels/NewDatasetPanel';
import { RecipesPanel } from '@/components/panels/RecipesPanel';
import { getPanel } from '@/config/panels';
import { useDatasetsStore } from '@/stores/datasetsStore';
import { DRAFT_KEY, draftStepsKey, useDraftsStore } from '@/stores/draftsStore';
import { useGenerationStore } from '@/stores/generationStore';
import { useRecipesStore } from '@/stores/recipesStore';
import { useSourcesStore } from '@/stores/sourcesStore';
import { mockFetch } from '@/test/fetchMock';
import { META as SOURCES_META, SOURCE } from '@/test/fixtures001';
import { META, RECIPE, SUMMARY } from '@/test/fixtures002';
import type { RecipeDraft } from '@/types/recipes';

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path.split('?')[0] === path);
const writes = (calls: Call[], base: string) => calls.filter((c) => c.method !== 'GET' && c.path.startsWith(base));

const draft = (id: string, over: Partial<RecipeDraft> = {}): RecipeDraft => ({
  id, recipe_id: null, dataset_id: null, name: null, body: {}, step_labels: [], inputs: [],
  flow_state: { step: 'import', choices: {} }, updated_by: 'Ada', updated_at: '2026-11-30T15:05:00Z', ...over,
});
const MINE = draft('drf_mine', { flow_state: { step: 'curate', choices: { dataset_name: 'jokes' } } });
const AGENTS = draft('drf_agent', { recipe_id: SUMMARY.id, dataset_id: 'd-1', name: 'pii-pilot', updated_by: 'agent:claude', flow_state: { step: 'label', choices: { dataset_name: 'pii' } } });

function draftRoutes(extra: Record<string, unknown> = {}) {
  return mockFetch({
    'GET /api/v1/datasets/meta': META,
    'GET /api/v1/recipe-drafts': { items: [AGENTS, MINE], total: 2 },
    'GET /api/v1/recipe-drafts/drf_mine': MINE,
    'GET /api/v1/recipe-drafts/drf_agent': AGENTS,
    'POST /api/v1/recipe-drafts': draft('drf_new'),
    'DELETE /api/v1/recipe-drafts/drf_mine': () => ({ status: 204 }),
    'GET /api/v1/recipes': { items: [SUMMARY], total: 1 },
    'GET /api/v1/datasets': { items: [{ id: 'd-1', name: 'humor-jev9b' }], total: 1, page: 1, limit: 200 },
    ...extra,
  });
}

const resetStores = () => {
  useDraftsStore.setState({ draft: null, drafts: null, draftsTotal: 0, error: null, saving: false, validation: null, validatedKey: null });
  useRecipesStore.setState({ recipes: [], error: null, notice: null, selected: null });
  useDatasetsStore.setState({ datasets: [], meta: null, error: null });
};

beforeEach(() => {
  resetStores();
  window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ id: 'drf_mine', flow_state: MINE.flow_state }));
  window.location.hash = '#/new-dataset';
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.location.hash = '';
});

const renderNewDataset = async () => {
  await act(async () => {
    render(<NewDatasetPanel panel={getPanel('new-dataset')} />);
  });
};

describe('FR-PW2.23 Saved drafts on New dataset', () => {
  it('lists every draft with its name, recipe, dataset, step, who wrote it and when (ET)', async () => {
    draftRoutes();
    await renderNewDataset();
    const section = screen.getByTestId('saved-drafts');
    await waitFor(() => expect(within(section).getAllByTestId('saved-draft-row')).toHaveLength(2));
    const [agentRow, mineRow] = within(section).getAllByTestId('saved-draft-row');
    expect(agentRow).toHaveTextContent('pii-pilot');
    await waitFor(() => expect(agentRow).toHaveTextContent(SUMMARY.name));
    expect(agentRow).toHaveTextContent('humor-jev9b');
    expect(agentRow).toHaveTextContent('label');
    expect(within(agentRow).getByTestId('who-agent')).toBeInTheDocument();
    expect(agentRow).toHaveTextContent('Nov 30, 2026, 10:05 AM ET');
    expect(mineRow).toHaveTextContent('jokes');
    expect(mineRow).toHaveTextContent('(open now)');
    expect(within(mineRow).getByRole('button', { name: 'Open draft jokes' })).toBeDisabled();
    expect(section).toHaveTextContent('Saved drafts (2)');
  });

  it('Open sends one GET for that draft, no POST and no DELETE, and keeps the current one', async () => {
    const { calls } = draftRoutes();
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_mine'));
    const before = calls.length;
    fireEvent.click(await screen.findByRole('button', { name: 'Open draft pii-pilot' }));
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_agent'));
    const after = calls.slice(before);
    expect(only(after, 'GET', '/api/v1/recipe-drafts/drf_agent')).toHaveLength(1);
    expect(after.filter((c) => c.method === 'POST' || c.method === 'DELETE')).toEqual([]);
    expect(writes(calls, '/api/v1/recipe-drafts').filter((c) => c.method === 'DELETE')).toEqual([]);
    expect(JSON.parse(window.localStorage.getItem(DRAFT_KEY) ?? '{}').id).toBe('drf_agent');
    expect(await screen.findByText('New dataset pii')).toBeInTheDocument();
  });

  it('Start a new draft sends one POST and no DELETE', async () => {
    const { calls } = draftRoutes();
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_mine'));
    const before = calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'Start a new draft' }));
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_new'));
    const after = calls.slice(before);
    expect(only(after, 'POST', '/api/v1/recipe-drafts')).toHaveLength(1);
    expect(after.filter((c) => c.method === 'DELETE')).toEqual([]);
  });

  it('Start over keeps its meaning: it deletes the current draft and starts another', async () => {
    const { calls } = draftRoutes();
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_mine'));
    fireEvent.click(screen.getByRole('button', { name: 'Start over' }));
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_new'));
    expect(only(calls, 'DELETE', '/api/v1/recipe-drafts/drf_mine')).toHaveLength(1);
  });

  it('a link names a draft (#/new-dataset/<id>): the page opens it with no console step and no new draft', async () => {
    window.location.hash = '#/new-dataset/drf_agent';
    const { calls } = draftRoutes();
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_agent'));
    expect(only(calls, 'GET', '/api/v1/recipe-drafts/drf_agent')).toHaveLength(1);
    expect(only(calls, 'GET', '/api/v1/recipe-drafts/drf_mine')).toHaveLength(0);
    expect(only(calls, 'POST', '/api/v1/recipe-drafts')).toHaveLength(0);
    expect(window.location.hash).toBe('#/new-dataset');
  });

  it('a link followed while the screen is open switches to that draft', async () => {
    const { calls } = draftRoutes();
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_mine'));
    await act(async () => {
      window.location.hash = '#/new-dataset/drf_agent';
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_agent'));
    expect(only(calls, 'GET', '/api/v1/recipe-drafts/drf_agent')).toHaveLength(1);
    expect(calls.filter((c) => c.method === 'DELETE')).toEqual([]);
  });

  it('a link to a draft that is gone says so and falls back to the remembered draft', async () => {
    window.location.hash = '#/new-dataset/drf_gone';
    draftRoutes({ 'GET /api/v1/recipe-drafts/drf_gone': () => ({ status: 404, json: { error: { code: 'draft_not_found', message: 'No draft.', details: {} } } }) });
    await renderNewDataset();
    await waitFor(() => expect(useDraftsStore.getState().draft?.id).toBe('drf_mine'));
    expect(screen.getByText(/No saved draft drf_gone/)).toHaveAttribute('role', 'alert');
  });
});

describe('FR-PW2.24 Plan build', () => {
  const INPUT = { kind: 'source', source_id: SOURCE.id };
  const PLAN = {
    dataset_id: 'd-1', recipe_revision_id: 'rev-1', valid: true, validation: { valid: true, body_errors: [], steps: [] }, rows_in: 25000,
    column_roles: { text: 'content' },
    labelling: { counted_steps: [{ step: 1, operator: 'threshold_labeler', why: 'labels rows' }], rows_per_step: 25000, rows_counted: 25000, scope: 'd-1', window_hours: 24, window_total_now: 1000, threshold: 5000, agent_needs_approval: true, approval_action: 'agent_label_rows', rule: 'r' },
    balancers: [{ step: 2, column: 'format', label_column: 'label', rule: 'r', computable: true, exact: true, cap: 4800, rows_in: 25000, rows_kept: 9600, rows_dropped: 15400 }],
    writes: 'Nothing is written: this is a dry run.',
  };

  it('on New dataset: one POST /versions/plan with the body Build would send plus the head revision; nothing is built', async () => {
    const steps = [{ operator: 'threshold_labeler', version: '1', params: {} }];
    const saved = draft('drf_mine', {
      recipe_id: SUMMARY.id, dataset_id: 'd-1', inputs: [INPUT], body: { format: 'dw.recipe/v1', steps }, step_labels: [],
      flow_state: { step: 'curate', choices: { dataset_name: 'jokes' } },
    });
    saved.flow_state.choices = { ...saved.flow_state.choices, saved_steps: draftStepsKey(saved) };
    const { calls } = draftRoutes({
      'GET /api/v1/recipe-drafts/drf_mine': saved,
      [`GET /api/v1/recipes/${SUMMARY.id}`]: RECIPE,
      'POST /api/v1/versions/plan': PLAN,
      'POST /api/v1/recipes/validate': { valid: true, body_errors: [], steps: [] },
    });
    await renderNewDataset();
    const button = await screen.findByRole('button', { name: 'Plan build' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    const view = await screen.findByTestId('build-plan');
    expect(view).toHaveTextContent('The build would run on 25,000 input rows.');
    expect(view).toHaveTextContent('25,000 rows would count');
    expect(view).toHaveTextContent('An agent asking for this build would wait for your approval.');
    expect(view).toHaveTextContent('cap 4,800 rows per cell; keeps 9,600 of 25,000 rows');
    const plans = only(calls, 'POST', '/api/v1/versions/plan');
    expect(plans).toHaveLength(1);
    expect(plans[0].body).toEqual({ dataset_id: 'd-1', inputs: [INPUT], recipe_revision_id: RECIPE.head_revision_id });
    expect(calls.filter((c) => c.method === 'POST' && c.path.endsWith('/build'))).toEqual([]);
    expect(only(calls, 'POST', '/api/v1/versions')).toEqual([]);
  });

  it('on New dataset: unsaved steps say why Plan build waits', async () => {
    draftRoutes({ 'GET /api/v1/recipe-drafts/drf_mine': draft('drf_mine', { body: { format: 'dw.recipe/v1', steps: [{ operator: 'x', version: '1', params: {} }] } }), 'POST /api/v1/recipes/validate': { valid: true, body_errors: [], steps: [] } });
    await renderNewDataset();
    expect(await screen.findByRole('button', { name: 'Plan build' })).toBeDisabled();
    expect(screen.getByTestId('plan-blocker')).toHaveTextContent('save the draft as a recipe first');
  });

  it('on Recipes: Plan build before Build sends one POST /versions/plan with the build body and the head revision', async () => {
    useSourcesStore.setState({ sources: [], meta: SOURCES_META });
    const { calls } = mockFetch({
      'GET /api/v1/recipes': { items: [SUMMARY], total: 1 },
      'GET /api/v1/datasets': { items: [{ id: 'd-1', name: 'humor-jev9b' }], total: 1, page: 1, limit: 200 },
      'GET /api/v1/sources': { items: [SOURCE], total: 1, page: 1, limit: 50 },
      'GET /api/v1/versions': { items: [], total: 0 },
      'POST /api/v1/versions/plan': PLAN,
    });
    await act(async () => {
      render(<RecipesPanel panel={getPanel('recipes')} />);
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Build version' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Dataset' }), { target: { value: 'd-1' } });
    await waitFor(() => expect(screen.getByRole('option', { name: /CreativeLang/ })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Build from'), { target: { value: `source:${SOURCE.id}` } });
    fireEvent.click(screen.getByRole('button', { name: 'Plan build' }));
    expect(await screen.findByTestId('build-plan')).toHaveTextContent('25,000 input rows');
    const plans = only(calls, 'POST', '/api/v1/versions/plan');
    expect(plans).toHaveLength(1);
    expect(plans[0].body).toEqual({ dataset_id: 'd-1', inputs: [INPUT], seed: null, recipe_revision_id: SUMMARY.head_revision_id });
    expect(calls.filter((c) => c.method === 'POST' && c.path !== '/api/v1/versions/plan')).toEqual([]);
  });
});

describe('FR-PW2.25 Check for operator upgrades', () => {
  it("one POST /operators/upgrade-plan with the head revision's body; per step the current version and whether its params are valid", async () => {
    const head = RECIPE.revisions.find((r) => r.id === RECIPE.head_revision_id)!;
    const { calls } = mockFetch({
      'GET /api/v1/recipes': { items: [SUMMARY], total: 1 },
      'GET /api/v1/datasets': { items: [], total: 0, page: 1, limit: 200 },
      [`GET /api/v1/recipes/${SUMMARY.id}`]: RECIPE,
      'POST /api/v1/operators/upgrade-plan': {
        steps: head.body.steps.map((s, i) => ({ index: i + 1, operator: s.operator, from: s.version, to: i === 0 ? '2' : s.version, changes: i === 0, params_valid: i !== 0, errors: i === 0 ? [{ pointer: '/low', message: 'is a removed parameter' }] : [], conformance_note: null })),
      },
    });
    await act(async () => {
      render(<RecipesPanel panel={getPanel('recipes')} />);
    });
    fireEvent.click(await screen.findByRole('button', { name: `Check ${SUMMARY.name} for operator upgrades` }));
    const view = await screen.findByTestId('upgrade-plan');
    expect(view).toHaveTextContent(`1 of ${head.body.steps.length} steps have a newer operator version.`);
    expect(view).toHaveTextContent('not valid: /low is a removed parameter');
    const posts = only(calls, 'POST', '/api/v1/operators/upgrade-plan');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ recipe_body: head.body });
  });
});

describe('FR-PW2.26 Compare with…', () => {
  const OTHER = { ...SUMMARY, id: 'rec-2', name: 'humor-v2', head_revision_id: 'rev-9' };
  const DIFF = {
    kind: 'recipe', a: { id: SUMMARY.id, name: SUMMARY.name }, b: { id: 'rec-2', name: 'humor-v2' }, compared: ['behaviour_key', 'body'], same: false,
    difference: [{ op: 'replace', path: '/body/steps/0/params/low', old: 0.2, new: 0.3 }, { op: 'add', path: '/body/steps/2', new: { operator: 'split' } }],
  };

  it('on a recipe: one POST /differences naming the two recipes, and the JSON Pointer paths shown', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/recipes': { items: [SUMMARY, OTHER], total: 2 },
      'GET /api/v1/datasets': { items: [], total: 0, page: 1, limit: 200 },
      'POST /api/v1/differences': DIFF,
    });
    await act(async () => {
      render(<RecipesPanel panel={getPanel('recipes')} />);
    });
    fireEvent.click(await screen.findByRole('button', { name: `Compare ${SUMMARY.name} with another recipe` }));
    const picker = screen.getByLabelText(`Compare ${SUMMARY.name} with`);
    expect(within(picker).queryByRole('option', { name: SUMMARY.name })).toBeNull();
    fireEvent.change(picker, { target: { value: 'rec-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show the differences' }));
    const result = await screen.findByTestId('compare-result');
    expect(result).toHaveTextContent('replace /body/steps/0/params/low · was 0.2 · now 0.3');
    expect(result).toHaveTextContent('add /body/steps/2');
    const posts = only(calls, 'POST', '/api/v1/differences');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ kind: 'recipe', a: SUMMARY.id, b: 'rec-2' });
  });

  it('on a generation template: one POST /differences of kind generation_template', async () => {
    const T = (id: string, ref: string) => ({ id, name: ref.split('@')[0], version: 1, ref, kind: 'respond', description: null, body: { prompt: '{prompt}', system: null, sampling: { temperature: 0, top_p: 1, max_tokens: 10 }, structured_output: 'none' }, content_hash: id, builtin: false, used: false, placeholders: ['prompt'] });
    useGenerationStore.setState({ templates: [] });
    const { calls } = mockFetch({
      'GET /api/v1/generation-runs': { items: [], total: 0, page: 1, limit: 50 },
      'GET /api/v1/generation-templates': { items: [T('gt_a', 'a@1'), T('gt_b', 'b@1')], total: 2, page: 1, limit: 50 },
      'POST /api/v1/differences': { ...DIFF, kind: 'generation_template', same: true, difference: [], compared: ['kind', 'body'] },
    });
    await act(async () => {
      render(<GenerationPanel panel={getPanel('generation')} />);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Templates' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Compare a@1 with another template' }));
    fireEvent.change(screen.getByLabelText('Compare a@1 with'), { target: { value: 'gt_b' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show the differences' }));
    expect(await screen.findByTestId('compare-result')).toHaveTextContent('No difference in kind, body.');
    const posts = only(calls, 'POST', '/api/v1/differences');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ kind: 'generation_template', a: 'gt_a', b: 'gt_b' });
  });
});
