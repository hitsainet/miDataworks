// ENH-014 FR-PW2.43: every UI caller of the nine row-sending entry points shows the override box on a
// marked-data refusal (409 SENSITIVE_DATA_EXTERNAL_ENDPOINT), and its "Run it now" sends the refused
// request exactly once more.
//
// The list comes from the backend: `ENTRIES` in backend/src/services/endpoint_data_guard.py. A new
// entry there turns this file red until it is listed below, either with its UI call sites or with
// the reason it has none. A new UI caller of an entry's client function turns it red too (the
// caller scan), until it is listed as a wired site or exempted with its reason.
//
// Each wired site renders its REAL component over the real store and API client (fetchMock), is
// refused, and must show the box; then "Allow this run once" sends one POST /endpoint-overrides with
// exactly details.next.args plus the reason, and "Run it now" sends the refused request once more.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { NewStandardRunForm } from '@/components/generation/NewStandardRunForm';
import { NewSteeredPairForm } from '@/components/generation/NewSteeredPairForm';
import { LabelStep } from '@/components/labeling/LabelStep';
import { OperatorDetail } from '@/components/operators/OperatorDetail';
import { useGenerationStore } from '@/stores/generationStore';
import { useHealthStore } from '@/stores/healthStore';
import { useLabelingStore } from '@/stores/labelingStore';
import { useOperatorsStore } from '@/stores/operatorsStore';
import { HEALTH, mockFetch, type Route } from '@/test/fetchMock';
import { DROP_SHORT } from '@/test/fixtures003';
import { PLAN, TEMPLATE } from '@/test/fixtures005';
import { OVERRIDE_OUT, refusedThen } from '@/test/fixturesOverride';
import type { Health } from '@/types/api';
import type { LabelRunStart } from '@/types/labeling';
import type { Plan as GenPlan, RunCreate } from '@/types/generation';

const SRC = join(__dirname, '..');
const GUARD = join(__dirname, '../../../backend/src/services/endpoint_data_guard.py');

/** The keys of `ENTRIES: dict[str, str] = { ... }`, read from the backend source. */
function backendEntries(): string[] {
  const source = readFileSync(GUARD, 'utf8');
  const block = source.match(/^ENTRIES: dict\[str, str\] = \{\n([\s\S]*?)\n\}/m);
  if (!block) throw new Error('ENTRIES not found in endpoint_data_guard.py: the layout changed, read it again');
  // Every quoted key at the entry indent (review of train PW2: `[a-z_]+` skipped a key with a digit
  // and the count stayed 9, so a new entry went unseen). Every line that opens an entry must parse.
  const keys = [...block[1].matchAll(/^ {4}"([^"]+)":/gm)].map((m) => m[1]);
  const opened = block[1].split('\n').filter((line) => /^ {4}\S/.test(line));
  if (opened.length !== keys.length) throw new Error(`ENTRIES has ${opened.length} entry lines, ${keys.length} read: the layout changed, read it again`);
  return keys;
}

interface Site {
  name: string;
  /** The refused request, as fetchMock keys it. */
  route: string;
  ok: unknown;
  role?: string;
  /** Other routes the screen reads while it renders. */
  routes?: Record<string, unknown>;
  ui: () => ReactElement;
  /** Sends the request through the real store (or the screen's own button). */
  trigger: () => Promise<void>;
}

const LABEL_BODY = {
  input_version_id: 'v1',
  role: 'classifier',
  template_id: 'tpl_1',
  question: 'Is it funny?',
  field_map: { text: 'text' },
  threshold_positive: 0.7,
  threshold_negative: 0.3,
} as unknown as LabelRunStart;
const RUN_BODY = {
  mode: 'standard',
  input_version_id: 'v1',
  prompt_column: 'prompt',
  seed_splits: ['train'],
  sample_size: 10,
  target_type: 'sft',
} as RunCreate;
const GEN_PLAN: GenPlan = {
  mode: 'standard', target_type: 'sft', held_out: { present: false, splits: [], origin_version_id: null }, seed_rows_available: 10,
  seed_rows_selected: 10, responses_per_prompt: 1, expected_requests: 10, stages: ['respond'], engine_path: 'native', server_kind: 'openai',
  resident_model: null, model_revision: null, snapshots: [], differing_index: null, generator_identities: [], judge_identity: null,
  independence: 'not_checked', pinned_expected: null, warnings: [],
};
const LABEL_ROUTES = {
  'GET /api/v1/decision-templates': [TEMPLATE],
  'GET /api/v1/rubrics': [],
  'GET /api/v1/versions': { items: [], total: 0 },
  'GET /api/v1/labeling/probes': { items: [], resident_model: null },
  'GET /api/v1/calibration-status': () => ({ status: 404, json: { error: { code: 'NOT_FOUND', message: 'none', details: {} } } }),
};
const GEN_ROUTES = { 'GET /api/v1/versions': { items: [], total: 0 }, 'GET /api/v1/generation-templates': { items: [], total: 0, page: 1, limit: 50 } };

/** Each entry: its UI sites, or why it has none. `callers` lists every file that calls one of the
 *  entry's client functions, wired or exempt, so a new caller is noticed. */
const ENTRIES: Record<string, { client: string[]; sites: Site[]; exempt: Record<string, string> }> = {
  label_run: {
    client: ['labelingApi.plan(', 'labelingApi.start('],
    sites: [
      { name: 'Label step: the plan', route: 'GET /api/v1/label-runs/plan', ok: PLAN, routes: LABEL_ROUTES, ui: () => <LabelStep versionId={null} />, trigger: () => useLabelingStore.getState().fetchPlan(LABEL_BODY) },
      { name: 'Label step: the start', route: 'POST /api/v1/label-runs', ok: { id: 'lr_1', state: 'queued' }, routes: LABEL_ROUTES, ui: () => <LabelStep versionId={null} />, trigger: async () => void (await useLabelingStore.getState().startRun(LABEL_BODY)) },
    ],
    exempt: {},
  },
  label_sample: {
    client: ['labelingApi.sample('],
    sites: [{ name: 'Label step: Try it on a sample', route: 'POST /api/v1/labeling/sample', ok: { rows: [] }, routes: LABEL_ROUTES, ui: () => <LabelStep versionId={null} />, trigger: () => useLabelingStore.getState().runSample(LABEL_BODY) }],
    exempt: {},
  },
  keep_share: {
    client: ['labelingApi.startKeepShare('],
    sites: [{ name: 'Label step: the keep-share estimate', route: 'POST /api/v1/labeling/keep-share', ok: { job_id: 'job_ks', room: 'r' }, routes: LABEL_ROUTES, ui: () => <LabelStep versionId={null} />, trigger: () => useLabelingStore.getState().startKeepShare(LABEL_BODY) }],
    exempt: {},
  },
  generation_run: {
    client: ['generationApi.plan(', 'generationApi.start('],
    sites: [
      { name: 'Standard run: the plan', route: 'POST /api/v1/generation-runs/plan', role: 'generation', ok: GEN_PLAN, routes: GEN_ROUTES, ui: () => <NewStandardRunForm onStarted={() => undefined} />, trigger: async () => void (await useGenerationStore.getState().planRun(RUN_BODY)) },
      { name: 'Standard run: the start', route: 'POST /api/v1/generation-runs', role: 'generation', ok: { id: 'gr_1', state: 'queued' }, routes: GEN_ROUTES, ui: () => <NewStandardRunForm onStarted={() => undefined} />, trigger: async () => void (await useGenerationStore.getState().start(RUN_BODY)) },
      { name: 'Steered pairs: the plan', route: 'POST /api/v1/generation-runs/plan', role: 'generation', ok: GEN_PLAN, routes: GEN_ROUTES, ui: () => <NewSteeredPairForm onStarted={() => undefined} />, trigger: async () => void (await useGenerationStore.getState().planRun({ ...RUN_BODY, mode: 'steered_pairs' })) },
    ],
    exempt: {},
  },
  operator_preview: {
    client: ['operatorsApi.preview('],
    sites: [
      {
        name: 'Operator detail: Preview on a sample',
        route: 'POST /api/v1/operators/fx_drop_short/1/preview',
        role: 'judge',
        ok: { status: 'done', preview_id: 'p', result: { empty: true, message: 'No rows to preview.', kept: [], dropped: [], columns: [], sample_size: 0 } },
        ui: () => <OperatorDetail entry={DROP_SHORT} onBack={() => undefined} />,
        trigger: async () => {
          fireEvent.change(screen.getByLabelText('Version ID to sample from'), { target: { value: 'v1' } });
          await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Preview on a sample' })));
        },
      },
    ],
    exempt: {
      'stores/curationStore.ts': 'previews cell_balancer, which calls no model: the guard reads only model-calling previews (operators/preview.py _row_data returns None)',
    },
  },
  generation_preview: {
    client: [],
    sites: [],
    exempt: {
      '(none)': 'the Try-on-sample panel sends only typed prompts (generationApi.preview has no input_version_id), which the backend sends as NO_ROW_DATA (services/generation/run_service.py preview)',
    },
  },
  profile: {
    client: [],
    sites: [],
    exempt: {
      '(none)': "refused inside the report: the embedding figure is not_computed with the refusal (services/curation/profile_service.py embedding_near_duplicates); no UI request is answered 409",
    },
  },
  diversity: {
    client: [],
    sites: [],
    exempt: { '(none)': 'refused in the worker: the job fails with result.error (workers/diversity_tasks.py); POST /versions/{id}/diversity only queues it' },
  },
  build_step: {
    client: [],
    sites: [],
    exempt: { '(none)': 'refused in the build worker (operators/executor.py data_for_build); the build request only queues it' },
  },
};

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

const SITE_FILES: Record<string, string[]> = {
  label_run: ['stores/labelingStore.ts'],
  label_sample: ['stores/labelingStore.ts'],
  keep_share: ['stores/labelingStore.ts'],
  generation_run: ['stores/generationStore.ts'],
  operator_preview: ['stores/operatorsStore.ts'],
};

describe('the override box covers every row-sending entry point (FR-PW2.43)', () => {
  it('lists exactly the backend ENTRIES', () => {
    const entries = backendEntries();
    expect(entries).toHaveLength(9);
    expect([...entries].sort()).toEqual(Object.keys(ENTRIES).sort());
  });

  it('every caller of an entry client function is a wired site or exempt with its reason', () => {
    const files = sources(SRC).filter((f) => !relative(SRC, f).startsWith('api/'));
    expect(files.length).toBeGreaterThan(50);
    const found: string[] = [];
    for (const [entry, spec] of Object.entries(ENTRIES)) {
      for (const call of spec.client) {
        const callers = files.filter((f) => readFileSync(f, 'utf8').includes(call)).map((f) => relative(SRC, f));
        expect(callers.length, `${entry}: nothing calls ${call}`).toBeGreaterThan(0);
        for (const caller of callers) {
          found.push(caller);
          const listed = (SITE_FILES[entry] ?? []).includes(caller) || caller in spec.exempt;
          expect(listed, `${entry}: ${caller} calls ${call} and is neither a wired site nor exempt`).toBe(true);
        }
      }
    }
    expect(found.length).toBeGreaterThan(5);
  });

  const cases = Object.entries(ENTRIES).flatMap(([entry, spec]) => spec.sites.map((site) => [entry, site] as const));

  beforeEach(() => {
    useHealthStore.setState({ health: HEALTH as unknown as Health });
    useLabelingStore.setState({ plan: null, planError: null, planErrorCode: null, planErrorDetails: {}, planRefusal: null, error: null, endpointRefusal: null, sample: null, keepShare: null, started: null, approval: null });
    useGenerationStore.setState({ plan: null, planError: null, planOverride: null });
    useOperatorsStore.setState({ previews: {}, statistics: {}, fieldErrors: [] });
  });
  afterEach(() => vi.unstubAllGlobals());

  it.each(cases)('%s: %o shows the box, files the override once and resends once', async (entry, site) => {
    const { calls } = mockFetch({
      ...(site.routes ?? {}),
      [site.route]: refusedThen(entry, site.ok, 1, site.role),
      'POST /api/v1/endpoint-overrides': { ...OVERRIDE_OUT, entry },
    } as Record<string, Route | unknown>);
    render(site.ui());
    await act(async () => site.trigger());
    const box = await screen.findByTestId('endpoint-override-box');
    expect(box).toHaveAttribute('data-entry', entry);
    expect(within(box).getByTestId('endpoint-override-facts')).toHaveTextContent('api.external.example');
    expect(within(box).getByTestId('endpoint-override-marked')).toHaveTextContent('version v1: marked sensitive');
    const [method, path] = site.route.split(' ');
    const refused = calls.filter((c) => c.method === method && c.path.split('?')[0] === path);
    expect(refused).toHaveLength(1);

    fireEvent.change(within(box).getByLabelText(/Why this one run may send marked rows/), { target: { value: '  The operator owns this endpoint.  ' } });
    await act(async () => fireEvent.click(within(box).getByRole('button', { name: 'Allow this run once' })));
    const filed = calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/endpoint-overrides');
    expect(filed).toHaveLength(1);
    expect(filed[0].body).toEqual({
      entry,
      role: site.role ?? 'classifier',
      version_ids: ['v1'],
      source_ids: ['src_2'],
      declared: [],
      request: refused[0].body ?? { query: true },
      reason: 'The operator owns this endpoint.',
    });

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Run it now' })));
    await waitFor(() => expect(calls.filter((c) => c.method === method && c.path.split('?')[0] === path)).toHaveLength(2));
    const resent = calls.filter((c) => c.method === method && c.path.split('?')[0] === path);
    expect(resent[1].path).toBe(resent[0].path);
    expect(resent[1].body).toEqual(resent[0].body);
    // Once: the box is gone (the resend succeeded) and nothing else was sent to that route.
    await waitFor(() => expect(screen.queryByTestId('endpoint-override-box')).toBeNull());
    expect(screen.queryByRole('button', { name: 'Run it now' })).toBeNull();
    expect(calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/endpoint-overrides')).toHaveLength(1);
  });
});
