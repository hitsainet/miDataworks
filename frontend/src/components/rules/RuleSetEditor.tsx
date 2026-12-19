// Rule-set authoring on the Rule signals screen (ENH-014 PW2, FR-PW2.4, .6 and .7; Q-PW2-1 (a), which
// supersedes feature 016's "no editor" decision D22 for the UI, and Q-PW2-4 (a)).
//
// RuleSetEditor is a DOCUMENT editor, not a form: the validator is the authority on the document, so
// the editor takes the JSON as typed and lets the server say what is wrong. Start from empty, a
// stored version or an imported file; Validate lists every problem and failing case; Preview runs
// the unsaved document on one text (never stored or logged); Save stores version n+1 of its name
// and says so when nothing changed (`created: false`). Save is disabled until the last Validate of
// the CURRENT text passed. RuleSetCloneForm copies a version under a new name and behaviour key with
// JSON Pointer substitutions; DeriveRuleSetForm starts a derivation and the tab reads it by its id.
// Every action is one request through the store. Nothing here needs miServer or miWorkbench.
import { useEffect, useState } from 'react';

import { localRefusal, type FormRefusal } from '@/api/refusal';
import { Button } from '@/components/common/Button';
import { RefusalBox } from '@/components/common/RefusalBox';
import { useRuleSignalsStore } from '@/stores/ruleSignalsStore';
import { useVersionsStore } from '@/stores/versionsStore';
import type { RuleSetCloned, RuleSetDetail, RuleSetSaved, RuleSetValidation } from '@/types/ruleSignals';
import { BEHAVIOUR_KEY_PATTERN } from '@/utils/behaviourKey';

const box = 'rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4 mb-4';
const field =
  'w-full rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-950 px-2 py-1 text-sm text-slate-900 dark:text-slate-100';
const label = 'block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1';
const note = 'text-xs text-slate-500 dark:text-slate-400';

/** The required keys of midataworks.rule-set/v1 (docs/schemas/midataworks-rule-set-v1.json), empty. */
export const EMPTY_RULE_SET = {
  format: 'midataworks.rule-set/v1',
  name: '',
  behaviour_key: '',
  description: '',
  signals: [],
  expressions: {},
  outputs: [],
  cases: [],
};

const pretty = (value: unknown) => `${JSON.stringify(value, null, 2)}\n`;

type Parsed = { ok: true; document: Record<string, unknown> } | { ok: false; refusal: FormRefusal };

function parseDocument(text: string): Parsed {
  try {
    const value: unknown = JSON.parse(text);
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      return { ok: false, refusal: localRefusal('A rule set document is a JSON object ({ ... }).') };
    }
    return { ok: true, document: value as Record<string, unknown> };
  } catch (e) {
    return { ok: false, refusal: localRefusal(`The document is not valid JSON: ${e instanceof Error ? e.message : String(e)}`) };
  }
}

function ValidationResult({ result }: { result: RuleSetValidation }) {
  if (result.valid) {
    return (
      <p className="text-sm text-green-700 dark:text-green-400" data-testid="rule-set-validation" data-valid="true">
        Valid: every stage passed and all {result.cases_run} case(s) ran as expected.
      </p>
    );
  }
  return (
    <div className="text-sm text-red-700 dark:text-red-300" data-testid="rule-set-validation" data-valid="false">
      <p>
        Not valid: {result.problems.length} problem(s), {result.failing_cases.length} failing case(s) of {result.cases_run} run.
      </p>
      {result.problems.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs" data-testid="rule-set-problems">
          {result.problems.map((p, i) => (
            <li key={i}>
              <span className="font-mono">{p.code}</span>
              {typeof p.details.pointer === 'string' && <span className="font-mono"> at {p.details.pointer}</span>}: {p.message}
            </li>
          ))}
        </ul>
      )}
      {result.failing_cases.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs" data-testid="rule-set-failing-cases">
          {result.failing_cases.map((c) => (
            <li key={c.case}>
              case <span className="font-mono">{c.case}</span>: {c.mismatches.join('; ') || 'does not match its expectation'}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RuleSetEditor({ start, onClose }: { start: RuleSetDetail | null; onClose: () => void }) {
  const ruleSets = useRuleSignalsStore((s) => s.ruleSets);
  const refusal = useRuleSignalsStore((s) => s.editorRefusal);
  const preview = useRuleSignalsStore((s) => s.editorPreview);
  const fetchVersion = useRuleSignalsStore((s) => s.fetchVersion);
  const validateDocument = useRuleSignalsStore((s) => s.validateDocument);
  const previewDocument = useRuleSignalsStore((s) => s.previewDocument);
  const saveDocument = useRuleSignalsStore((s) => s.saveDocument);
  const clearEditor = useRuleSignalsStore((s) => s.clearEditor);
  const [text, setText] = useState(() => pretty(start ? start.document : EMPTY_RULE_SET));
  const [from, setFrom] = useState<'empty' | 'stored' | 'file'>(start ? 'stored' : 'empty');
  const [storedName, setStoredName] = useState(start?.name ?? '');
  const [storedVersion, setStoredVersion] = useState(start ? String(start.version) : '');
  const [validation, setValidation] = useState<{ text: string; result: RuleSetValidation } | null>(null);
  const [local, setLocal] = useState<FormRefusal | null>(null);
  const [saved, setSaved] = useState<RuleSetSaved | null>(null);
  const [previewText, setPreviewText] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => () => clearEditor(), [clearEditor]);

  const edit = (next: string) => {
    setText(next);
    setSaved(null);
  };
  const parsed = (): Record<string, unknown> | null => {
    const out = parseDocument(text);
    setLocal(out.ok ? null : out.refusal);
    return out.ok ? out.document : null;
  };
  const loadStored = async () => {
    const version = storedVersion.trim() ? Number(storedVersion) : undefined;
    const detail = await fetchVersion(storedName, version);
    if (detail) {
      edit(pretty(detail.document));
      setValidation(null);
    }
  };
  const loadFile = async (file: File | undefined) => {
    if (!file) return;
    edit(await file.text());
    setValidation(null);
  };
  const validate = async () => {
    const document = parsed();
    if (!document) return;
    setBusy(true);
    const result = await validateDocument(document);
    setBusy(false);
    setValidation(result ? { text, result } : null);
  };
  const save = async () => {
    const document = parsed();
    if (!document) return;
    setBusy(true);
    setSaved(await saveDocument(document));
    setBusy(false);
  };
  const runPreview = async () => {
    const document = parsed();
    if (document) await previewDocument(document, previewText);
  };

  const current = validation?.text === text;
  const canSave = current && validation?.result.valid === true;
  const saveNote = !validation
    ? 'Validate the document first: Save is enabled once this text passes.'
    : !current
      ? 'The text changed since the last Validate: validate it again.'
      : validation.result.valid
        ? null
        : 'The last Validate of this text failed: fix the problems above first.';

  return (
    <section className={box} data-testid="rule-set-editor" aria-labelledby="rule-set-editor-title">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h2 id="rule-set-editor-title" className="text-lg font-semibold text-slate-900 dark:text-slate-100">Write a rule set</h2>
        <Button size="sm" variant="secondary" className="ml-auto" onClick={onClose}>
          Close the editor
        </Button>
      </div>
      <p className={`${note} mb-3`}>
        The document is JSON in the midataworks.rule-set/v1 format. Validate runs every check and every case the server
        runs at save, and stores nothing. Saving a name that exists stores its next version.
      </p>
      <fieldset className="mb-3">
        <legend className={label}>Start from</legend>
        <div className="flex flex-wrap gap-4 text-sm text-slate-700 dark:text-slate-300">
          {(
            [
              ['empty', 'An empty document'],
              ['stored', 'A stored version'],
              ['file', 'An imported file'],
            ] as const
          ).map(([value, words]) => (
            <label key={value} className="flex items-center gap-1">
              <input type="radio" name="rule-set-start" checked={from === value} onChange={() => setFrom(value)} />
              {words}
            </label>
          ))}
        </div>
        {from === 'empty' && (
          <Button size="sm" variant="secondary" className="mt-2" onClick={() => { edit(pretty(EMPTY_RULE_SET)); setValidation(null); }}>
            Start from an empty document
          </Button>
        )}
        {from === 'stored' && (
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <label className="text-xs text-slate-700 dark:text-slate-300">
              Rule set
              <select aria-label="Stored rule set" className={`${field} mt-1`} value={storedName} onChange={(e) => setStoredName(e.target.value)}>
                <option value="">Choose a rule set</option>
                {ruleSets.map((r) => (
                  <option key={r.name} value={r.name}>{r.name}</option>
                ))}
              </select>
            </label>
            <label className="text-xs text-slate-700 dark:text-slate-300">
              Version (empty: the latest)
              <input aria-label="Stored version" className={`${field} mt-1 w-28`} inputMode="numeric" value={storedVersion} onChange={(e) => setStoredVersion(e.target.value.replace(/\D/g, ''))} />
            </label>
            <Button size="sm" variant="secondary" disabled={!storedName} onClick={() => void loadStored()}>
              Load this version
            </Button>
          </div>
        )}
        {from === 'file' && (
          <label className="mt-2 block text-xs text-slate-700 dark:text-slate-300">
            Rule set file (.json)
            <input aria-label="Rule set file" type="file" accept=".json,application/json" className="mt-1 block text-sm" onChange={(e) => void loadFile(e.target.files?.[0])} />
          </label>
        )}
      </fieldset>
      <label htmlFor="rule-set-document" className={label}>Rule set document (JSON)</label>
      <textarea
        id="rule-set-document"
        spellCheck={false}
        className={`${field} h-72 font-mono text-xs`}
        value={text}
        onChange={(e) => edit(e.target.value)}
      />
      <RefusalBox refusal={local ?? refusal} testId="rule-set-editor-refusal" />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" loading={busy} disabled={busy} onClick={() => void validate()}>
          Validate the document
        </Button>
        <Button size="sm" disabled={!canSave || busy} onClick={() => void save()}>
          Save the rule set
        </Button>
        {saveNote && <span className={note} data-testid="rule-set-save-note">{saveNote}</span>}
      </div>
      {validation && current && <div className="mt-2"><ValidationResult result={validation.result} /></div>}
      {saved && (
        <p role="status" className="mt-2 text-sm text-slate-700 dark:text-slate-200" data-testid="rule-set-saved" data-created={String(saved.created)}>
          {saved.created
            ? `Saved ${saved.name} version ${saved.version}.`
            : `Nothing was stored: this document is the same as ${saved.name} version ${saved.version}.`}
        </p>
      )}
      <h3 className="font-medium mt-4 mb-1 text-slate-900 dark:text-slate-100">Preview this draft</h3>
      <p className={`${note} mb-1`}>Runs the unsaved document on one text. The text is not saved or logged.</p>
      <textarea aria-label="Text to preview with the draft" className={`${field} h-20`} value={previewText} onChange={(e) => setPreviewText(e.target.value)} />
      <Button size="sm" variant="secondary" className="mt-2" onClick={() => void runPreview()}>
        Preview the draft
      </Button>
      {preview && (
        <div className="mt-2 text-sm" data-testid="rule-set-draft-preview">
          <p>Vetoed: {preview.vetoed ? 'yes' : 'no'}</p>
          <ul className="list-disc pl-5 text-xs">
            {Object.entries(preview.outputs).map(([column, value]) => (
              <li key={column}><span className="font-mono">{column}</span>: {JSON.stringify(value)}</li>
            ))}
          </ul>
          <ul className="list-disc pl-5 text-xs">
            {Object.entries(preview.signals).map(([id, verdict]) => (
              <li key={id}>
                <span className="font-mono">{id}</span> {verdict.fired ? 'fired' : 'did not fire'}; spans in characters (code points):{' '}
                {verdict.spans.map(([a, b]) => `${a}-${b}`).join(', ') || 'none'}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** "Clone" on a version: a new name and behaviour key, with substitutions (JSON Pointer to value). */
export function RuleSetCloneForm({ detail, onDone }: { detail: RuleSetDetail; onDone: () => void }) {
  const cloneRuleSet = useRuleSignalsStore((s) => s.cloneRuleSet);
  const refusal = useRuleSignalsStore((s) => s.cloneRefusal);
  const [newName, setNewName] = useState('');
  const [behaviourKey, setBehaviourKey] = useState(detail.behaviour_key);
  const [rows, setRows] = useState<Array<{ pointer: string; value: string }>>([]);
  const [replacements, setReplacements] = useState('');
  const [local, setLocal] = useState<FormRefusal | null>(null);
  const [out, setOut] = useState<RuleSetCloned | null>(null);
  const [busy, setBusy] = useState(false);
  const keyOk = BEHAVIOUR_KEY_PATTERN.test(behaviourKey);
  const failing = refusal?.code === 'clone_cases_failed' ? ((refusal.details.failing_cases as Array<{ case: string; mismatches: string[] }>) ?? []) : [];

  const submit = async () => {
    const substitutions: Array<{ pointer: string; value: unknown }> = [];
    for (const row of rows) {
      try {
        substitutions.push({ pointer: row.pointer.trim(), value: JSON.parse(row.value) });
      } catch {
        setLocal(localRefusal(`The value for ${row.pointer || 'a substitution'} is not JSON (a string needs quotes: "text").`));
        return;
      }
    }
    let replacementCases: Array<Record<string, unknown>> = [];
    if (replacements.trim()) {
      try {
        const value: unknown = JSON.parse(replacements);
        if (!Array.isArray(value)) throw new Error('not a list');
        replacementCases = value as Array<Record<string, unknown>>;
      } catch {
        setLocal(localRefusal('Replacement cases are a JSON list of cases ([ { "id": ... } ]).'));
        return;
      }
    }
    setLocal(null);
    setBusy(true);
    setOut(
      await cloneRuleSet(detail.name, {
        version: detail.version,
        new_name: newName.trim(),
        new_behaviour_key: behaviourKey,
        substitutions,
        replacement_cases: replacementCases,
      }),
    );
    setBusy(false);
  };

  return (
    <div className="mt-3 rounded-control border border-slate-200 dark:border-slate-700 p-3" data-testid="rule-set-clone-form">
      <p className="text-sm text-slate-700 dark:text-slate-300 mb-2">
        Copies version {detail.version} of {detail.name} under a new name. The copy must pass its cases before it is saved;
        nothing is stored when one fails.
      </p>
      <div className="flex flex-wrap gap-3">
        <label className="text-xs text-slate-700 dark:text-slate-300">
          New name
          <input aria-label="New rule set name" className={`${field} mt-1 font-mono`} value={newName} onChange={(e) => setNewName(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Behaviour key
          <input aria-label="New behaviour key" className={`${field} mt-1 font-mono`} value={behaviourKey} onChange={(e) => setBehaviourKey(e.target.value)} />
        </label>
      </div>
      {!keyOk && <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">A behaviour key is lowercase letters, digits and hyphens, 2 to 64 characters.</p>}
      <h4 className="mt-3 mb-1 text-xs font-semibold text-slate-800 dark:text-slate-200">Substitutions ({rows.length})</h4>
      {rows.map((row, i) => (
        <div key={i} className="mb-1 flex flex-wrap gap-2" data-testid="rule-set-substitution">
          <input aria-label={`Substitution ${i + 1} JSON Pointer`} placeholder="/signals/0/pattern" className={`${field} w-56 font-mono`} value={row.pointer} onChange={(e) => setRows(rows.map((r, j) => (j === i ? { ...r, pointer: e.target.value } : r)))} />
          <input aria-label={`Substitution ${i + 1} value (JSON)`} placeholder='"new value"' className={`${field} w-56 font-mono`} value={row.value} onChange={(e) => setRows(rows.map((r, j) => (j === i ? { ...r, value: e.target.value } : r)))} />
          <Button size="sm" variant="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>
            Remove substitution {i + 1}
          </Button>
        </div>
      ))}
      <Button size="sm" variant="secondary" onClick={() => setRows([...rows, { pointer: '', value: '' }])}>
        Add a substitution
      </Button>
      <label className="mt-3 block text-xs text-slate-700 dark:text-slate-300">
        Replacement cases (optional, a JSON list; one per failing case id)
        <textarea aria-label="Replacement cases" className={`${field} mt-1 h-16 font-mono text-xs`} value={replacements} onChange={(e) => setReplacements(e.target.value)} />
      </label>
      <RefusalBox refusal={local ?? refusal} testId="rule-set-clone-refusal" />
      {failing.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs text-red-700 dark:text-red-300" data-testid="rule-set-clone-failing">
          {failing.map((c) => (
            <li key={c.case}>case <span className="font-mono">{c.case}</span>: {c.mismatches.join('; ')}</li>
          ))}
        </ul>
      )}
      <div className="mt-2 flex gap-2">
        <Button size="sm" disabled={!newName.trim() || !keyOk || busy} loading={busy} onClick={() => void submit()}>
          Clone as a new rule set
        </Button>
        <Button size="sm" variant="secondary" onClick={onDone}>
          Cancel
        </Button>
      </div>
      {out && (
        <div className="mt-2 text-sm" role="status" data-testid="rule-set-cloned">
          <p>
            Saved {out.name} version {out.version}, cloned from {out.cloned_from.name} version {out.cloned_from.version}.
            {' '}{out.difference.length} difference(s):
          </p>
          <ul className="list-disc pl-5 font-mono text-xs">
            {out.difference.map((d, i) => (
              <li key={i}>
                {d.op} {d.path}
                {'old' in d ? ` from ${JSON.stringify(d.old)}` : ''}
                {'new' in d ? ` to ${JSON.stringify(d.new)}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** "Derive a rule set" on the Derivations tab: a labelled version, its columns, the held-out share. */
export function DeriveRuleSetForm({ onStarted }: { onStarted: (id: string) => void }) {
  const deriveRuleSet = useRuleSignalsStore((s) => s.deriveRuleSet);
  const refusal = useRuleSignalsStore((s) => s.deriveRefusal);
  const versionList = useVersionsStore((s) => s.versionList);
  const fetchVersionList = useVersionsStore((s) => s.fetchVersionList);
  const [versionId, setVersionId] = useState('');
  const [textColumn, setTextColumn] = useState('text');
  const [labelColumn, setLabelColumn] = useState('');
  const [positives, setPositives] = useState('');
  const [behaviourKey, setBehaviourKey] = useState('');
  const [heldOutPercent, setHeldOutPercent] = useState('20');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void fetchVersionList();
  }, [fetchVersionList]);
  const percent = Number(heldOutPercent);
  const positiveValues = positives.split(',').map((v) => v.trim()).filter(Boolean);
  const ready =
    versionId && textColumn.trim() && labelColumn.trim() && positiveValues.length > 0 && BEHAVIOUR_KEY_PATTERN.test(behaviourKey) && percent > 0 && percent < 100;
  const submit = async () => {
    setBusy(true);
    const id = await deriveRuleSet({
      source_version_id: versionId,
      text_column: textColumn.trim(),
      label_column: labelColumn.trim(),
      positive_values: positiveValues,
      behaviour_key: behaviourKey,
      held_out_fraction: percent / 100,
    });
    setBusy(false);
    if (id) onStarted(id);
  };
  return (
    <div className={box} data-testid="derive-rule-set-form">
      <h3 className="font-medium mb-1 text-slate-900 dark:text-slate-100">Derive a rule set</h3>
      <p className={`${note} mb-2`}>
        Proposes a draft rule set from a labelled version and measures it on held-out rows only. Nothing is saved as a
        rule set until you save the draft.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Labelled version
          <select aria-label="Labelled version" className={`${field} mt-1`} value={versionId} onChange={(e) => setVersionId(e.target.value)}>
            <option value="">Choose a version</option>
            {versionList.map((v) => (
              <option key={v.id} value={v.id}>{v.dataset_name} v{v.number}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Text column
          <input aria-label="Text column" className={`${field} mt-1 font-mono`} value={textColumn} onChange={(e) => setTextColumn(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Label column (exactly two classes)
          <input aria-label="Label column" className={`${field} mt-1 font-mono`} value={labelColumn} onChange={(e) => setLabelColumn(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Label values counted positive (comma-separated)
          <input aria-label="Positive label values" className={`${field} mt-1 font-mono`} value={positives} onChange={(e) => setPositives(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Behaviour key
          <input aria-label="Derived behaviour key" className={`${field} mt-1 font-mono`} value={behaviourKey} onChange={(e) => setBehaviourKey(e.target.value)} />
        </label>
        <label className="text-xs text-slate-700 dark:text-slate-300">
          Held-out share of the rows (%, 1 to 99)
          <input aria-label="Held-out share (%)" className={`${field} mt-1`} inputMode="numeric" value={heldOutPercent} onChange={(e) => setHeldOutPercent(e.target.value.replace(/[^\d.]/g, ''))} />
        </label>
      </div>
      <RefusalBox refusal={refusal} testId="derive-refusal" />
      <Button size="sm" className="mt-2" disabled={!ready || busy} loading={busy} onClick={() => void submit()}>
        Derive a rule set
      </Button>
    </div>
  );
}

