// Model families (TD-027-1): the operator's alias table. Judge independence refuses a judge of a
// generator's model family; an alias says that one family key is another family (a fine-tune
// published under its own name). Your changes apply at once and are recorded with your name;
// an agent's change waits for you on the Approvals screen.
import { useCallback, useEffect, useState } from 'react';

import { modelFamiliesApi } from '@/api/modelFamilies';
import { Button } from '@/components/common/Button';
import type { ModelFamilies } from '@/types/modelFamilies';

const field =
  'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500';

const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function ModelFamiliesCard() {
  const [data, setData] = useState<ModelFamilies | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modelId, setModelId] = useState('');
  const [key, setKey] = useState('');
  const [family, setFamily] = useState('');
  const [reason, setReason] = useState('');

  const load = useCallback((preview?: string) => {
    modelFamiliesApi
      .read(preview)
      .then((out) => (setData(out), setError(null)))
      .catch((e: unknown) => setError(text(e)));
  }, []);

  useEffect(() => load(), [load]);

  const write = async (call: Promise<ModelFamilies>) => {
    try {
      setData(await call);
      setError(null);
      setKey('');
      setFamily('');
      setReason('');
    } catch (e) {
      setError(text(e));
    }
  };

  const preview = data?.preview ?? null;
  return (
    <section
      className="rounded-card border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
      aria-labelledby="model-families-title"
      data-testid="model-families-card"
    >
      <h2 id="model-families-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">
        Model families
      </h2>
      <p className="text-xs mb-3 text-slate-500 dark:text-slate-400">
        A judge or classifier may not grade text a model of its own family wrote. The family is the model’s name without its
        size, quantisation, revision or chat tuning (Llama-3.1-8B-Instruct and Llama-3.1-70B-Instruct are both llama-3.1). An
        alias says that one family is another, for a fine-tune published under its own name. Every independence check reads
        this table when it runs. Agents can read it and ask to change it, with a reason; each request waits for you on the
        Approvals screen.
      </p>

      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs grow">
          <span className="block text-slate-500 dark:text-slate-400">Model to check</span>
          <input
            aria-label="Model to check"
            value={modelId}
            onChange={(e) => setModelId(e.target.value)}
            placeholder="org/Model-7B-Instruct"
            className={`${field} w-full`}
          />
        </label>
        <Button size="sm" variant="secondary" disabled={!modelId.trim()} onClick={() => load(modelId.trim())}>
          Show its family
        </Button>
      </div>
      {preview && (
        <p className="text-xs mt-2 text-slate-700 dark:text-slate-300" data-testid="model-family-preview">
          {preview.model_id}: family key <span className="font-mono">{preview.key}</span>
          {preview.family !== preview.key ? (
            <>
              , treated as <span className="font-mono">{preview.family}</span> by an alias
            </>
          ) : (
            ', no alias'
          )}
          {preview.families.length > 1 ? ` (also ${preview.families.filter((f) => f !== preview.family).join(', ')})` : ''}.
        </p>
      )}

      <h3 className="text-sm font-medium mt-4 mb-1 text-slate-900 dark:text-slate-100">Aliases in force</h3>
      {data && data.aliases.length === 0 && (
        <p className="text-xs text-slate-600 dark:text-slate-300" data-testid="model-family-none">
          None: every model is its own family.
        </p>
      )}
      {data && data.aliases.length > 0 && (
        <ul className="stack-y-1 text-xs" data-testid="model-family-aliases">
          {data.aliases.map((a) => (
            <li key={a.key} className="flex flex-wrap items-center gap-2" data-testid="model-family-alias">
              <span className="font-mono">{a.key}</span> → <span className="font-mono">{a.family}</span>
              <span className="text-slate-500 dark:text-slate-400">
                by {a.set_by}
                {a.created_at ? ` on ${a.created_at.slice(0, 10)}` : ''}: {a.reason}
              </span>
              <Button
                size="sm"
                variant="secondary"
                disabled={!reason.trim()}
                onClick={() => void write(modelFamiliesApi.clear(a.key, reason.trim()))}
              >
                Clear
              </Button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-end gap-2 mt-3">
        <label className="text-xs">
          <span className="block text-slate-500 dark:text-slate-400">Family key</span>
          <input aria-label="Family key" value={key} onChange={(e) => setKey(e.target.value)} className={`${field} w-40`} />
        </label>
        <label className="text-xs">
          <span className="block text-slate-500 dark:text-slate-400">Is the family</span>
          <input aria-label="Is the family" value={family} onChange={(e) => setFamily(e.target.value)} className={`${field} w-40`} />
        </label>
        <label className="text-xs grow">
          <span className="block text-slate-500 dark:text-slate-400">Reason (required, also to clear)</span>
          <input aria-label="Reason for the alias change" value={reason} onChange={(e) => setReason(e.target.value)} className={`${field} w-full`} />
        </label>
        <Button
          size="sm"
          disabled={!key.trim() || !family.trim() || !reason.trim()}
          onClick={() => void write(modelFamiliesApi.set(key.trim(), family.trim(), reason.trim()))}
        >
          Save the alias
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs mt-2 text-red-700 dark:text-red-400">
          {error}
        </p>
      )}

      {data && data.history.length > 0 && (
        <ul className="text-xs text-slate-500 dark:text-slate-400 mt-3 stack-y-0.5" data-testid="model-family-history">
          {data.history.slice(0, 10).map((h, i) => (
            <li key={i}>
              {h.action === 'set' ? `${h.key} set to ${h.family}` : `${h.key} cleared`} by {h.set_by}
              {h.created_at ? ` on ${h.created_at.slice(0, 10)}` : ''}: {h.reason}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
