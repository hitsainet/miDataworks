// ENH-014 FR-PW2.44: standalone everywhere PW2 touches. Every screen PW2 changed renders with BOTH
// siblings absent (miWorkbench and miServer not configured) and with every list empty, and nothing
// throws: no error boundary, no uncaught error. Each sibling-only action's disabled state and its
// sentence naming the app is pinned beside its FR (pw2DetectorSets.test.tsx: Re-read, group send,
// probe-and-judge comparison, reward mark; standalone.test.tsx: send and refresh); this test pins
// the sentences themselves name the app, so a reworded one cannot drop the name.
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { CodeRulesPanel } from '@/components/codeRules/CodeRulesPanel';
import { needsProbeRun } from '@/components/detectorSets/AgreementReportForm';
import { REREAD_NEEDS_MIWORKBENCH } from '@/components/detectorSets/BehaviourDefinitionPanel';
import { GROUP_SEND_NEEDS_MIWORKBENCH } from '@/components/detectorSets/GroupSend';
import { CalibrationPanel } from '@/components/panels/CalibrationPanel';
import { DatasetsPanel } from '@/components/panels/DatasetsPanel';
import { DetectorSetsPanel } from '@/components/panels/DetectorSetsPanel';
import { LabelRunsPanel } from '@/components/panels/LabelRunsPanel';
import { NewDatasetPanel } from '@/components/panels/NewDatasetPanel';
import { PublishPanel } from '@/components/panels/PublishPanel';
import { RecipesPanel } from '@/components/panels/RecipesPanel';
import { SettingsPanel } from '@/components/panels/SettingsPanel';
import { RuleSignalsPanel } from '@/components/rules/RuleSignalsPanel';
import { getPanel, type ActivePanel } from '@/config/panels';
import { useHealthStore } from '@/stores/healthStore';
import { HEALTH } from '@/test/fetchMock';
import { META as SOURCES_META } from '@/test/fixtures001';
import { META as DATASETS_META } from '@/test/fixtures002';
import type { Health } from '@/types/api';

if (!('ResizeObserver' in globalThis)) {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

const BOTH_ABSENT: Health = {
  ...(HEALTH as unknown as Health),
  dependencies: {
    ...(HEALTH as unknown as Health).dependencies,
    mistudio: { ok: false, reason: 'not configured', configured: false },
    millm: { ok: false, reason: 'not configured', configured: false },
  } as Health['dependencies'],
};

/** A fresh, standalone installation: the reads that answer an object or a bare list answer their
 * real empty shape, every other GET an empty page, and every other call a refusal. Nothing here
 * may make a screen throw. */
const SHAPED: Record<string, unknown> = {
  '/api/v1/sources/meta': SOURCES_META,
  '/api/v1/datasets/meta': DATASETS_META,
  '/api/v1/settings': [],
  '/api/v1/endpoint-roles': [],
  '/api/v1/agent-access': { mcp_public_url: null, mcp: { reachable: false, categories: null, reason: 'not set' }, gated_actions: {}, label_threshold: 5000, label_window_hours: 24, approval_ttl_hours: 24, activity: { window: 'last hour', identities: [], sessions: 0, requests: 0 } },
  '/api/v1/settings/environment': { settings: [], history: [] },
  '/api/v1/settings/pin': { configured: false, bypass_active: false, session_valid: false, session_ttl_s: 1800, header: 'X-Settings-Pin-Session' },
  '/api/v1/settings/model-families': { aliases: [], history: [], preview: null },
  '/api/v1/settings/shortcut-level': { margin_pp: 10, source: 'code_default', level: { margin_pp: 10, source: 'code_default', set_by: null, set_at: null, reason: null }, history: [] },
};
function emptyBackend() {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === 'string' ? input : input.toString();
    const method = (init?.method ?? 'GET').toUpperCase();
    if (path.startsWith('/api/health')) return new Response(JSON.stringify(BOTH_ABSENT), { status: 200 });
    const shaped = SHAPED[path.split('?')[0]];
    if (method === 'GET' && shaped !== undefined) return new Response(JSON.stringify(shaped), { status: 200 });
    if (method === 'GET') {
      return new Response(JSON.stringify({ items: [], total: 0, page: 1, limit: 50 }), { status: 200 });
    }
    return new Response(JSON.stringify({ error: { code: 'NOT_FOUND', message: 'none', details: {} } }), { status: 404 });
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  useHealthStore.setState({ health: null, unreachable: false });
});

const SCREENS: Array<[ActivePanel, (p: { panel: ReturnType<typeof getPanel> }) => React.ReactElement]> = [
  ['datasets', DatasetsPanel],
  ['new-dataset', NewDatasetPanel],
  ['recipes', RecipesPanel],
  ['label-runs', LabelRunsPanel],
  ['calibration', CalibrationPanel],
  ['detector-sets', DetectorSetsPanel],
  ['rule-signals', RuleSignalsPanel],
  ['code-rules', CodeRulesPanel],
  ['publish', PublishPanel],
  ['settings', SettingsPanel],
];

describe('FR-PW2.44: every screen PW2 touched renders standalone', () => {
  it.each(SCREENS)('%s renders with both siblings absent and nothing throws', async (id, Panel) => {
    useHealthStore.setState({ health: BOTH_ABSENT });
    const errors: unknown[] = [];
    const onError = (event: ErrorEvent) => errors.push(event.error);
    window.addEventListener('error', onError);
    const fetched = emptyBackend();
    try {
      render(<Panel panel={getPanel(id)} />);
      await waitFor(() => expect(fetched).toHaveBeenCalled());
      await waitFor(() => expect(screen.queryByText('Something went wrong')).toBeNull());
    } finally {
      window.removeEventListener('error', onError);
    }
    expect(errors).toEqual([]);
  });

  it('each sibling-only sentence names the app it needs', () => {
    expect(REREAD_NEEDS_MIWORKBENCH).toContain('miWorkbench');
    expect(GROUP_SEND_NEEDS_MIWORKBENCH).toContain('miWorkbench');
    expect(needsProbeRun(true)).toContain('miServer');
  });
});
