// ENH-014 PW2, FR-PW2.4 to FR-PW2.7 on the Rule signals screen: the rule-set document editor (start
// from empty, a stored version or a file; Validate; Preview on the unsaved document; Save with
// created false said), Archive and Unarchive with the archived toggle, Clone with substitutions, and
// Derive a rule set. Through the real store and API client over fetchMock: each action asserts the
// method, path and exact body of exactly one request.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { getPanel } from '@/config/panels';
import { useHealthStore } from '@/stores/healthStore';
import { useRuleSignalsStore } from '@/stores/ruleSignalsStore';
import { useVersionsStore } from '@/stores/versionsStore';
import { HEALTH, mockFetch, type Route } from '@/test/fetchMock';
import { VERSION } from '@/test/fixtures002';
import type { Health } from '@/types/api';

import { EMPTY_RULE_SET } from './RuleSetEditor';
import { RuleSignalsPanel } from './RuleSignalsPanel';

const DOC = {
  format: 'midataworks.rule-set/v1',
  name: 'words-rules',
  behaviour_key: 'key-one',
  description: 'Two invented words.',
  signals: [{ id: 'q', kind: 'pattern', pattern: 'quorbish' }],
  expressions: {},
  outputs: [{ column: 'hit', type: 'bool', value: { fired: 'q' } }],
  cases: [{ id: 'one', input: { text: 'quorbish' }, expect: { outputs: { hit: true } }, note: 'fires' }],
};
const SUMMARY = (archived = false) => ({
  name: 'words-rules', behaviour_key: 'key-one', version: 2, sha256: 'a'.repeat(64),
  counts: { signals: 1, outputs: 1, vetoes: 0, cases: 1 }, last_validation: null, archived,
});
const DETAIL = (archived = false) => ({
  name: 'words-rules', version: 2, behaviour_key: 'key-one', sha256: 'a'.repeat(64), archived, created_at: null,
  superseded_by: null, last_validation: null, used_by: [], next: { tool: 'x', args: {}, why: '' }, document: DOC,
});
const VALID = { valid: true, sha256: 'b'.repeat(64), problems: [], failing_cases: [], cases_run: 1, match: null, next: {}, next_steps: [] };
const INVALID = {
  valid: false, sha256: null, cases_run: 1, match: null, next: {}, next_steps: [],
  problems: [{ code: 'rule_set_invalid', message: 'signals[0].pattern is not a valid pattern', details: { pointer: '/signals/0/pattern' } }],
  failing_cases: [{ case: 'one', passed: false, mismatches: ['hit: expected true, got false'], expected: {}, actual: {}, signals: {}, deciding: {} }],
};
const SAVED = (created: boolean) => ({ name: 'words-rules', version: created ? 3 : 2, sha256: 'b'.repeat(64), behaviour_key: 'key-one', created, match: {}, next: {}, next_steps: [] });

function setup(extra: Record<string, Route | unknown> = {}) {
  let archived = false;
  const mock = mockFetch({
    'GET /api/v1/rule-sets': () => ({ json: { items: [SUMMARY(archived)], total: 1 } }),
    'GET /api/v1/rule-sets/words-rules': () => ({ json: DETAIL(archived) }),
    'GET /api/v1/validators': { items: [], total: 0 },
    'GET /api/v1/versions': { items: [{ ...VERSION, id: 'v-2' }], total: 1 },
    'POST /api/v1/rule-sets/words-rules/archive': () => {
      archived = true;
      return { json: { name: 'words-rules', behaviour_key: 'key-one', archived: true, archived_at: '2026-11-30T15:00:00Z', next: {}, next_steps: [] } };
    },
    'POST /api/v1/rule-sets/words-rules/unarchive': () => {
      archived = false;
      return { json: { name: 'words-rules', behaviour_key: 'key-one', archived: false, archived_at: null, next: {}, next_steps: [] } };
    },
    ...extra,
  });
  render(<RuleSignalsPanel panel={getPanel('rule-signals')} />);
  return mock;
}

const only = (calls: Array<{ method: string; path: string; body: unknown }>, method: string, path: string) =>
  calls.filter((c) => c.method === method && c.path.split('?')[0] === path);

async function openEditor() {
  fireEvent.click(await screen.findByRole('button', { name: 'New rule set' }));
  return screen.getByTestId('rule-set-editor');
}
const typeDoc = (editor: HTMLElement, doc: unknown) =>
  fireEvent.change(within(editor).getByLabelText('Rule set document (JSON)'), { target: { value: JSON.stringify(doc, null, 2) } });

describe('the rule-set editor (FR-PW2.4)', () => {
  beforeEach(() => useHealthStore.setState({ health: HEALTH as unknown as Health }));
  afterEach(() => {
    vi.unstubAllGlobals();
    useRuleSignalsStore.setState({ ruleSets: [], current: null, error: null, editorRefusal: null, editorPreview: null, cloneRefusal: null, deriveRefusal: null, derivation: null });
    useVersionsStore.setState({ versionList: [] });
  });

  it('starts from an empty document; Validate sends ONE request with the document as typed; a failed Validate keeps Save disabled', async () => {
    const { calls } = setup({ 'POST /api/v1/rule-sets/validate': INVALID });
    const editor = await openEditor();
    expect(JSON.parse((within(editor).getByLabelText('Rule set document (JSON)') as HTMLTextAreaElement).value)).toEqual(EMPTY_RULE_SET);
    const save = within(editor).getByRole('button', { name: 'Save the rule set' });
    expect(save).toBeDisabled();
    typeDoc(editor, DOC);
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Validate the document' })));
    const sent = only(calls, 'POST', '/api/v1/rule-sets/validate');
    expect(sent).toEqual([{ method: 'POST', path: '/api/v1/rule-sets/validate', body: { document: DOC } }]);
    expect(within(editor).getByTestId('rule-set-problems')).toHaveTextContent('rule_set_invalid at /signals/0/pattern: signals[0].pattern is not a valid pattern');
    expect(within(editor).getByTestId('rule-set-failing-cases')).toHaveTextContent('case one: hit: expected true, got false');
    expect(save).toBeDisabled();
    expect(within(editor).getByTestId('rule-set-save-note')).toHaveTextContent('The last Validate of this text failed');
  });

  it('a passing Validate enables Save; an edit disables it; Save sends ONE request and says when nothing changed', async () => {
    let saves = 0;
    const { calls } = setup({
      'POST /api/v1/rule-sets/validate': VALID,
      'POST /api/v1/rule-sets': () => ({ status: 201, json: SAVED(++saves === 1) }),
    });
    const editor = await openEditor();
    typeDoc(editor, DOC);
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Validate the document' })));
    const save = within(editor).getByRole('button', { name: 'Save the rule set' });
    expect(save).toBeEnabled();
    typeDoc(editor, { ...DOC, description: 'changed' });
    expect(save).toBeDisabled();
    expect(within(editor).getByTestId('rule-set-save-note')).toHaveTextContent('The text changed since the last Validate');
    typeDoc(editor, DOC);
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Validate the document' })));
    await act(async () => fireEvent.click(save));
    expect(only(calls, 'POST', '/api/v1/rule-sets')).toEqual([{ method: 'POST', path: '/api/v1/rule-sets', body: { document: DOC } }]);
    expect(within(editor).getByTestId('rule-set-saved')).toHaveTextContent('Saved words-rules version 3.');
    await act(async () => fireEvent.click(save));
    expect(only(calls, 'POST', '/api/v1/rule-sets')).toHaveLength(2);
    expect(within(editor).getByTestId('rule-set-saved')).toHaveAttribute('data-created', 'false');
    expect(within(editor).getByTestId('rule-set-saved')).toHaveTextContent('Nothing was stored: this document is the same as words-rules version 2.');
  });

  it('text that is not JSON is refused here and nothing is sent', async () => {
    const { calls } = setup();
    const editor = await openEditor();
    fireEvent.change(within(editor).getByLabelText('Rule set document (JSON)'), { target: { value: '{ "name": ' } });
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Validate the document' })));
    expect(within(editor).getByTestId('rule-set-editor-refusal')).toHaveTextContent('The document is not valid JSON');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
  });

  it('starts from a stored version (one read of that version) or an imported file', async () => {
    const { calls } = setup();
    const editor = await openEditor();
    await screen.findByTestId('rule-sets-table');
    fireEvent.click(within(editor).getByLabelText('A stored version'));
    fireEvent.change(within(editor).getByLabelText('Stored rule set'), { target: { value: 'words-rules' } });
    fireEvent.change(within(editor).getByLabelText('Stored version'), { target: { value: '2' } });
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Load this version' })));
    expect(calls.filter((c) => c.path === '/api/v1/rule-sets/words-rules?version=2')).toHaveLength(1);
    expect(JSON.parse((within(editor).getByLabelText('Rule set document (JSON)') as HTMLTextAreaElement).value)).toEqual(DOC);
    fireEvent.click(within(editor).getByLabelText('An imported file'));
    const file = new File([JSON.stringify({ ...DOC, name: 'from-file' })], 'r.json', { type: 'application/json' });
    await act(async () => fireEvent.change(within(editor).getByLabelText('Rule set file'), { target: { files: [file] } }));
    await waitFor(() => expect(JSON.parse((within(editor).getByLabelText('Rule set document (JSON)') as HTMLTextAreaElement).value).name).toBe('from-file'));
  });

  it('Preview runs the UNSAVED document on one text: one request with the document and the text', async () => {
    const preview = { sha256: 'b'.repeat(64), spans_unit: 'code_points', signals: { q: { fired: true, spans: [[0, 8]], substrings: [], outputs: [] } }, vetoed: false, outputs: { hit: true }, deciding: {} };
    const { calls } = setup({ 'POST /api/v1/rule-sets/preview': preview });
    const editor = await openEditor();
    typeDoc(editor, DOC);
    fireEvent.change(within(editor).getByLabelText('Text to preview with the draft'), { target: { value: 'quorbish here' } });
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0); // typing sends nothing
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Preview the draft' })));
    expect(only(calls, 'POST', '/api/v1/rule-sets/preview')).toEqual([{ method: 'POST', path: '/api/v1/rule-sets/preview', body: { document: DOC, text: 'quorbish here' } }]);
    expect(within(editor).getByTestId('rule-set-draft-preview')).toHaveTextContent('q fired');
  });

  it('works with both siblings absent (nothing here needs miServer or miWorkbench)', async () => {
    useHealthStore.setState({
      health: { ...HEALTH, dependencies: { ...HEALTH.dependencies, millm: { ok: false, reason: 'not configured', configured: false }, mistudio: { ok: false, reason: 'not configured', configured: false } } } as unknown as Health,
    });
    const { calls } = setup({ 'POST /api/v1/rule-sets/validate': VALID });
    const editor = await openEditor();
    typeDoc(editor, DOC);
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Validate the document' })));
    expect(only(calls, 'POST', '/api/v1/rule-sets/validate')).toHaveLength(1);
    expect(within(editor).getByRole('button', { name: 'Save the rule set' })).toBeEnabled();
  });
});

describe('archive, unarchive and clone (FR-PW2.5, FR-PW2.6)', () => {
  beforeEach(() => useHealthStore.setState({ health: HEALTH as unknown as Health }));
  afterEach(() => {
    vi.unstubAllGlobals();
    useRuleSignalsStore.setState({ ruleSets: [], current: null, error: null, cloneRefusal: null });
  });

  it('Archive is one request; the set then shows only under the toggle, where Unarchive is one request', async () => {
    // The list answers by its query: an archived rule set only with include_archived=true.
    let archived = false;
    const listed = mockFetch({
      'GET /api/v1/rule-sets': () => ({ json: { items: [SUMMARY(archived)], total: 1 } }),
      'GET /api/v1/rule-sets?limit=200': () => ({ json: { items: archived ? [] : [SUMMARY(false)], total: archived ? 0 : 1 } }),
      'GET /api/v1/rule-sets/words-rules': () => ({ json: DETAIL(archived) }),
      'POST /api/v1/rule-sets/words-rules/archive': () => {
        archived = true;
        return { json: { name: 'words-rules', behaviour_key: 'key-one', archived: true, archived_at: '2026-11-30T15:00:00Z' } };
      },
      'POST /api/v1/rule-sets/words-rules/unarchive': () => {
        archived = false;
        return { json: { name: 'words-rules', behaviour_key: 'key-one', archived: false, archived_at: null } };
      },
    });
    render(<RuleSignalsPanel panel={getPanel('rule-signals')} />);
    fireEvent.click(await screen.findByRole('button', { name: 'words-rules' }));
    const detail = await screen.findByTestId('rule-set-detail');
    await act(async () => fireEvent.click(within(detail).getByRole('button', { name: 'Archive rule set' })));
    expect(only(listed.calls, 'POST', '/api/v1/rule-sets/words-rules/archive')).toEqual([
      { method: 'POST', path: '/api/v1/rule-sets/words-rules/archive', body: {} },
    ]);
    await waitFor(() => expect(screen.getByTestId('rule-sets-empty')).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText('Show archived rule sets'));
    const table = await screen.findByTestId('rule-sets-table');
    await act(async () => fireEvent.click(within(table).getAllByRole('button', { name: 'Unarchive rule set' })[0]));
    expect(only(listed.calls, 'POST', '/api/v1/rule-sets/words-rules/unarchive')).toEqual([
      { method: 'POST', path: '/api/v1/rule-sets/words-rules/unarchive', body: {} },
    ]);
  });

  it('Clone sends ONE request with the body as entered, and shows the difference', async () => {
    const cloned = { ...SAVED(true), name: 'words-copy', version: 1, behaviour_key: 'key-two', cloned_from: { name: 'words-rules', version: 2, sha256: 'a'.repeat(64) }, difference: [{ op: 'replace', path: '/signals/0/pattern', old: 'quorbish', new: 'zantimere' }] };
    const { calls } = setup({ 'POST /api/v1/rule-sets/words-rules/clone': () => ({ status: 201, json: cloned }) });
    fireEvent.click(await screen.findByRole('button', { name: 'words-rules' }));
    const detail = await screen.findByTestId('rule-set-detail');
    fireEvent.click(within(detail).getByRole('button', { name: 'Clone' }));
    const form = within(detail).getByTestId('rule-set-clone-form');
    fireEvent.change(within(form).getByLabelText('New rule set name'), { target: { value: 'words-copy' } });
    fireEvent.change(within(form).getByLabelText('New behaviour key'), { target: { value: 'key-two' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add a substitution' }));
    fireEvent.change(within(form).getByLabelText('Substitution 1 JSON Pointer'), { target: { value: '/signals/0/pattern' } });
    fireEvent.change(within(form).getByLabelText('Substitution 1 value (JSON)'), { target: { value: '"zantimere"' } });
    await act(async () => fireEvent.click(within(form).getByRole('button', { name: 'Clone as a new rule set' })));
    expect(only(calls, 'POST', '/api/v1/rule-sets/words-rules/clone')).toEqual([
      {
        method: 'POST',
        path: '/api/v1/rule-sets/words-rules/clone',
        body: { version: 2, new_name: 'words-copy', new_behaviour_key: 'key-two', substitutions: [{ pointer: '/signals/0/pattern', value: 'zantimere' }], replacement_cases: [] },
      },
    ]);
    expect(within(form).getByTestId('rule-set-cloned')).toHaveTextContent('replace /signals/0/pattern from "quorbish" to "zantimere"');
  });

  it('a clone that fails its cases shows the failing cases, and nothing new is listed', async () => {
    const { calls } = setup({
      'POST /api/v1/rule-sets/words-rules/clone': () => ({
        status: 422,
        json: { error: { code: 'clone_cases_failed', message: 'The clone fails 1 case(s); supply replacement cases for them. Nothing was saved.', details: { failing_cases: [{ case: 'one', mismatches: ['hit: expected true, got false'] }], replace_case_ids: ['one'] } } },
      }),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'words-rules' }));
    const detail = await screen.findByTestId('rule-set-detail');
    fireEvent.click(within(detail).getByRole('button', { name: 'Clone' }));
    const form = within(detail).getByTestId('rule-set-clone-form');
    fireEvent.change(within(form).getByLabelText('New rule set name'), { target: { value: 'words-copy' } });
    await act(async () => fireEvent.click(within(form).getByRole('button', { name: 'Clone as a new rule set' })));
    expect(only(calls, 'POST', '/api/v1/rule-sets/words-rules/clone')).toHaveLength(1);
    expect(within(form).getByTestId('rule-set-clone-refusal')).toHaveTextContent('Nothing was saved');
    expect(within(form).getByTestId('rule-set-clone-failing')).toHaveTextContent('case one: hit: expected true, got false');
    expect(within(screen.getByTestId('rule-sets-table')).queryByRole('button', { name: 'words-copy' })).toBeNull();
    expect(only(calls, 'GET', '/api/v1/rule-sets')).toHaveLength(1); // a refused clone reads nothing again
  });
});

describe('Derive a rule set (FR-PW2.7)', () => {
  const STARTED = { derivation_id: 'rdv_0123456789abcdef01234567', job_id: 'job_9', status: 'queued', next: {}, next_steps: [] };
  const QUEUED = { id: STARTED.derivation_id, job_id: 'job_9', source_version_id: 'v-2', status: 'queued', state: null, result: null, completed_at: null };
  beforeEach(() => useHealthStore.setState({ health: HEALTH as unknown as Health }));
  afterEach(() => {
    vi.unstubAllGlobals();
    useRuleSignalsStore.setState({ derivation: null, deriveRefusal: null, error: null });
    useVersionsStore.setState({ versionList: [] });
  });

  async function fill() {
    fireEvent.click(await screen.findByRole('tab', { name: 'Derivations' }));
    const form = screen.getByTestId('derive-rule-set-form');
    await waitFor(() => expect(within(form).getAllByRole('option').length).toBeGreaterThan(1));
    fireEvent.change(within(form).getByLabelText('Labelled version'), { target: { value: 'v-2' } });
    fireEvent.change(within(form).getByLabelText('Label column'), { target: { value: 'label' } });
    fireEvent.change(within(form).getByLabelText('Positive label values'), { target: { value: 'funny, 1' } });
    fireEvent.change(within(form).getByLabelText('Derived behaviour key'), { target: { value: 'humor' } });
    fireEvent.change(within(form).getByLabelText('Held-out share (%)'), { target: { value: '25' } });
    return form;
  }

  it('sends ONE start with the form, then reads the derivation by the id it answered', async () => {
    const { calls } = setup({
      'POST /api/v1/rule-derivations': () => ({ status: 202, json: STARTED }),
      [`GET /api/v1/rule-derivations/${STARTED.derivation_id}`]: QUEUED,
    });
    const form = await fill();
    await act(async () => fireEvent.click(within(form).getByRole('button', { name: 'Derive a rule set' })));
    expect(only(calls, 'POST', '/api/v1/rule-derivations')).toEqual([
      {
        method: 'POST',
        path: '/api/v1/rule-derivations',
        body: { source_version_id: 'v-2', text_column: 'text', label_column: 'label', positive_values: ['funny', '1'], behaviour_key: 'humor', held_out_fraction: 0.25 },
      },
    ]);
    expect(calls.filter((c) => c.path === `/api/v1/rule-derivations/${STARTED.derivation_id}`)).toHaveLength(1);
    expect(await screen.findByTestId('derivation-detail')).toHaveTextContent(STARTED.derivation_id);
    expect(screen.getByLabelText('Derivation id')).toHaveValue(STARTED.derivation_id);
  });

  it('a missing or non-binary label column is refused at once, naming the column', async () => {
    const { calls } = setup({
      'POST /api/v1/rule-derivations': () => ({ status: 422, json: { error: { code: 'label_column_not_binary', message: 'The column label holds 3 classes; a derivation needs exactly two.', details: { column: 'label' } } } }),
    });
    const form = await fill();
    await act(async () => fireEvent.click(within(form).getByRole('button', { name: 'Derive a rule set' })));
    expect(only(calls, 'POST', '/api/v1/rule-derivations')).toHaveLength(1);
    expect(within(form).getByTestId('derive-refusal')).toHaveTextContent('The column label holds 3 classes');
    expect(screen.queryByTestId('derivation-detail')).toBeNull();
  });
});
