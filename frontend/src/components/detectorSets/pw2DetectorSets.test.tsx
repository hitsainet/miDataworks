// ENH-014 PW2 (FR-PW2.8 to FR-PW2.15, UI side): every new Detector sets action through the real
// panel, store and API client over the fetch stub. Each test asserts the method, path and exact
// body of exactly one request; the standalone tests set the health store to report the sibling
// absent and assert the action is disabled with a sentence naming it.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { DetectorSetsPanel } from '@/components/panels/DetectorSetsPanel';
import { getPanel } from '@/config/panels';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import { useHealthStore } from '@/stores/healthStore';
import { useLabelRunsStore } from '@/stores/labelRunsStore';
import { useMinimalPairsStore } from '@/stores/minimalPairsStore';
import { HEALTH, mockFetch } from '@/test/fetchMock';
import { CHECKS, RESULTS, SET } from '@/test/fixtures009';
import type { Health } from '@/types/api';
import type { DetectorSet } from '@/types/detectorSets';

if (!('ResizeObserver' in globalThis)) {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => {
  const hits = calls.filter((c) => c.method === method && c.path === path);
  expect(hits).toHaveLength(1);
  return hits[0];
};
const refusal = (status: number, code: string, message: string) => () => ({ status, json: { error: { code, message, details: {} } } });

/** A set whose fields disagree with each other, so a patch that sends a wrong key is visible. */
const KEYED: DetectorSet = {
  ...SET,
  description: 'Old description',
  behaviour_key: 'humor',
  behaviour_definition: { key: 'humor', definition_version: 2, positive_meaning: 'Funny to most readers', verified: true, source: 'catalogue' },
  benchmark_source_ids: ['src_old'],
  borrows_from_set_id: 'dts_2',
};
const SIBLING = { ...SET, id: 'dts_2', name: 'humor-sub-1', behaviour_key: 'humor' };
const OTHER = { ...SET, id: 'dts_3', name: 'tone-set', behaviour_key: 'tone' };

const CONFIGURED: Health = {
  ...(HEALTH as unknown as Health),
  dependencies: {
    ...(HEALTH as unknown as Health).dependencies,
    mistudio: { ok: true, reason: null, configured: true },
    millm: { ok: true, reason: null, configured: true },
  },
} as Health;
const STANDALONE: Health = {
  ...(HEALTH as unknown as Health),
  dependencies: {
    ...(HEALTH as unknown as Health).dependencies,
    mistudio: { ok: false, reason: 'not configured', configured: false },
    millm: { ok: false, reason: 'not configured', configured: false },
  },
} as Health;

function routes(extra: Record<string, unknown> = {}, set: DetectorSet = KEYED) {
  return mockFetch({
    'GET /api/v1/detector-sets': { items: [set, SIBLING, OTHER], total: 3 },
    [`GET /api/v1/detector-sets/${set.id}`]: set,
    [`GET /api/v1/detector-sets/${set.id}/results`]: refusal(404, 'report_not_found', 'none'),
    'GET /api/v1/minimal-pair-chains': { items: [], total: 0 },
    ...extra,
  });
}

async function openSet(name = 'humor-set') {
  render(<DetectorSetsPanel panel={getPanel('detector-sets')} />);
  fireEvent.click(await screen.findByTestId(`set-card-${name}`));
  return screen.findByTestId('set-detail');
}

beforeEach(() => {
  useHealthStore.setState({ health: CONFIGURED, unreachable: false });
  window.history.replaceState(null, '', '#/detector-sets');
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  useHealthStore.setState({ health: null, unreachable: false });
  useDetectorSetsStore.setState({
    sets: [], current: null, checks: null, send: null, results: null, pendingApproval: null, error: null, notice: null,
    includeArchived: false, benchmarks: [], rewardMarks: {}, editError: null, reread: null, definitionError: null,
    leakagePlan: null, leakageError: null, behaviourSets: [], groupSend: null, groupError: null, agreement: null,
    agreementError: null, rewardError: null, behaviourKey: '',
  });
  useLabelRunsStore.setState({ list: [], byId: {}, includeArchived: false, behaviourKey: '', error: null });
  useMinimalPairsStore.setState({ chains: [], refusal: null, error: null, plan: null, planFor: null });
});

describe('FR-PW2.8 Edit set: four parts, each PATCH carrying exactly its own keys', () => {
  const BENCHMARKS = {
    items: [
      { source_id: 'src_old', repo_id: 'org/old', config: null, display_name: 'Old bench', revision: 'abc', imported: true, imported_source_id: 'src_old', named_by_sets: ['humor-set'] },
      { source_id: 'src_b', repo_id: 'org/bench', config: null, display_name: 'Bench B', revision: 'def', imported: true, imported_source_id: 'src_b', named_by_sets: ['tone-set'] },
    ],
  };

  it('description and positive meaning: one PATCH with those two keys; the behaviour key is untouched', async () => {
    const { calls } = routes({
      'GET /api/v1/curation/benchmarks': BENCHMARKS,
      'PATCH /api/v1/detector-sets/dts_1': (body: unknown) => ({ json: { ...KEYED, ...(body as object) } }),
    });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Edit set' }));
    fireEvent.change(screen.getByLabelText('Set description'), { target: { value: 'Headlines people find funny' } });
    fireEvent.change(screen.getByLabelText('Set positive meaning'), { target: { value: 'Most readers laugh' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save description and meaning' }));
    await screen.findByTestId('edit-set-saved');
    expect(only(calls, 'PATCH', '/api/v1/detector-sets/dts_1').body).toEqual({ description: 'Headlines people find funny', positive_meaning: 'Most readers laugh' });
    // An unrelated field keeps its value after the patch.
    expect(screen.getByLabelText('Behaviour key')).toHaveValue('humor');
    expect(screen.getByTestId('set-description')).toHaveTextContent('Headlines people find funny');
  });

  it('monitored text: a role sends {kind: role, role_id}; a version sends version, split and column', async () => {
    const { calls } = routes({ 'GET /api/v1/curation/benchmarks': BENCHMARKS, 'PATCH /api/v1/detector-sets/dts_1': KEYED });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Edit set' }));
    fireEvent.change(screen.getByLabelText('Monitored role'), { target: { value: 'dsr_i' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save monitored text' }));
    await screen.findByTestId('edit-set-saved');
    expect(only(calls, 'PATCH', '/api/v1/detector-sets/dts_1').body).toEqual({ monitored_ref: { kind: 'role', role_id: 'dsr_i' } });
    fireEvent.change(screen.getByLabelText('Monitored text kind'), { target: { value: 'version' } });
    expect(screen.getByRole('button', { name: 'Save monitored text' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Monitored version ID'), { target: { value: 'v9' } });
    fireEvent.change(screen.getByLabelText('Monitored split'), { target: { value: 'live' } });
    fireEvent.change(screen.getByLabelText('Monitored column'), { target: { value: 'headline' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save monitored text' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2));
    expect(calls.filter((c) => c.method === 'PATCH')[1].body).toEqual({ monitored_ref: { kind: 'version', version_id: 'v9', split: 'live', column: 'headline' } });
  });

  it('benchmarks: picked from the catalogue (read for the first time here) plus a typed source ID', async () => {
    const { calls } = routes({ 'GET /api/v1/curation/benchmarks': BENCHMARKS, 'PATCH /api/v1/detector-sets/dts_1': KEYED });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Edit set' }));
    const old = await screen.findByLabelText('Benchmark Old bench');
    expect(old).toBeChecked();
    fireEvent.click(old);
    fireEvent.click(screen.getByLabelText('Benchmark Bench B'));
    fireEvent.change(screen.getByLabelText('More benchmark source IDs'), { target: { value: 'src_new' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save benchmarks' }));
    await screen.findByTestId('edit-set-saved');
    only(calls, 'GET', '/api/v1/curation/benchmarks');
    expect(only(calls, 'PATCH', '/api/v1/detector-sets/dts_1').body).toEqual({ benchmark_source_ids: ['src_b', 'src_new'] });
  });

  it('borrows rows from set: picked from the other sets, and "" clears it', async () => {
    const { calls } = routes({ 'GET /api/v1/curation/benchmarks': BENCHMARKS, 'PATCH /api/v1/detector-sets/dts_1': KEYED });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Edit set' }));
    const pick = screen.getByLabelText('Borrows rows from set');
    expect(pick).toHaveValue('dts_2');
    expect(within(pick).queryByText('humor-set')).toBeNull();
    fireEvent.change(pick, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save borrowed rows' }));
    await screen.findByTestId('edit-set-saved');
    expect(only(calls, 'PATCH', '/api/v1/detector-sets/dts_1').body).toEqual({ borrows_from_set_id: '' });
  });

  it('a refused patch is shown with its field problems, and nothing is called saved', async () => {
    routes({
      'GET /api/v1/curation/benchmarks': BENCHMARKS,
      'PATCH /api/v1/detector-sets/dts_1': () => ({ status: 422, json: { error: { code: 'benchmark_not_found', message: 'Source src_x is not a source here.', details: {} } } }),
    });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Edit set' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save benchmarks' }));
    expect(await screen.findByTestId('edit-set-refusal')).toHaveTextContent('Source src_x is not a source here.');
    expect(screen.queryByTestId('edit-set-saved')).toBeNull();
  });
});

describe('FR-PW2.9 Re-read or replace the behaviour definition', () => {
  it('Re-read sends one POST and shows the definition it replaced', async () => {
    const answer = {
      ...KEYED,
      behaviour_definition: {
        key: 'humor', definition_version: 3, positive_meaning: 'Most readers laugh', verified: true, source: 'catalogue',
        reread: { by: 'Ada', origin: 'operator', replaced: { definition_version: 2, positive_meaning: 'Funny to most readers', read_at: null, source: 'catalogue' }, set_positive_meaning_before: 'Funny to most readers' },
      },
      definition_reread: { from_version: 2, to_version: 3, positive_meaning_changed: true, versions_keep_theirs: true },
    };
    const { calls } = routes({ 'POST /api/v1/detector-sets/dts_1/behaviour-definition/reread': answer });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Re-read from miWorkbench' }));
    const shown = await screen.findByTestId('reread-replaced');
    expect(shown).toHaveTextContent('definition version 2 → 3');
    expect(shown).toHaveTextContent('It replaced version 2 (Funny to most readers, catalogue)');
    expect(only(calls, 'POST', '/api/v1/detector-sets/dts_1/behaviour-definition/reread').body).toBeUndefined();
    expect(screen.getByTestId('behaviour-definition')).toHaveTextContent('Most readers laugh');
  });

  it("the catalogue's refusal is shown verbatim, and the set keeps its definition", async () => {
    routes({
      'POST /api/v1/detector-sets/dts_1/behaviour-definition/reread': refusal(409, 'behaviour_not_in_catalogue', "The definition of 'humor' was not re-read: not catalogued. The set keeps the one it has."),
    });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Re-read from miWorkbench' }));
    expect(await screen.findByTestId('definition-refusal')).toHaveTextContent("The definition of 'humor' was not re-read: not catalogued. The set keeps the one it has.");
    expect(screen.getByTestId('behaviour-definition')).toHaveTextContent('Funny to most readers');
  });

  it('standalone: Re-read is disabled and names miWorkbench; Replace sends one PATCH with the pasted definition', async () => {
    useHealthStore.setState({ health: STANDALONE });
    const pasted = { key: 'humor', definition_version: 4, positive_meaning: 'People laugh', verified: false, source: 'supplied' };
    const { calls } = routes({ 'PATCH /api/v1/detector-sets/dts_1': { ...KEYED, behaviour_definition: pasted } });
    await openSet();
    expect(screen.getByRole('button', { name: 'Re-read from miWorkbench' })).toBeDisabled();
    expect(screen.getByTestId('reread-unavailable')).toHaveTextContent('Re-reading needs miWorkbench');
    fireEvent.click(screen.getByRole('button', { name: 'Replace definition' }));
    fireEvent.change(screen.getByLabelText('Recorded definition'), { target: { value: JSON.stringify(pasted) } });
    fireEvent.click(screen.getByRole('button', { name: 'Record this definition' }));
    await screen.findByTestId('definition-replaced');
    expect(only(calls, 'PATCH', '/api/v1/detector-sets/dts_1').body).toEqual({ behaviour_definition: pasted });
    expect(calls.filter((c) => c.path.endsWith('/reread'))).toHaveLength(0);
    expect(screen.getByTestId('behaviour-definition')).toHaveTextContent('People laugh');
  });

  it('a pasted text that is not JSON is refused before any request', async () => {
    const { calls } = routes();
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Replace definition' }));
    fireEvent.change(screen.getByLabelText('Recorded definition'), { target: { value: '{not json' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record this definition' }));
    expect(await screen.findByTestId('definition-refusal')).toHaveTextContent('The definition is not JSON');
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(0);
  });
});

describe('FR-PW2.10 Send all sets of a behaviour, as one POST /detector-sets/send', () => {
  it("lists the behaviour's sets and sends exactly those ids, private by default", async () => {
    const { calls } = routes({
      'POST /api/v1/detector-sets/send': () => ({ status: 202, json: { send_group_id: 'dsg_1', sends: [
        { set_id: 'dts_1', send_id: 'dsn_1', job_id: 'job_1', state: 'queued' },
        { set_id: 'dts_2', send_id: 'dsn_2', job_id: 'job_2', state: 'queued' },
      ] } }),
    });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Send all sets of this behaviour' }));
    const listed = await screen.findByTestId('group-send-sets');
    await waitFor(() => expect(listed).toHaveTextContent('humor-sub-1'));
    expect(listed).not.toHaveTextContent('tone-set');
    const list = calls.filter((c) => c.method === 'GET' && c.path.startsWith('/api/v1/detector-sets?'));
    expect(list.at(-1)!.path).toContain('behaviour_key=humor');
    fireEvent.change(within(screen.getByTestId('group-send')).getByLabelText('Hugging Face namespace'), { target: { value: 'hitsai' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send these 2 sets to miWorkbench' }));
    await screen.findByTestId('group-send-started');
    expect(only(calls, 'POST', '/api/v1/detector-sets/send').body).toEqual({ set_ids: ['dts_1', 'dts_2'], namespace: 'hitsai', visibility: 'private' });
  });

  it("the service's cap refusal is shown", async () => {
    routes({ 'POST /api/v1/detector-sets/send': refusal(422, 'too_many_sets', 'At most 1 set per send (DETECTOR_MAX_SETS_PER_SEND); 2 were named.') });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Send all sets of this behaviour' }));
    await waitFor(() => expect(screen.getByTestId('group-send-sets')).toHaveTextContent('humor-sub-1'));
    fireEvent.change(within(screen.getByTestId('group-send')).getByLabelText('Hugging Face namespace'), { target: { value: 'hitsai' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send these 2 sets to miWorkbench' }));
    expect(await screen.findByTestId('group-send-refusal')).toHaveTextContent('DETECTOR_MAX_SETS_PER_SEND');
  });

  it('standalone: disabled, naming miWorkbench', async () => {
    useHealthStore.setState({ health: STANDALONE });
    routes();
    await openSet();
    expect(screen.getByRole('button', { name: 'Send all sets of this behaviour' })).toBeDisabled();
    expect(screen.getByTestId('group-send-unavailable')).toHaveTextContent('Sending needs miWorkbench, which is not configured.');
  });
});

describe('FR-PW2.11 Plan leakage repair beside D-4', () => {
  it('sends one POST and shows the rows each role gives up', async () => {
    const plan = {
      set_id: 'dts_1', crossing_pairs: 14, leakage_report_id: 'lkr_1', rule: 'drop the smaller side',
      repairs: [{
        role_id: 'dsr_i', role: 'id_test', role_name: 'humor-set - in-distribution test', version_id: 'v1', split: 'test', rows_to_drop: 9,
        keeps_whole: [{ role_id: 'dsr_t', role: 'train' }],
        recipe_body: { format: 'dw.recipe/v1', steps: [{ operator: 'drop_leakage_pairs', version: '1', params: { report_id: 'lkr_1' } }] },
      }],
    };
    const { calls } = routes({ 'POST /api/v1/detector-sets/dts_1/checks': CHECKS, 'POST /api/v1/detector-sets/dts_1/leakage-repair/plan': plan });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Run checks' }));
    const d4 = await screen.findByTestId('check-D-4');
    fireEvent.click(within(d4).getByRole('button', { name: 'Plan leakage repair (records the leakage report)' }));
    const shown = await screen.findByTestId('repair-dsr_i');
    expect(shown).toHaveTextContent('In-distribution test');
    expect(shown).toHaveTextContent('gives up 9 rows');
    expect(shown).toHaveTextContent('Training rows kept whole');
    expect(only(calls, 'POST', '/api/v1/detector-sets/dts_1/leakage-repair/plan').body).toBeUndefined();
    fireEvent.click(screen.getByRole('button', { name: 'Open Recipes to save and build it' }));
    expect(window.location.hash).toBe('#/recipes');
  });
});

describe('FR-PW2.12 Compare probe and judge: AgreementReportView mounted for the first time', () => {
  const run = (id: string, kind: string) => ({ id, kind, state: 'completed', counts: {}, archived_at: null });
  const REPORT = {
    id: 'agr_1', version_id: 'v2', split: 'test', probe_label_run_id: 'lr_p', judge_label_run_id: 'lr_j', reference: {},
    figures: { rows_compared: 1200, probe_auroc: { value: 0.8123, ci_low: 0.79, ci_high: 0.83, n: 1200, n_positive: 500 }, judge_auroc: { value: 0.7712, ci_low: 0.75, ci_high: 0.79, n: 1180, n_positive: 490 }, agreement: 0.874, kappa: 0.71, n_agreement: 1180, caveat: null, disagreements: [] },
    judge_is_training_labeler: false, review_queue_id: 'rq_9', wording: 'Probe compared with a judge; not a ranking.', created_by: 'Ada', created_by_origin: 'operator', created_at: null,
  };

  it('sends one POST /agreement-reports with the form as filled, and renders the stored figures', async () => {
    const { calls } = routes({
      'GET /api/v1/label-runs': { items: [run('lr_p', 'probe_verdict'), run('lr_j', 'judge'), run('lr_x', 'classifier')], total: 3, page: 1, limit: 50 },
      'POST /api/v1/agreement-reports': () => ({ status: 201, json: REPORT }),
    });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Compare probe and judge' }));
    fireEvent.change(screen.getByLabelText('Rows compared'), { target: { value: 'dsr_o' } });
    fireEvent.change(await screen.findByLabelText('Probe label run'), { target: { value: 'lr_p' } });
    await waitFor(() => expect(screen.getByLabelText('Probe label run')).toHaveValue('lr_p'));
    fireEvent.change(screen.getByLabelText('Judge label run'), { target: { value: 'lr_j' } });
    fireEvent.click(screen.getByLabelText('Send disagreements to review'));
    fireEvent.click(screen.getByRole('button', { name: 'Compare and store the report' }));
    const view = await screen.findByTestId('agreement-report');
    expect(only(calls, 'POST', '/api/v1/agreement-reports').body).toEqual({
      version_id: 'v2', split: 'test', probe_label_run_id: 'lr_p', judge_label_run_id: 'lr_j',
      reference: { kind: 'label_column', column: 'label', positive_values: ['humorous'], negative_values: ['not_humorous'] },
      training_version_id: 'v1', send_disagreements_to_review: true,
    });
    expect(view).toHaveTextContent('1,200 rows');
    expect(view).toHaveTextContent('Probe AUROC 0.8123 [0.7900, 0.8300], n = 1,200');
    expect(view).toHaveTextContent('Agreement 87.4%');
    expect(screen.getByTestId('agreement-result')).toHaveTextContent('review queue rq_9');
  });

  it('standalone: with no probe-verdict run the action is disabled and names miServer', async () => {
    useHealthStore.setState({ health: STANDALONE });
    const { calls } = routes({ 'GET /api/v1/label-runs': { items: [run('lr_j', 'judge')], total: 1, page: 1, limit: 50 } });
    await openSet();
    fireEvent.click(screen.getByRole('button', { name: 'Compare probe and judge' }));
    expect(await screen.findByTestId('agreement-needs-probe')).toHaveTextContent('miServer');
    expect(screen.getByRole('button', { name: 'Compare and store the report' })).toBeDisabled();
    expect(calls.filter((c) => c.path === '/api/v1/agreement-reports')).toHaveLength(0);
  });
});

describe('FR-PW2.14 Mark as reward probe', () => {
  it('sends one POST /reward-marks {mistudio_probe_id, reason}; the badge shows the result', async () => {
    const { calls } = routes({
      'GET /api/v1/detector-sets/dts_1/results': RESULTS,
      'POST /api/v1/reward-marks': () => ({ status: 201, json: { id: 'rwm_1', mistudio_probe_id: 'pm_935fc9088482', reason: 'Used as the GRPO reward', marked_by: 'Ada', marked_at: null } }),
    });
    await openSet();
    const probe = await screen.findByTestId('probe-pm_935fc9088482');
    fireEvent.click(within(probe).getByRole('button', { name: 'Mark as reward probe' }));
    const record = within(probe).getByRole('button', { name: 'Record the reward mark' });
    expect(record).toBeDisabled();
    fireEvent.change(within(probe).getByLabelText('Reward reason for pm_935fc9088482'), { target: { value: 'Used as the GRPO reward' } });
    fireEvent.click(record);
    await waitFor(() => expect(within(screen.getByTestId('probe-pm_935fc9088482')).getByTestId('reward-badge')).toBeInTheDocument());
    expect(only(calls, 'POST', '/api/v1/reward-marks').body).toEqual({ mistudio_probe_id: 'pm_935fc9088482', reason: 'Used as the GRPO reward' });
  });

  it('standalone: Mark is disabled and names miWorkbench', async () => {
    useHealthStore.setState({ health: STANDALONE });
    routes({ 'GET /api/v1/detector-sets/dts_1/results': RESULTS });
    await openSet();
    const probe = await screen.findByTestId('probe-pm_935fc9088482');
    const mark = within(probe).getByRole('button', { name: 'Mark as reward probe' });
    expect(mark).toBeDisabled();
    expect(mark).toHaveAttribute('title', 'Marking a reward probe needs miWorkbench, which is not configured.');
  });
});

describe('FR-PW2.15 Show archived and Unarchive (D12)', () => {
  it('the list leaves archived sets out by default; Show archived lists them; Unarchive sends one POST', async () => {
    const archived = { ...KEYED, archived: true };
    const { calls } = routes({ 'POST /api/v1/detector-sets/dts_1/unarchive': { ...KEYED, archived: false } }, archived);
    render(<DetectorSetsPanel panel={getPanel('detector-sets')} />);
    await screen.findByTestId('set-card-humor-set');
    const first = calls.find((c) => c.method === 'GET' && c.path.startsWith('/api/v1/detector-sets?'))!;
    expect(first.path).toContain('archived=false');
    fireEvent.click(screen.getByTestId('show-archived-sets'));
    await waitFor(() => expect(calls.filter((c) => c.method === 'GET' && c.path.startsWith('/api/v1/detector-sets?'))).toHaveLength(2));
    expect(calls.filter((c) => c.method === 'GET' && c.path.startsWith('/api/v1/detector-sets?'))[1].path).not.toContain('archived=');
    fireEvent.click(screen.getByTestId('set-card-humor-set'));
    await screen.findByTestId('set-archived-note');
    expect(screen.queryByRole('button', { name: 'Archive' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Unarchive' }));
    await screen.findByRole('button', { name: 'Archive' });
    expect(only(calls, 'POST', '/api/v1/detector-sets/dts_1/unarchive').body).toBeUndefined();
    expect(screen.queryByTestId('set-archived-note')).toBeNull();
  });
});

describe('FR-PW2.13 Plan a minimal-pair chain; Start waits for a plan of the current form', () => {
  const TEMPLATES = { items: [{ id: 'gt_mp', name: 'minimal-pair-v1', version: 1, ref: 'minimal-pair-v1@1', kind: 'respond', description: null, body: {}, content_hash: 'a'.repeat(64), builtin: true, used: false, placeholders: ['prompt'] }], total: 1 };
  const PLAN = {
    stages: ['generate', 'scope', 'judge', 'pair'],
    generation: { seed_rows_available: 400, seed_rows_selected: 100, expected_requests: 100, warnings: [] },
    judge: { role: 'judge', model_id: 'judge-model-9b', identity: {}, rubric_id: 'rb_1', rubric_ref: 'humor/judge@1', allowed_verdicts: ['yes', 'no'], field_map: { text: 'text' } },
    flip_from: 'yes', flip_to: 'no', max_edit_chars: null, max_edit_words: null, judge_rows_at_most: 200,
  };
  const BODY = { input_version_id: 'v1', text_column: 'text', seed_splits: ['train'], sample_size: 100, respond_template_id: 'gt_mp', rubric_id: 'rb_1', flip_from: 'yes', flip_to: 'no', max_edit_words: null };

  it('sends one plan with the form body, enables Start only for that form, and shows every refusal', async () => {
    let refuse = false;
    const { calls } = mockFetch({
      'GET /api/v1/detector-sets': { items: [], total: 0 },
      'GET /api/v1/minimal-pair-chains': { items: [], total: 0 },
      'GET /api/v1/generation-templates': TEMPLATES,
      'POST /api/v1/minimal-pair-chains/plan': () => (refuse ? { status: 422, json: { error: { code: 'SEED_SPLIT_HELD_OUT', message: 'Seeds never come from a held-out split.', details: {} } } } : { json: PLAN }),
    });
    render(<DetectorSetsPanel panel={getPanel('detector-sets')} />);
    fireEvent.click(await screen.findByRole('button', { name: 'New minimal pairs' }));
    fireEvent.change(screen.getByLabelText('Seed version ID'), { target: { value: 'v1' } });
    fireEvent.change(screen.getByLabelText('Judge rubric ID'), { target: { value: 'rb_1' } });
    await waitFor(() => expect(screen.getByLabelText('Edit template')).toHaveValue('gt_mp'));
    const start = screen.getByRole('button', { name: 'Start minimal pairs' });
    expect(start).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Plan minimal pairs' }));
    const plan = await screen.findByTestId('chain-plan');
    expect(only(calls, 'POST', '/api/v1/minimal-pair-chains/plan').body).toEqual(BODY);
    expect(plan).toHaveTextContent('judge-model-9b with rubric humor/judge@1');
    expect(plan).toHaveTextContent('100 of 400 seed rows');
    expect(start).toBeEnabled();
    // A change to the form disables Start until that form is planned.
    fireEvent.change(screen.getByLabelText('Seed splits'), { target: { value: 'test' } });
    expect(start).toBeDisabled();
    expect(screen.getByTestId('chain-plan')).toHaveTextContent('plan it again before starting');
    refuse = true;
    fireEvent.click(screen.getByRole('button', { name: 'Plan minimal pairs' }));
    expect(await screen.findByTestId('chain-refusal')).toHaveTextContent('SEED_SPLIT_HELD_OUT');
    expect(start).toBeDisabled();
    expect(calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/minimal-pair-chains')).toHaveLength(0);
  });
});
