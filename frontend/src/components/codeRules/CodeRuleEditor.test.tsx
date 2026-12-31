// ENH-014 PW2, FR-PW2.1 to FR-PW2.3: write, test and save a code rule on the Code rules screen.
// Through the real store and API client over fetchMock. Each action is ONE request with the editor's
// exact body; Save stays disabled until a Test of the current bytes passed; Save opens the review
// (built from CodeRuleCard's parts) and needs the confirmation; a 403 PIN_REQUIRED asks for the PIN
// once and sends the save once more; with CODE_RULES_ENABLED off Save says the switch's sentence.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerPinPrompter } from '@/api/pinSession';
import { getPanel } from '@/config/panels';
import { useCodeRulesStore } from '@/stores/codeRulesStore';
import { useHealthStore } from '@/stores/healthStore';
import { HEALTH, mockFetch, type Route } from '@/test/fetchMock';
import type { Health } from '@/types/api';

import { CONFIRMATION, DRY_RUN_SENTENCE, SWITCHED_OFF } from './CodeRuleEditor';
import { CodeRulesPanel } from './CodeRulesPanel';

const SHA = 'ab12'.repeat(16);
const OLD_SHA = 'ef56'.repeat(16);
const SOURCE = 'def count_digits(text, params):\n    return sum(c.isdigit() for c in text)\n';
const CASES = [{ id: 'two', function: 'count_digits', params: {}, text: 'a1b2', expect: { count: 2 }, source: { kind: 'constructed' } }];
const DOCUMENT = {
  runner_contract: 'midataworks.runner/v1',
  source: SOURCE,
  functions: [{ name: 'count_digits', output: { type: 'count' } }],
  params_schema: { type: 'object' },
  derived_from: { sources: ['ISO 8601'], statement: 'digits are 0-9' },
};
const PASSED = {
  code_sha256: SHA, contract_version: '1.0', bundle_digest: 'b', limits: {},
  cases: [{ id: 'two', function: 'count_digits', expected: { count: 2 }, result: { count: 2 }, passed: true }],
  all_cases_passed: true, texts: [], runner_capacity_exhausted: false, next: {}, next_steps: [],
};
const FAILED = { ...PASSED, all_cases_passed: false, cases: [{ ...PASSED.cases[0], result: { count: 1 }, passed: false }] };
const SAVED = { id: 'cr_3', name: 'digits', version: 3, behaviour_key: 'fixture-gamma', code_sha256: SHA, created: true, approval_state: 'approved', case_results: PASSED.cases, next: {}, next_steps: [] };
const STORED_V2 = {
  name: 'digits', version: 2, behaviour_key: 'fixture-gamma', code_sha256: OLD_SHA, runner_contract: '1.0',
  document: { ...DOCUMENT, source: 'def count_digits(text, params):\n    return 0\n' },
  cases: CASES, approval: { state: 'approved', pending_approvals: [], history: [], history_rows: 0 },
  contract_status: null, superseded_by: null, archived: false, created_by: 'Ada', created_by_origin: 'operator',
  created_at: '2026-11-30T15:00:00Z', used_by: { recorded: true, versions: [] },
};
const SAVED_V3 = { ...STORED_V2, version: 3, code_sha256: SHA, document: DOCUMENT };

function setup(extra: Record<string, Route | unknown> = {}, enabled = true) {
  let saved = false;
  const mock = mockFetch({
    'GET /api/v1/code-rules': () => ({ json: { items: saved ? [{ name: 'digits', behaviour_key: 'fixture-gamma', version: 3, code_sha256: SHA, approval_state: 'approved', functions: ['count_digits'], last_case_result: null, archived: false }] : [{ name: 'digits', behaviour_key: 'fixture-gamma', version: 2, code_sha256: OLD_SHA, approval_state: 'approved', functions: ['count_digits'], last_case_result: null, archived: false }], total: 1 } }),
    'GET /api/v1/code-rules/digits/versions/2': STORED_V2,
    'GET /api/v1/code-rules/digits/versions/3': SAVED_V3,
    'GET /api/v1/code-rules/approvals': { code_sha256: SHA, state: 'unknown', pending_approvals: [], history: [], history_rows: 0 },
    'GET /api/v1/runner/contract': { contract_version: '1.0', code_rules_enabled: enabled },
    'POST /api/v1/code-rules/test': PASSED,
    ...extra,
    'POST /api/v1/code-rules': (body: unknown) => {
      const route = extra['POST /api/v1/code-rules'] as Route | undefined;
      const answer = route ? route(body) : { status: 201, json: SAVED };
      if ((answer.status ?? 200) < 300) saved = true;
      return answer;
    },
  });
  render(<CodeRulesPanel panel={getPanel('code-rules')} />);
  return mock;
}

async function fillNew() {
  fireEvent.click(await screen.findByTestId('code-rule-new'));
  const editor = screen.getByTestId('code-rule-editor');
  fireEvent.change(within(editor).getByLabelText('Code rule name'), { target: { value: 'digits' } });
  fireEvent.change(within(editor).getByLabelText('Code rule behaviour key'), { target: { value: 'fixture-gamma' } });
  fireEvent.change(within(editor).getByLabelText('Python source'), { target: { value: SOURCE } });
  fireEvent.change(within(editor).getByLabelText(/Signal functions/), { target: { value: 'count_digits' } });
  fireEvent.change(within(editor).getByLabelText(/Parameter schema/), { target: { value: '{"type": "object"}' } });
  fireEvent.change(within(editor).getByLabelText('Derived from sources'), { target: { value: 'ISO 8601\n' } });
  fireEvent.change(within(editor).getByLabelText('Derived from statement'), { target: { value: 'digits are 0-9' } });
  fireEvent.change(within(editor).getByLabelText(/^Cases/), { target: { value: JSON.stringify(CASES) } });
  return editor;
}

const posts = (calls: Array<{ method: string; path: string; body: unknown }>, path: string) => calls.filter((c) => c.method === 'POST' && c.path === path);

describe('the code-rule editor (FR-PW2.1, .2, .3)', () => {
  beforeEach(() => {
    useHealthStore.setState({ health: { ...HEALTH, dependencies: { ...HEALTH.dependencies, runner: { ok: true, reason: null } } } as unknown as Health });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    useCodeRulesStore.setState({ items: [], current: null, error: null, refusal: null, notice: null, lastCaseResults: null, enabled: null, testRefusal: null, saveRefusal: null });
  });

  it('Test sends ONE dry run with the unsaved bytes; Save waits for a passing Test of THESE bytes', async () => {
    const { calls } = setup();
    const editor = await fillNew();
    expect(within(editor).getByTestId('code-rule-dry-run-sentence')).toHaveTextContent(DRY_RUN_SENTENCE);
    const save = within(editor).getByTestId('code-rule-save');
    expect(save).toBeDisabled();
    expect(within(editor).getByTestId('code-rule-save-note')).toHaveTextContent('Test the code first');
    fireEvent.change(within(editor).getByLabelText('Texts to try'), { target: { value: 'x9\n\n' } });
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
    const tests = posts(calls, '/api/v1/code-rules/test');
    expect(tests).toHaveLength(1);
    expect(tests[0].body).toEqual({ document: DOCUMENT, cases: CASES, texts: ['x9'] });
    expect(within(editor).getByTestId('code-rule-test-result')).toHaveAttribute('data-passed', 'true');
    expect(save).toBeEnabled();
    // One byte changed after the Test disables Save until Test runs again.
    fireEvent.change(within(editor).getByLabelText('Python source'), { target: { value: `${SOURCE} ` } });
    expect(save).toBeDisabled();
    expect(within(editor).getByTestId('code-rule-save-note')).toHaveTextContent('changed since the last Test');
    fireEvent.change(within(editor).getByLabelText('Python source'), { target: { value: SOURCE } });
    expect(save).toBeEnabled(); // the bytes the Test covered, again
    expect(posts(calls, '/api/v1/code-rules')).toHaveLength(0);
  });

  it('a failing case keeps Save disabled; a runner refusal is shown as its reason, never as "did not fire"', async () => {
    let n = 0;
    setup({
      'POST /api/v1/code-rules/test': () =>
        ++n === 1
          ? { json: FAILED }
          : { status: 503, json: { error: { code: 'runner_unavailable', message: 'The code-rule runner cannot be reached (no answer within the retry budget); nothing was run or stored.', details: {} } } },
    });
    const editor = await fillNew();
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
    expect(within(editor).getByTestId('code-rule-test-result')).toHaveAttribute('data-passed', 'false');
    expect(within(editor).getByTestId('code-rule-save')).toBeDisabled();
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
    const refusal = within(editor).getByTestId('code-rule-test-refusal');
    expect(refusal).toHaveAttribute('data-code', 'runner_unavailable');
    expect(refusal).toHaveTextContent('The runner could not run the test (runner_unavailable)');
    expect(refusal).not.toHaveTextContent('did not fire');
    expect(within(editor).getByTestId('code-rule-save')).toBeDisabled();
  });

  it('Save opens the review with every element, needs the confirmation, and sends ONE save with the exact document', async () => {
    const { calls } = setup();
    const editor = await fillNew();
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
    await act(async () => fireEvent.click(within(editor).getByTestId('code-rule-save')));
    const review = await screen.findByTestId('code-rule-save-review');
    expect(within(review).getByTestId('code-rule-review-hash')).toHaveTextContent(SHA);
    expect(within(review).getByTestId('code-rule-review-source')).toHaveTextContent('return sum(c.isdigit() for c in text)');
    await waitFor(() => expect(within(review).getByTestId('code-rule-diff')).toBeInTheDocument());
    expect(within(review).getByText('Against version 2.')).toBeInTheDocument();
    expect(within(review).getByTestId('code-rule-diff')).toHaveTextContent(/-\s+return 0/);
    expect(within(review).getByTestId('code-rule-review-functions')).toHaveTextContent('count_digits');
    expect(within(review).getByTestId('code-rule-review-schema')).toHaveTextContent('"type": "object"');
    expect(within(review).getByTestId('code-rule-case-results')).toHaveTextContent('passed');
    expect(within(review).getByTestId('code-rule-review-modules')).toHaveTextContent('Not reported by a dry run');
    await waitFor(() => expect(within(review).getByTestId('code-rule-state')).toHaveAttribute('data-state', 'unknown'));
    const confirm = within(review).getByRole('button', { name: 'Save and approve this code' });
    expect(confirm).toBeDisabled();
    expect(review).toHaveTextContent(CONFIRMATION);
    fireEvent.click(within(review).getByTestId('code-rule-confirm'));
    await act(async () => fireEvent.click(confirm));
    const saves = posts(calls, '/api/v1/code-rules');
    expect(saves).toHaveLength(1);
    expect(saves[0].body).toEqual({ name: 'digits', behaviour_key: 'fixture-gamma', document: DOCUMENT, cases: CASES });
    // The saved version shows its approval state, and the screen opens it.
    expect(await screen.findByTestId('code-rules-notice')).toHaveTextContent('Saved digits version 3; its approval state is approved.');
    await waitFor(() => expect(screen.getByTestId('code-rule-detail')).toHaveTextContent('version 3'));
    expect(screen.queryByTestId('code-rule-save-review')).toBeNull();
  });

  it('with a Settings PIN set, a 403 PIN_REQUIRED asks for the PIN once and the save is sent once more', async () => {
    let n = 0;
    const { calls } = setup({
      'POST /api/v1/code-rules': () =>
        ++n === 1
          ? { status: 403, json: { error: { code: 'PIN_REQUIRED', message: 'Settings are locked with a PIN.', details: {} } } }
          : { status: 201, json: SAVED },
    });
    const prompter = vi.fn(async () => true);
    const unregister = registerPinPrompter(prompter);
    try {
      const editor = await fillNew();
      await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
      await act(async () => fireEvent.click(within(editor).getByTestId('code-rule-save')));
      const review = await screen.findByTestId('code-rule-save-review');
      fireEvent.click(within(review).getByTestId('code-rule-confirm'));
      await act(async () => fireEvent.click(within(review).getByRole('button', { name: 'Save and approve this code' })));
      await screen.findByTestId('code-rules-notice');
      expect(prompter).toHaveBeenCalledTimes(1);
      const saves = posts(calls, '/api/v1/code-rules');
      expect(saves).toHaveLength(2);
      expect(saves[1].body).toEqual(saves[0].body);
    } finally {
      unregister();
    }
  });

  it('a cancelled PIN prompt saves nothing and says so', async () => {
    const { calls } = setup({
      'POST /api/v1/code-rules': () => ({ status: 403, json: { error: { code: 'PIN_REQUIRED', message: 'Settings are locked with a PIN.', details: {} } } }),
    });
    const unregister = registerPinPrompter(async () => false);
    try {
      const editor = await fillNew();
      await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
      await act(async () => fireEvent.click(within(editor).getByTestId('code-rule-save')));
      const review = await screen.findByTestId('code-rule-save-review');
      fireEvent.click(within(review).getByTestId('code-rule-confirm'));
      await act(async () => fireEvent.click(within(review).getByRole('button', { name: 'Save and approve this code' })));
      expect(await within(review).findByTestId('code-rule-save-refusal')).toHaveTextContent('Settings are locked with a PIN. Nothing was saved.');
      expect(posts(calls, '/api/v1/code-rules')).toHaveLength(1);
    } finally {
      unregister();
    }
  });

  it('with code rules switched off, Test and Save are disabled with the switch sentence', async () => {
    const { calls } = setup({}, false);
    await waitFor(() => expect(useCodeRulesStore.getState().enabled).toBe(false));
    const editor = await fillNew();
    expect(within(editor).getByTestId('code-rule-editor-off')).toHaveTextContent(SWITCHED_OFF);
    expect(within(editor).getByRole('button', { name: 'Test the code rule' })).toBeDisabled();
    expect(within(editor).getByTestId('code-rule-save')).toBeDisabled();
    expect(within(editor).getByTestId('code-rule-save-note')).toHaveTextContent(SWITCHED_OFF);
    expect(posts(calls, '/api/v1/code-rules/test')).toHaveLength(0);
  });

  it('"Start a new version from this one" fills the editor from the stored version, and Test on a stored version sends its name and version', async () => {
    const { calls } = setup();
    fireEvent.click(await screen.findByRole('button', { name: 'digits' }));
    const detail = await screen.findByTestId('code-rule-detail');
    await act(async () => fireEvent.click(within(detail).getByRole('button', { name: 'Test this version' })));
    expect(posts(calls, '/api/v1/code-rules/test').map((c) => c.body)).toEqual([{ name: 'digits', version: 2 }]);
    expect(within(detail).getByTestId('code-rule-test-result')).toHaveAttribute('data-passed', 'true');
    fireEvent.click(within(detail).getByTestId('code-rule-new-version'));
    const editor = screen.getByTestId('code-rule-editor');
    expect(within(editor).getByLabelText('Code rule name')).toHaveValue('digits');
    expect(within(editor).getByLabelText('Python source')).toHaveValue(STORED_V2.document.source);
    expect(JSON.parse((within(editor).getByLabelText(/^Cases/) as HTMLTextAreaElement).value)).toEqual(CASES);
  });

  it('with miServer and miWorkbench absent the editor still works (the runner is this deployment\'s own)', async () => {
    useHealthStore.setState({
      health: { ...HEALTH, dependencies: { ...HEALTH.dependencies, millm: { ok: false, reason: 'not configured', configured: false }, mistudio: { ok: false, reason: 'not configured', configured: false }, runner: { ok: true, reason: null } } } as unknown as Health,
    });
    const { calls } = setup();
    const editor = await fillNew();
    await act(async () => fireEvent.click(within(editor).getByRole('button', { name: 'Test the code rule' })));
    expect(posts(calls, '/api/v1/code-rules/test')).toHaveLength(1);
    expect(within(editor).getByTestId('code-rule-save')).toBeEnabled();
  });
});
