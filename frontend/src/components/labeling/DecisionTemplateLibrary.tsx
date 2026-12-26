// Decision templates (ENH-014 PW2 FR-PW2.16; FR-005.11 - FR-005.17), in the rubric library's pattern:
// the library, New template, "Import template file" (`midataworks.decision-template/v1`) and Clone.
// A template is never edited in place: saving a name that exists, or cloning, makes the next
// version. The body is a JSON document (one of the four template kinds); the backend checks it
// before it is saved and its refusal is shown with each field problem.
import { Copy, Plus, Upload } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { localRefusal } from '@/api/refusal';
import type { FormRefusal } from '@/api/refusal';
import { Button } from '@/components/common/Button';
import { RefusalBox } from '@/components/common/RefusalBox';
import { useLabelingStore } from '@/stores/labelingStore';
import type { DecisionTemplate } from '@/types/labeling';

import { RUBRIC_NAME_PATTERN } from './RubricLibrary';

const FIELD = 'w-full rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500';
const LABEL = 'block text-xs text-slate-500 dark:text-slate-400';
const HINT = 'block mt-1 text-xs text-slate-500 dark:text-slate-400';

export const BOUND_AT_USE =
  'A template is bound to one model (bound_model_id). Saving does not check any endpoint: a run whose labeler serves another model is refused when it starts, not here.';

/** The body to send, or a refusal the form shows without calling the API. */
export function templateBody(text: string): { body: Record<string, unknown> } | { refusal: FormRefusal } {
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch (e) {
    return { refusal: localRefusal(`The template body is not valid JSON: ${e instanceof Error ? e.message : String(e)}`) };
  }
  if (body === null || typeof body !== 'object' || Array.isArray(body)) return { refusal: localRefusal('The template body must be a JSON object with a kind.') };
  return { body: body as Record<string, unknown> };
}

function TemplateForm({ source, onCancel, onSaved }: { source: DecisionTemplate | null; onCancel: () => void; onSaved: (t: DecisionTemplate) => void }) {
  const createTemplate = useLabelingStore((s) => s.createTemplate);
  const cloneTemplate = useLabelingStore((s) => s.cloneTemplate);
  const backendRefusal = useLabelingStore((s) => s.templateError);
  const [name, setName] = useState(source?.name ?? '');
  const [text, setText] = useState(source ? JSON.stringify(source.body, null, 2) : '');
  const [local, setLocal] = useState<FormRefusal | null>(null);
  const [busy, setBusy] = useState(false);
  const nameOk = source !== null || RUBRIC_NAME_PATTERN.test(name);

  const save = async (keepBody: boolean) => {
    let body: Record<string, unknown> | null = null;
    if (!keepBody) {
      const parsed = templateBody(text);
      if ('refusal' in parsed) {
        setLocal(parsed.refusal);
        return;
      }
      body = parsed.body;
    }
    setLocal(null);
    setBusy(true);
    const saved = source ? await cloneTemplate(source.id, body) : await createTemplate({ name, body: body ?? {} });
    setBusy(false);
    if (saved) onSaved(saved);
  };

  return (
    <div className="rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-4 stack-y-3" data-testid="template-form">
      <h2 className="font-semibold">{source ? `Clone ${source.ref}` : 'New decision template'}</h2>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {source
          ? `The clone keeps the name ${source.name} and is saved as the next version. The source does not change.`
          : 'Saving a name that already exists saves its next version.'}
      </p>
      <label className={LABEL}>Name
        <input aria-label="Template name" className={`${FIELD} font-mono`} value={name} disabled={source !== null} onChange={(e) => setName(e.target.value)} />
        {!source && <span className={HINT}>Lowercase letters, digits and . _ / -, starting with a letter or digit.</span>}
        {!source && name !== '' && !nameOk && <span role="alert" className="block mt-1 text-xs text-red-600 dark:text-red-400">This name has a character the backend refuses.</span>}
      </label>
      <label className={LABEL}>Template body (JSON)
        <textarea aria-label="Template body" rows={10} className={`${FIELD} font-mono`} value={text} onChange={(e) => setText(e.target.value)} />
        <span className={HINT}>One of the template kinds: openai_scoring, tei_classification, plugin or typesafe_system_one, with that kind&apos;s fields. The backend checks it before saving.</span>
      </label>
      <p className="text-xs text-slate-500 dark:text-slate-400">{BOUND_AT_USE}</p>
      <RefusalBox refusal={local ?? backendRefusal} testId="template-refusal" />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" loading={busy} disabled={!nameOk || name === '' || text.trim() === ''} onClick={() => void save(false)}>{source ? 'Save the clone' : 'Save template'}</Button>
        {source && <Button size="sm" variant="secondary" disabled={busy} onClick={() => void save(true)}>Clone with the body unchanged</Button>}
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

type Mode = { kind: 'list' } | { kind: 'new' } | { kind: 'clone'; source: DecisionTemplate };

export function DecisionTemplateLibrary() {
  const templates = useLabelingStore((s) => s.templates);
  const templateError = useLabelingStore((s) => s.templateError);
  const fetchTemplates = useLabelingStore((s) => s.fetchTemplates);
  const importTemplate = useLabelingStore((s) => s.importTemplate);
  const [mode, setMode] = useState<Mode>({ kind: 'list' });
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    void fetchTemplates();
  }, [fetchTemplates]);

  const open = (next: Mode) => {
    useLabelingStore.setState({ templateError: null });
    setNotice(null);
    setMode(next);
  };
  const done = (t: DecisionTemplate, verb: string) => {
    setMode({ kind: 'list' });
    setNotice(`${verb} ${t.ref} (${t.protocol}).`);
  };

  return (
    <div className="stack-y-4" data-testid="template-library">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">Decision templates</h2>
        <div className="flex gap-2">
          <input ref={fileRef} type="file" accept="application/json,.json" className="hidden" aria-label="Template file to import"
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              if (!f) return;
              open({ kind: 'list' });
              const t = await importTemplate(f);
              if (t) done(t, 'Imported');
            }} />
          <Button size="sm" variant="secondary" leftIcon={<Upload className="w-4 h-4" />} onClick={() => fileRef.current?.click()}>Import template file</Button>
          <Button size="sm" leftIcon={<Plus className="w-4 h-4" />} onClick={() => open({ kind: 'new' })}>New template</Button>
        </div>
      </div>
      {notice && <div role="status" className="rounded-card border border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/60 px-4 py-2 text-sm" data-testid="template-notice">{notice}</div>}
      {mode.kind === 'list' && <RefusalBox refusal={templateError} testId="template-library-refusal" />}
      {mode.kind !== 'list' && (
        <TemplateForm
          key={mode.kind === 'clone' ? mode.source.id : 'new'}
          source={mode.kind === 'clone' ? mode.source : null}
          onCancel={() => open({ kind: 'list' })}
          onSaved={(t) => done(t, 'Saved')}
        />
      )}
      <ul className="stack-y-2" data-testid="template-list">
        {templates.map((t) => (
          <li key={t.id} className="rounded-control border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <span className="font-mono">{t.ref}</span>
              <span className="text-xs text-slate-500 dark:text-slate-400"> · {t.protocol}{t.variant ? ` (${t.variant})` : ''}{t.used ? ' · used, fixed' : ''}</span>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Bound to <span className="font-mono">{t.bound_model_id ?? 'no model'}</span> · labels <span className="font-mono">{(t.body.label_set ?? []).join(', ') || 'not stated'}</span>
              </div>
            </div>
            <Button size="sm" variant="secondary" leftIcon={<Copy className="w-3.5 h-3.5" />} aria-label={`Clone ${t.ref}`} onClick={() => open({ kind: 'clone', source: t })}>Clone</Button>
          </li>
        ))}
        {templates.length === 0 && <li className="text-sm text-slate-500 dark:text-slate-400">No decision templates yet. Write one with New template, or import a midataworks.decision-template/v1 file.</li>}
      </ul>
    </div>
  );
}
