// Write, test and save a code rule (ENH-014 PW2, FR-PW2.1 to FR-PW2.3; Q-PW2-1 (a), which supersedes
// feature 018's "no code editor" (Q15) for the UI, and Q-PW2-3 (a)).
//
// The operator's save IS the approval: the route writes the approve row for this exact code at once
// ("saved by the operator"). So Save is a reviewed step: it is enabled only after a Test of the
// CURRENT bytes passed every case, and it opens the same review an agent's save gets on the
// Approvals screen (built from components/approvals/CodeRuleCard.tsx: the hash's state now, the full
// source, the change from the previous version, the functions, the parameter schema, the Test
// results of these exact bytes, the modules, the hash), with the confirmation "Saving approves this
// exact code to run on stored data". The Settings PIN is asked when one is set: the API client asks
// on 403 PIN_REQUIRED and sends the save once more (api/client.ts).
//
// Test is a dry run (POST /code-rules/test): it stores nothing. A runner refusal is shown as the
// runner's reason, never as "did not fire" (018 Q7). The runner is this deployment's own service,
// not a sibling app, so the editor works with miServer and miWorkbench absent.
import { useEffect, useState } from 'react';

import { ApprovalStateNote, CaseResultsTable, DiffView, PythonSource, outcomeText } from '@/components/approvals/CodeRuleCard';
import { Button } from '@/components/common/Button';
import { useCodeRulesStore, type CodeRuleRefusal } from '@/stores/codeRulesStore';
import type { CodeRuleApprovalState, CodeRuleDetail, CodeRuleDocumentIn, CodeRuleDryRun, CodeRuleSaveRequest } from '@/types/codeRules';
import { BEHAVIOUR_KEY_PATTERN } from '@/utils/behaviourKey';
import { lineDiff } from '@/utils/lineDiff';

const box = 'rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5';
const field =
  'w-full rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-sm text-slate-900 dark:text-slate-100';
const label = 'block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1';
const note = 'text-xs text-slate-500 dark:text-slate-400';

/** The backend's code-rule NAME_PATTERN (backend/src/rules/rule_set.py). */
export const CODE_RULE_NAME = /^[a-z0-9][a-z0-9-]{0,63}$/;
/** The sentence the screen shows when CODE_RULES_ENABLED is off (CodeRulesPanel RunnerLine). */
export const SWITCHED_OFF = 'Code rules are switched off in this deployment: tests, saves and builds refuse them.';
export const DRY_RUN_SENTENCE = 'Test is a dry run: it runs the cases (and any texts) in the isolated runner and stores nothing.';
export const CONFIRMATION = 'Saving approves this exact code to run on stored data';

const STARTER_SOURCE = 'def count_matches(text, params):\n    return 0\n';
const STARTER_CASES = [
  { id: 'empty', function: 'count_matches', params: {}, text: '', expect: { count: 0 }, source: { kind: 'constructed' } },
];

/** What the runner's refusal means, said plainly (never "did not fire"). */
function TestRefusal({ refusal }: { refusal: CodeRuleRefusal }) {
  const text =
    refusal.code === 'code_rules_disabled'
      ? SWITCHED_OFF
      : refusal.status === 503 || refusal.code === 'runner_unavailable'
        ? `The runner could not run the test (${refusal.code}): ${refusal.message}`
        : `${refusal.code}: ${refusal.message}`;
  const pointer = typeof refusal.details.pointer === 'string' ? refusal.details.pointer : null;
  return (
    <p role="alert" className="mt-2 rounded-control border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-300" data-testid="code-rule-test-refusal" data-code={refusal.code}>
      {text}
      {pointer ? ` (at ${pointer})` : ''}
    </p>
  );
}

/** A dry run's answer: each case, each text, and a starved runner said as such. */
export function DryRunResult({ result }: { result: CodeRuleDryRun }) {
  const passed = result.all_cases_passed && result.cases.length > 0 && !result.runner_capacity_exhausted;
  return (
    <div className="mt-2" data-testid="code-rule-test-result" data-passed={String(passed)}>
      <p className={`text-sm ${passed ? 'text-green-700 dark:text-green-400' : 'text-amber-800 dark:text-amber-300'}`}>
        {result.runner_capacity_exhausted
          ? 'The runner had no free slot for some calls (rule_worker_unavailable): this is not a result. Test again.'
          : result.cases.length === 0
            ? 'No case ran: a code rule needs cases before it can be saved.'
            : result.all_cases_passed
              ? `Every case passed under runner contract ${result.contract_version ?? 'not recorded'}.`
              : 'A case failed: correct the rule or its cases, then test again.'}
      </p>
      <CaseResultsTable results={result.cases} />
      {result.texts.length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-xs" data-testid="code-rule-text-results">
          {result.texts.map((t) => (
            <li key={t.index}>
              text {t.index + 1}: {Object.entries(t.results).map(([fn, out]) => `${fn} ${outcomeText(out)}`).join('; ')}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type Draft = { ok: true; body: CodeRuleSaveRequest } | { ok: false; problem: string };

function functionsOf(text: string): string[] {
  return text.split(',').map((f) => f.trim()).filter(Boolean);
}

/** The save body from the fields, or the first field problem in words. */
function draftOf(f: { name: string; behaviourKey: string; source: string; functions: string; schema: string; sources: string; statement: string; cases: string }): Draft {
  if (!CODE_RULE_NAME.test(f.name)) return { ok: false, problem: 'The name is lowercase letters, digits and hyphens, up to 64 characters.' };
  if (!BEHAVIOUR_KEY_PATTERN.test(f.behaviourKey)) return { ok: false, problem: 'The behaviour key is lowercase letters, digits and hyphens, 2 to 64 characters.' };
  if (!f.source.trim()) return { ok: false, problem: 'The Python source is empty.' };
  const names = functionsOf(f.functions);
  if (names.length === 0) return { ok: false, problem: 'Name at least one signal function the source defines.' };
  let schema: unknown;
  try {
    schema = JSON.parse(f.schema);
  } catch {
    return { ok: false, problem: 'The parameter schema is not valid JSON.' };
  }
  if (schema === null || typeof schema !== 'object' || Array.isArray(schema)) return { ok: false, problem: 'The parameter schema is a JSON object.' };
  let cases: unknown;
  try {
    cases = JSON.parse(f.cases);
  } catch {
    return { ok: false, problem: 'The cases are not valid JSON.' };
  }
  if (!Array.isArray(cases)) return { ok: false, problem: 'The cases are a JSON list ([ { "id": ... } ]).' };
  const document: CodeRuleDocumentIn = {
    runner_contract: 'midataworks.runner/v1',
    source: f.source,
    functions: names.map((name) => ({ name, output: { type: 'count' } })),
    params_schema: schema as Record<string, unknown>,
    derived_from: { sources: f.sources.split('\n').map((s) => s.trim()).filter(Boolean), statement: f.statement.trim() },
  };
  return { ok: true, body: { name: f.name, behaviour_key: f.behaviourKey, document, cases: cases as Array<Record<string, unknown>> } };
}

/** The bytes a Test covers: the document and the cases (the name and key are not hashed). */
const bytesOf = (body: CodeRuleSaveRequest) => JSON.stringify({ document: body.document, cases: body.cases });

function SaveReview({
  body,
  test,
  onCancel,
}: {
  body: CodeRuleSaveRequest;
  test: CodeRuleDryRun;
  onCancel: () => void;
}) {
  const save = useCodeRulesStore((s) => s.save);
  const saveRefusal = useCodeRulesStore((s) => s.saveRefusal);
  const previousVersion = useCodeRulesStore((s) => s.previousVersion);
  const approvalStateOf = useCodeRulesStore((s) => s.approvalStateOf);
  const [previous, setPrevious] = useState<CodeRuleDetail | null | undefined>(undefined);
  const [state, setState] = useState<CodeRuleApprovalState | null | undefined>(undefined);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    void previousVersion(body.name).then((p) => live && setPrevious(p));
    void approvalStateOf(test.code_sha256).then((s) => live && setState(s));
    return () => {
      live = false;
    };
  }, [body.name, test.code_sha256, previousVersion, approvalStateOf]);
  const diff = previous ? lineDiff(previous.document.source, body.document.source, `version ${previous.version}`, 'this draft') : '';
  const submit = async () => {
    setBusy(true);
    const out = await save(body);
    setBusy(false);
    if (out) onCancel();
  };
  return (
    <div className="mt-4 rounded-control border border-amber-300 dark:border-amber-500/40 bg-amber-50/50 dark:bg-amber-500/5 p-4 text-xs text-slate-700 dark:text-slate-300" data-testid="code-rule-save-review">
      <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">Review before saving</h3>
      <p className="mt-1">
        Code rule <span className="font-medium">{body.name}</span> for behaviour <span className="font-mono">{body.behaviour_key}</span>
        {test.contract_version ? `, runner contract ${test.contract_version}` : ''}.
      </p>
      <div className="mt-2">
        {state === undefined ? (
          <p className={note}>Reading this code&apos;s approval state now.</p>
        ) : (
          <ApprovalStateNote state={state ?? undefined} context="screen" />
        )}
      </div>
      <p className="mt-2 break-all">
        Hash (SHA-256) <span className="font-mono" data-testid="code-rule-review-hash">{test.code_sha256}</span>
      </p>
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Source</h4>
      <PythonSource source={body.document.source} testId="code-rule-review-source" />
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Change from the previous version</h4>
      {previous === undefined ? (
        <p className={note}>Reading the stored versions of this name.</p>
      ) : previous === null ? (
        <p data-testid="code-rule-diff-none">This is the first version of this name.</p>
      ) : diff ? (
        <>
          <p className="mb-1 text-slate-500 dark:text-slate-400">Against version {previous.version}.</p>
          <DiffView diff={diff} />
        </>
      ) : (
        <p data-testid="code-rule-diff-none">The source is the same as version {previous.version}.</p>
      )}
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Functions</h4>
      <p className="font-mono" data-testid="code-rule-review-functions">{body.document.functions.map((f) => f.name).join(', ')}</p>
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Parameter schema</h4>
      <pre className="max-h-48 overflow-auto rounded-control bg-slate-50 p-2 font-mono dark:bg-slate-950" data-testid="code-rule-review-schema">
        {JSON.stringify(body.document.params_schema, null, 2)}
      </pre>
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Test results of these exact bytes</h4>
      <CaseResultsTable results={test.cases} />
      <h4 className="mt-3 mb-1 font-semibold text-slate-800 dark:text-slate-200">Modules</h4>
      <p data-testid="code-rule-review-modules">
        Not reported by a dry run. The save runs the runner&apos;s import check again and refuses a module the guest does not allow.
      </p>
      <label className="mt-3 flex items-start gap-2 text-sm text-slate-800 dark:text-slate-200">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} data-testid="code-rule-confirm" />
        <span>{CONFIRMATION}. Asks for the Settings personal identification number (PIN) when one is set.</span>
      </label>
      {saveRefusal && (
        <p role="alert" className="mt-2 rounded-control border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-300" data-testid="code-rule-save-refusal" data-code={saveRefusal.code}>
          {saveRefusal.message} Nothing was saved.
        </p>
      )}
      <div className="mt-2 flex gap-2">
        <Button size="sm" disabled={!confirmed || busy} loading={busy} onClick={() => void submit()}>
          Save and approve this code
        </Button>
        <Button size="sm" variant="secondary" onClick={onCancel}>
          Back to the editor
        </Button>
      </div>
    </div>
  );
}

export function CodeRuleEditor({ start, onClose }: { start: CodeRuleDetail | null; onClose: () => void }) {
  const enabled = useCodeRulesStore((s) => s.enabled);
  const testRule = useCodeRulesStore((s) => s.testRule);
  const testRefusal = useCodeRulesStore((s) => s.testRefusal);
  const [name, setName] = useState(start?.name ?? '');
  const [behaviourKey, setBehaviourKey] = useState(start?.behaviour_key ?? '');
  const [source, setSource] = useState(start?.document.source ?? STARTER_SOURCE);
  const [functions, setFunctions] = useState(start ? start.document.functions.map((f) => f.name).join(', ') : 'count_matches');
  const [schema, setSchema] = useState(JSON.stringify(start?.document.params_schema ?? { type: 'object' }, null, 2));
  const derived = (start?.document.derived_from ?? null) as { sources?: string[]; statement?: string } | null;
  const [sources, setSources] = useState((derived?.sources ?? []).join('\n'));
  const [statement, setStatement] = useState(derived?.statement ?? '');
  const [cases, setCases] = useState(JSON.stringify(start ? start.cases : STARTER_CASES, null, 2));
  const [texts, setTexts] = useState('');
  const [tested, setTested] = useState<{ bytes: string; result: CodeRuleDryRun } | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [busy, setBusy] = useState(false);

  const draft = draftOf({ name, behaviourKey, source, functions, schema, sources, statement, cases });
  const bytes = draft.ok ? bytesOf(draft.body) : null;
  const switchedOff = enabled === false;
  const testCurrent = tested !== null && tested.bytes === bytes;
  const testPassed = testCurrent && tested.result.all_cases_passed && tested.result.cases.length > 0 && !tested.result.runner_capacity_exhausted;
  const saveNote = switchedOff
    ? SWITCHED_OFF
    : !draft.ok
      ? draft.problem
      : !tested
        ? 'Test the code first: Save is enabled once a Test of these exact bytes passes every case.'
        : !testCurrent
          ? 'The code or its cases changed since the last Test: test again.'
          : testPassed
            ? null
            : 'The last Test of these bytes did not pass: correct it and test again.';

  const runTest = async () => {
    if (!draft.ok) return;
    setBusy(true);
    const lines = texts.split('\n').map((t) => t.trim()).filter(Boolean);
    const sent = bytesOf(draft.body);
    const result = await testRule({ document: draft.body.document, cases: draft.body.cases, ...(lines.length ? { texts: lines } : {}) });
    setBusy(false);
    setTested(result ? { bytes: sent, result } : null);
  };

  return (
    <section className={box} data-testid="code-rule-editor" aria-labelledby="code-rule-editor-title">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h2 id="code-rule-editor-title" className="text-lg font-semibold text-slate-900 dark:text-slate-100">
          {start ? `A new version of ${start.name}` : 'Write a code rule'}
        </h2>
        <Button size="sm" variant="secondary" className="ml-auto" onClick={onClose}>
          Close the editor
        </Button>
      </div>
      <p className={note}>
        A code rule is Python that runs isolated over dataset text and reports a count. It runs in rule set previews and
        builds only once this exact code is approved; the operator&apos;s save approves it.
      </p>
      {switchedOff && <p className="mt-2 text-sm text-amber-800 dark:text-amber-300" data-testid="code-rule-editor-off">{SWITCHED_OFF}</p>}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Name
          <input aria-label="Code rule name" className={`${field} mt-1 font-mono`} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Behaviour key
          <input aria-label="Code rule behaviour key" className={`${field} mt-1 font-mono`} value={behaviourKey} onChange={(e) => setBehaviourKey(e.target.value)} />
        </label>
      </div>
      <label htmlFor="code-rule-source" className={`${label} mt-3`}>Python source</label>
      <textarea id="code-rule-source" spellCheck={false} className={`${field} h-56 font-mono text-xs`} value={source} onChange={(e) => setSource(e.target.value)} />
      <label className="mt-3 block text-xs text-slate-700 dark:text-slate-300">
        Signal functions (comma-separated; each returns a count)
        <input aria-label="Signal functions" className={`${field} mt-1 font-mono`} value={functions} onChange={(e) => setFunctions(e.target.value)} />
      </label>
      <label htmlFor="code-rule-schema" className={`${label} mt-3`}>Parameter schema (JSON Schema, draft 2020-12)</label>
      <textarea id="code-rule-schema" spellCheck={false} className={`${field} h-24 font-mono text-xs`} value={schema} onChange={(e) => setSchema(e.target.value)} />
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Derived from: sources (one per line)
          <textarea aria-label="Derived from sources" className={`${field} mt-1 h-16 text-xs`} value={sources} onChange={(e) => setSources(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Derived from: what the rule follows from them
          <textarea aria-label="Derived from statement" className={`${field} mt-1 h-16 text-xs`} value={statement} onChange={(e) => setStatement(e.target.value)} />
        </label>
      </div>
      <label htmlFor="code-rule-cases" className={`${label} mt-3`}>Cases (a JSON list; each names its function, text, parameters and expected count or reason)</label>
      <textarea id="code-rule-cases" spellCheck={false} className={`${field} h-32 font-mono text-xs`} value={cases} onChange={(e) => setCases(e.target.value)} />
      <label className="mt-3 block text-xs text-slate-700 dark:text-slate-300">
        Texts to try as well (optional, one per line; not stored)
        <textarea aria-label="Texts to try" className={`${field} mt-1 h-16 text-xs`} value={texts} onChange={(e) => setTexts(e.target.value)} />
      </label>
      <p className={`${note} mt-2`} data-testid="code-rule-dry-run-sentence">{DRY_RUN_SENTENCE}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={!draft.ok || switchedOff || busy} loading={busy} onClick={() => void runTest()}>
          Test the code rule
        </Button>
        <Button size="sm" disabled={!testPassed || switchedOff || reviewing} onClick={() => setReviewing(true)} data-testid="code-rule-save">
          Save the code rule
        </Button>
        {saveNote && <span className={note} data-testid="code-rule-save-note">{saveNote}</span>}
      </div>
      {testRefusal && <TestRefusal refusal={testRefusal} />}
      {tested && testCurrent && <DryRunResult result={tested.result} />}
      {reviewing && draft.ok && testPassed && tested && (
        <SaveReview body={draft.body} test={tested.result} onCancel={() => setReviewing(false)} />
      )}
    </section>
  );
}

/** "Test this version" on a stored version's detail (FR-PW2.2): its name and version, plus texts. */
export function StoredVersionTest({ detail }: { detail: CodeRuleDetail }) {
  const testRule = useCodeRulesStore((s) => s.testRule);
  const testRefusal = useCodeRulesStore((s) => s.testRefusal);
  const enabled = useCodeRulesStore((s) => s.enabled);
  const [texts, setTexts] = useState('');
  const [result, setResult] = useState<CodeRuleDryRun | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    const lines = texts.split('\n').map((t) => t.trim()).filter(Boolean);
    setResult(await testRule({ name: detail.name, version: detail.version, ...(lines.length ? { texts: lines } : {}) }));
    setBusy(false);
  };
  return (
    <div className="mt-3" data-testid="code-rule-stored-test">
      <label className="block text-xs text-slate-700 dark:text-slate-300">
        Texts to try (optional, one per line; not stored)
        <textarea aria-label="Texts to try on this version" className={`${field} mt-1 h-16 text-xs`} value={texts} onChange={(e) => setTexts(e.target.value)} />
      </label>
      <p className={`${note} mt-1`}>{DRY_RUN_SENTENCE}</p>
      <Button size="sm" variant="secondary" className="mt-2" disabled={enabled === false || busy} loading={busy} onClick={() => void run()}>
        Test this version
      </Button>
      {enabled === false && <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">{SWITCHED_OFF}</p>}
      {testRefusal && <TestRefusal refusal={testRefusal} />}
      {result && <DryRunResult result={result} />}
    </div>
  );
}
