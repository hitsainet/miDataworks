// ENH-014 PW2 FR-PW2.31 - .34 on the real Publish and export screen, store and API client over a
// fetch stub: the reward-bundle tab, Validate for TRL, Push card only (disabled without a Hugging
// Face token) and the Configurations section. Each asserts the method, path and body of exactly one
// request; removing a store call or a mount turns its test red.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { PublishPanel } from '@/components/panels/PublishPanel';
import { getPanel } from '@/config/panels';
import { useCurationStore } from '@/stores/curationStore';
import { useLabelingStore } from '@/stores/labelingStore';
import { usePublishStore } from '@/stores/publishStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { mockFetch } from '@/test/fetchMock';
import type { PublishRecord } from '@/types/publishing';

type Call = { method: string; path: string; body: unknown };
const only = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path.split('?')[0] === path);

const VERSIONS = { items: [{ id: 'v1', dataset_id: 'd1', dataset_name: 'humor', target_type: 'detector', number: 1, state: 'completed', is_head: true }], total: 1 };
const RUBRIC = { id: 'rub_1', name: 'helpful', version: 2, ref: 'helpful@2', content_hash: 'h', style: 'pointwise', body: { allowed_verdicts: ['1', '2', '3'] }, used: false, created_by: 'Ada', created_by_origin: 'operator', created_at: '' };
const PAIRWISE = { ...RUBRIC, id: 'rub_2', name: 'compare', style: 'pairwise' };
const PUBLISHED: PublishRecord = {
  id: 'pub_1', job_id: 'job_p', version_id: 'v1', build_id: 'pbld_1', kind: 'version', repo_id: 'mistudio/humor', requested_visibility: 'private',
  visibility_after: 'private', commit: 'abcdef0123', status: 'published', check_snapshot: null, started_by: 'Ada', started_by_origin: 'operator',
  send_id: null, error: null, created_at: '', completed_at: '', files: [],
};
const setting = (isSet: boolean) => [{ key: 'hf_token', value: isSet ? '****' : null, is_sensitive: true, is_set: isSet, category: 'hub', description: '', type: 'secret' }];

function routes(extra: Record<string, unknown> = {}, opts: { token?: boolean; publishes?: PublishRecord[] } = {}) {
  return mockFetch({
    'GET /api/v1/versions': VERSIONS,
    'GET /api/v1/publishes': { items: opts.publishes ?? [], total: (opts.publishes ?? []).length },
    'GET /api/v1/exports': { items: [], total: 0 },
    'GET /api/v1/settings': setting(opts.token ?? false),
    'GET /api/v1/endpoint-roles': [],
    'GET /api/v1/config-versions': { items: [], total: 0 },
    'GET /api/v1/rubrics': [RUBRIC, PAIRWISE],
    ...extra,
  });
}

const renderPanel = async () => {
  await act(async () => {
    render(<PublishPanel panel={getPanel('publish')} />);
  });
  await waitFor(() => expect(screen.getByRole('option', { name: 'humor v1' })).toBeInTheDocument());
  fireEvent.change(screen.getByLabelText('Version'), { target: { value: 'v1' } });
};

afterEach(() => {
  vi.unstubAllGlobals();
  usePublishStore.setState({ build: null, checkRun: null, draft: null, job: null, lastPublish: null, error: null, notice: null, publishes: [], exports: [], configVersions: [], configError: null, selection: { versionId: '', repoId: '', visibility: 'private', prose: '', labelColumn: '' } });
  useSettingsStore.setState({ settings: [], loaded: false });
  useLabelingStore.setState({ rubrics: [] });
  useCurationStore.setState({ running: {}, errors: {} });
});

describe('FR-PW2.31 Export a reward bundle', () => {
  it('the third tab sends one POST /exports with target reward_bundle, the rubric and the judge', async () => {
    const { calls } = routes({ 'POST /api/v1/exports': { export_id: 'exp_1', job_id: 'job_e' }, 'GET /api/v1/jobs/job_e': { id: 'job_e', status: 'queued', progress: 0 } });
    await renderPanel();
    const panel = screen.getByTestId('export-panel');
    fireEvent.click(within(panel).getByRole('tab', { name: 'Reward bundle' }));
    const rubric = await within(panel).findByLabelText('Rubric');
    await waitFor(() => expect(within(rubric).getByRole('option', { name: 'helpful v2 (pointwise)' })).toBeInTheDocument());
    expect(within(rubric).queryByRole('option', { name: /compare/ })).toBeNull(); // pairwise gives no verdict per completion
    const exportButton = within(panel).getByRole('button', { name: 'Export a reward bundle' });
    expect(exportButton).toBeDisabled();
    fireEvent.change(rubric, { target: { value: 'rub_1' } });
    fireEvent.change(within(panel).getByLabelText('Judge model'), { target: { value: ' org/judge ' } });
    fireEvent.change(within(panel).getByLabelText('Reward per verdict'), { target: { value: '{"1": 0, "2": 0.5, "3": 1}' } });
    fireEvent.change(within(panel).getByLabelText('Seed'), { target: { value: '7' } });
    fireEvent.click(exportButton);
    await waitFor(() => expect(only(calls, 'POST', '/api/v1/exports')).toHaveLength(1));
    expect(only(calls, 'POST', '/api/v1/exports')[0].body).toEqual({
      target: 'reward_bundle', version_id: 'v1', rubric_id: 'rub_1', judge_model_id: 'org/judge', verdict_scores: { '1': 0, '2': 0.5, '3': 1 }, seed: 7,
    });
  });

  it('a reward per verdict that is not a JSON object of numbers is refused before anything is sent', async () => {
    const { calls } = routes();
    await renderPanel();
    const panel = screen.getByTestId('export-panel');
    fireEvent.click(within(panel).getByRole('tab', { name: 'Reward bundle' }));
    await waitFor(() => expect(within(panel).getByRole('option', { name: 'helpful v2 (pointwise)' })).toBeInTheDocument());
    fireEvent.change(within(panel).getByLabelText('Rubric'), { target: { value: 'rub_1' } });
    fireEvent.change(within(panel).getByLabelText('Judge model'), { target: { value: 'org/judge' } });
    fireEvent.change(within(panel).getByLabelText('Reward per verdict'), { target: { value: '{"1": "high"}' } });
    expect(within(panel).getByRole('alert')).toHaveTextContent('JSON object of numbers');
    expect(within(panel).getByRole('button', { name: 'Export a reward bundle' })).toBeDisabled();
    expect(only(calls, 'POST', '/api/v1/exports')).toHaveLength(0);
  });

  it('the two existing tabs send the bodies they sent before', async () => {
    const { calls } = routes({ 'POST /api/v1/exports': { export_id: 'exp_1', job_id: 'job_e' }, 'GET /api/v1/jobs/job_e': { id: 'job_e', status: 'queued', progress: 0 } });
    await renderPanel();
    const panel = screen.getByTestId('export-panel');
    fireEvent.click(within(panel).getByRole('button', { name: 'Export DPO files' }));
    await waitFor(() => expect(only(calls, 'POST', '/api/v1/exports')).toHaveLength(1));
    fireEvent.click(within(panel).getByRole('tab', { name: 'miForge set' }));
    fireEvent.click(within(panel).getByRole('button', { name: 'Export to miForge' }));
    await waitFor(() => expect(only(calls, 'POST', '/api/v1/exports')).toHaveLength(2));
    expect(only(calls, 'POST', '/api/v1/exports').map((c) => c.body)).toEqual([
      { target: 'trl', version_id: 'v1', trl_type: 'dpo', format: 'parquet', label_column: null },
      { target: 'miforge_set', version_id: 'v1', miforge_set_kind: 'prompt_set', format: 'parquet', label_column: null },
    ]);
  });
});

describe('FR-PW2.32 Validate for TRL', () => {
  it('sends one POST /versions/{id}/trl-validation with the chosen TRL type and shows the findings, without exporting', async () => {
    const { calls } = routes({
      'POST /api/v1/versions/v1/trl-validation': {
        version_id: 'v1', target_type: 'kto', trl_version: '0.29.0', valid: false, rows: 2208, variant: ['prompt', 'completion', 'label'],
        failures: [{ rule: 'label_is_bool', column: 'label', row_key: 'k'.repeat(64), message: 'label must be true or false' }],
        failure_counts: { label_is_bool: 3 }, not_checked: [],
      },
    });
    await renderPanel();
    const panel = screen.getByTestId('export-panel');
    fireEvent.change(within(panel).getByRole('combobox', { name: /Type/ }), { target: { value: 'kto' } });
    fireEvent.click(within(panel).getByRole('button', { name: 'Validate for TRL' }));
    expect(await within(panel).findByTestId('trl-validation')).toHaveTextContent('Not valid for TRL 0.29.0 kto: label_is_bool failed on 3 rows (of 2,208 rows).');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toEqual([{ method: 'POST', path: '/api/v1/versions/v1/trl-validation', body: { target_type: 'kto' } }]);
  });
});

describe('FR-PW2.33 Push card only', () => {
  it('with a token: one POST /publishes/{id}/card carrying the prose', async () => {
    const { calls } = routes(
      { 'POST /api/v1/publishes/pub_1/card': () => ({ status: 201, json: { publish_id: 'pub_2', job_id: 'job_k', request_digest: 'd' } }), 'GET /api/v1/jobs/job_k': { id: 'job_k', status: 'queued', progress: 0 } },
      { token: true, publishes: [PUBLISHED] },
    );
    await renderPanel();
    const button = await screen.findByRole('button', { name: 'Push card only for mistudio/humor' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    const editor = screen.getByTestId('push-card-pub_1');
    fireEvent.change(within(editor).getByLabelText('Dataset card'), { target: { value: '# humor\n\nNew words.' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Push the card to mistudio/humor' }));
    await waitFor(() => expect(only(calls, 'POST', '/api/v1/publishes/pub_1/card')).toHaveLength(1));
    expect(only(calls, 'POST', '/api/v1/publishes/pub_1/card')[0].body).toEqual({ card_prose: '# humor\n\nNew words.' });
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
    await waitFor(() => expect(screen.queryByTestId('push-card-pub_1')).toBeNull());
  });

  it('without a token: disabled, with the reason, and nothing is sent', async () => {
    const { calls } = routes({}, { token: false, publishes: [PUBLISHED] });
    await renderPanel();
    const button = await screen.findByRole('button', { name: 'Push card only for mistudio/humor' });
    expect(button).toBeDisabled();
    expect(screen.getByTestId('push-card-reason-pub_1')).toHaveTextContent('Set a Hugging Face token in Settings to push a card to the Hub.');
    fireEvent.click(button);
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
  });
});

describe('FR-PW2.34 Configurations', () => {
  const ROW = { id: 'cfg_1', kind: 'grader', name: 'short-answers', number: 1, plugin: 'rule', body: { plugin: 'rule', params: {} }, body_sha256: 'e'.repeat(64), body_format: 'dw.grader-config/v1', parent_id: null as string | null, created_by: 'Ada', created_by_origin: 'operator', created_at: '2026-11-30T15:00:00Z' };

  it('lists the versions and saves a new one with one POST /config-versions (kind, name, body, parent)', async () => {
    let stored = [ROW];
    const { calls } = routes({
      'GET /api/v1/config-versions': () => ({ json: { items: stored, total: stored.length } }),
      'POST /api/v1/config-versions': (body: unknown) => {
        const row = { ...ROW, id: 'cfg_2', number: 2, parent_id: 'cfg_1', ...(body as object) };
        stored = [...stored, row];
        return { status: 201, json: row };
      },
    });
    await renderPanel();
    const section = screen.getByTestId('config-versions');
    expect(await within(section).findByText('grader · short-answers v1')).toBeInTheDocument();
    fireEvent.click(within(section).getByRole('button', { name: 'New configuration version' }));
    fireEvent.change(within(section).getByLabelText('Configuration kind'), { target: { value: 'grader' } });
    fireEvent.change(within(section).getByLabelText('Configuration name'), { target: { value: 'short-answers' } });
    fireEvent.change(within(section).getByLabelText('Configuration body'), { target: { value: '{"plugin": "rule", "params": {"max_length": 200}}' } });
    fireEvent.change(within(section).getByLabelText('Parent version'), { target: { value: 'cfg_1' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save configuration version' }));
    await waitFor(() => expect(within(section).getByText('grader · short-answers v2')).toBeInTheDocument());
    const posts = only(calls, 'POST', '/api/v1/config-versions');
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({ kind: 'grader', name: 'short-answers', body: { plugin: 'rule', params: { max_length: 200 } }, parent_id: 'cfg_1' });
  });

  it('a name outside the server rule is refused locally (nothing sent), and the server refusal shows in the same section', async () => {
    const { calls } = routes({
      'POST /api/v1/config-versions': () => ({ status: 422, json: { error: { code: 'VALIDATION_ERROR', message: "name: String should match pattern '^[a-z0-9][a-z0-9-]{0,99}$'", details: {} } } }),
    });
    await renderPanel();
    const section = screen.getByTestId('config-versions');
    fireEvent.click(within(section).getByRole('button', { name: 'New configuration version' }));
    fireEvent.change(within(section).getByLabelText('Configuration name'), { target: { value: 'Short_Answers' } });
    expect(within(section).getByTestId('config-local-refusal')).toHaveTextContent('lower-case letters, digits and hyphens');
    const save = within(section).getByRole('button', { name: 'Save configuration version' });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(only(calls, 'POST', '/api/v1/config-versions')).toHaveLength(0);
    // A name the local rule passes but the server refuses (the server is the authority): its message shows.
    fireEvent.change(within(section).getByLabelText('Configuration name'), { target: { value: 'ok-name' } });
    fireEvent.click(within(section).getByRole('button', { name: 'Save configuration version' }));
    expect(await within(section).findByTestId('config-error')).toHaveTextContent('should match pattern');
    expect(only(calls, 'POST', '/api/v1/config-versions')).toHaveLength(1);
  });
});
