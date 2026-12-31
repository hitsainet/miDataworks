// Train D4 (2026-11-29; ENH-011 DW-1 3.1). Live check 3.1 failed: a floored recipe's guided draft was
// saved without its floor. The browser tab was older than the DW-1 fix; the ingress logged the first
// PUT's answer at 539 bytes, the body with a blank step added and no floor. These tests drive the
// whole New dataset panel (the real stores and API client over a fetch stub that keeps state the way
// the backend does), replay the operator's sequence, and assert the payloads reaching the drafts API
// and the body each save saw. guidedCurate.test.tsx tests the Curate step alone; this is the save.
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { resetOperatorChoices } from '@/components/recipes/operatorChoices';
import { useDraftsStore } from '@/stores/draftsStore';
import { mockFetch } from '@/test/fetchMock';
import { META } from '@/test/fixtures002';
import { CURATE_LIST, DEDUP_EXACT } from '@/test/fixtures003';
import type { OperatorEntry } from '@/types/operators';
import type { DraftWrite, RecipeDraft } from '@/types/recipes';

// empty_content as the backend serves it: no settings (operators/native/curation/filters.py).
const EMPTY_CONTENT: OperatorEntry = {
  ...DEDUP_EXACT, name: 'empty_content', ref: 'empty_content@1.0.0', kind: 'filter',
  description: 'Drops rows whose content columns are all empty or whitespace.',
  manifest: { ...DEDUP_EXACT.manifest!, name: 'empty_content', kind: 'filter', params_schema: { type: 'object', properties: {}, required: [], additionalProperties: false } },
};
const STEP = { operator: 'empty_content', version: '1.0.0', params: {} };
// The live draft 1d8a48ba, as the suite agent wrote it.
const LIVE: RecipeDraft = {
  id: 'draft-1', recipe_id: 'rec-1', dataset_id: null, name: 'TEST dw1-3-1 floored guided draft',
  body: { format: 'dw.recipe/v1', steps: [STEP], visibility_floor: 'private_only' },
  step_labels: ['Drop empty rows'], inputs: [], flow_state: { step: 'curate', choices: {} }, updated_by: 'agent:dataworks-mcp', updated_at: '',
};
const PANEL = { id: 'new-dataset', label: 'New dataset', title: 'New dataset', subtitle: 'Seven steps.', icon: () => null, feature: '002' };

/** The backend's drafts routes over one stored row: PUT stores what is sent, GET answers it, a save
 * refuses a step with no operator (as the registry does) and records the body it saved. */
function backend(carried: string[] = []) {
  let stored: RecipeDraft = structuredClone(LIVE);
  const saves: Array<{ status: number; body: unknown }> = [];
  const { calls } = mockFetch({
    'GET /api/v1/datasets/meta': META,
    'GET /api/v1/recipe-drafts/draft-1': () => ({ json: stored }),
    'GET /api/v1/operators': CURATE_LIST,
    'GET /api/v1/operators/empty_content/1.0.0': EMPTY_CONTENT,
    'PUT /api/v1/recipe-drafts/draft-1': (sent: unknown) => {
      stored = { ...stored, ...(sent as Partial<RecipeDraft>) };
      return { json: stored };
    },
    'POST /api/v1/recipes/validate': { valid: true, body_errors: [], steps: [] },
    'POST /api/v1/recipe-drafts/draft-1/save': () => {
      const blank = (stored.body.steps ?? []).some((s) => !s.operator);
      saves.push({ status: blank ? 422 : 201, body: structuredClone(stored.body) });
      return blank
        ? { status: 422, json: { error: { code: 'recipe_invalid', message: 'The recipe is not runnable: steps [2] have problems.', details: {} } } }
        : { status: 201, json: { id: 'rev-2', recipe_id: 'rec-1', revision_number: 2, body: stored.body, step_labels: stored.step_labels, carried_declarations: carried } };
    },
  });
  const puts = () => calls.filter((c) => c.method === 'PUT').map((c) => c.body as Partial<DraftWrite>);
  return { saves, puts };
}

const flush = () => act(() => useDraftsStore.getState().flushDraft());

beforeEach(() => {
  resetOperatorChoices();
  window.localStorage.setItem('midataworks-guided-draft', JSON.stringify({ id: 'draft-1' }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  useDraftsStore.setState({ draft: null, validation: null, validatedKey: null, error: null });
});

describe('the guided save keeps a floored recipe floored (train D4, DW-1 3.1)', () => {
  it("replays the operator's live sequence: every draft write and the saved body keep visibility_floor", async () => {
    const { NewDatasetPanel } = await import('@/components/panels/NewDatasetPanel');
    const { saves, puts } = backend();
    render(<NewDatasetPanel panel={PANEL as never} />);
    const note = await screen.findByLabelText('Note for step 1');

    // 14:22 ET: a blank step added, then a save the backend refuses.
    fireEvent.click(screen.getByRole('button', { name: 'Add another step' }));
    await flush();
    fireEvent.click(screen.getByRole('button', { name: 'Save draft as recipe' }));
    await waitFor(() => expect(saves).toHaveLength(1));
    expect(saves[0].status).toBe(422);
    // 14:24 ET: the blank step removed, the note rewritten, saved.
    fireEvent.click(screen.getByRole('button', { name: 'Remove step 2' }));
    fireEvent.change(note, { target: { value: 'Keep empty rows' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft as recipe' }));
    await waitFor(() => expect(saves).toHaveLength(2));

    expect(saves[1]).toEqual({ status: 201, body: { format: 'dw.recipe/v1', steps: [STEP], visibility_floor: 'private_only' } });
    // The first write is the one the stale tab got wrong (539 bytes: a blank step, no floor).
    const written = puts();
    expect(written.length).toBeGreaterThanOrEqual(2);
    expect(written[0].body).toEqual({ format: 'dw.recipe/v1', steps: [STEP, { operator: '', version: '', params: {} }], visibility_floor: 'private_only' });
    for (const w of written) expect(w.body?.visibility_floor).toBe('private_only');
    expect(written.at(-1)?.step_labels).toEqual(['Keep empty rows']);
  });

  it('says so when the save kept a declaration the draft had lost', async () => {
    const { NewDatasetPanel } = await import('@/components/panels/NewDatasetPanel');
    const { saves } = backend(['visibility_floor']);
    render(<NewDatasetPanel panel={PANEL as never} />);
    fireEvent.change(await screen.findByLabelText('Note for step 1'), { target: { value: 'Keep empty rows' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft as recipe' }));
    await waitFor(() => expect(saves).toHaveLength(1));
    expect(await screen.findByTestId('carried-declarations')).toHaveTextContent("This draft had lost the recipe's visibility floor; the saved revision keeps it.");
  });

  it('a save that carried nothing says nothing', async () => {
    const { NewDatasetPanel } = await import('@/components/panels/NewDatasetPanel');
    const { saves } = backend([]);
    render(<NewDatasetPanel panel={PANEL as never} />);
    fireEvent.change(await screen.findByLabelText('Note for step 1'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft as recipe' }));
    await waitFor(() => expect(saves).toHaveLength(1));
    await waitFor(() => expect(useDraftsStore.getState().saving).toBe(false));
    expect(screen.queryByTestId('carried-declarations')).toBeNull();
  });

  it('a step with no settings says that its note changes nothing (the live "Keep empty rows" note)', async () => {
    const { NewDatasetPanel } = await import('@/components/panels/NewDatasetPanel');
    backend();
    render(<NewDatasetPanel panel={PANEL as never} />);
    expect(await screen.findByTestId('step-no-settings')).toHaveTextContent('This step has no settings: it always does what its description says. Its note does not change that');
    expect(screen.getByText(/a note only, it does not change what the step does/)).toBeInTheDocument();
  });
});

describe('the drafts store keeps an edit made while a save is in flight (train D4)', () => {
  it("a PUT's answer does not overwrite a newer edit, and the next flush sends it", async () => {
    const draft: RecipeDraft = structuredClone(LIVE);
    let release: () => void = () => undefined;
    const sent: Array<Partial<DraftWrite>> = [];
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as Partial<DraftWrite>;
      sent.push(body);
      if (sent.length === 1) await new Promise<void>((r) => { release = r; });
      return new Response(JSON.stringify({ ...draft, ...body }), { status: 200 });
    }));
    useDraftsStore.setState({ draft });
    const { updateDraft, flushDraft } = useDraftsStore.getState();
    updateDraft({ step_labels: ['first'] });
    const first = flushDraft();
    await waitFor(() => expect(sent).toHaveLength(1));
    updateDraft({ step_labels: ['second'] }); // while the first PUT is in flight
    release();
    await first;
    expect(useDraftsStore.getState().draft?.step_labels).toEqual(['second']);
    await act(() => useDraftsStore.getState().flushDraft());
    expect(sent.map((b) => b.step_labels)).toEqual([['first'], ['second']]);
  });
});
