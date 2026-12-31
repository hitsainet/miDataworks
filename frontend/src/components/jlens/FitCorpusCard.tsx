// Feature 026 (FR-026.11): plan and build a J-Lens fitting corpus from a model's built-in recipe.
// The plan is a dry run (band and its source, rows inside the band against the 100-row floor, every
// refusal); Build is enabled only for a plan that passed, made for exactly these values.
import { useState } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';
import type { FitCorpusRequest } from '@/types/jlens';

import { bandSourceWords } from './bandWords';
import { card, input, primary, secondary } from './styles';

const num = (v: string): number | undefined => (v.trim() === '' ? undefined : Number(v));

export function FitCorpusCard() {
  const plan = useJlensSetsStore((s) => s.plan);
  const built = useJlensSetsStore((s) => s.built);
  const planFitCorpus = useJlensSetsStore((s) => s.planFitCorpus);
  const buildFitCorpus = useJlensSetsStore((s) => s.buildFitCorpus);
  const [model, setModel] = useState('');
  const [kind, setKind] = useState<'source' | 'version'>('source');
  const [inputId, setInputId] = useState('');
  const [n, setN] = useState('');
  const [seed, setSeed] = useState('');
  const [minChars, setMinChars] = useState('');
  const [maxChars, setMaxChars] = useState('');
  const [reason, setReason] = useState('');
  const [reference, setReference] = useState('');
  const [datasetId, setDatasetId] = useState('');
  const [plannedFor, setPlannedFor] = useState<string | null>(null);

  const request = (): FitCorpusRequest => {
    const body: FitCorpusRequest = {
      model_id: model.trim(),
      inputs: [kind === 'source' ? { kind, source_id: inputId.trim() } : { kind, version_id: inputId.trim() }],
    };
    if (num(n) !== undefined) body.n = num(n);
    if (num(seed) !== undefined) body.seed = num(seed);
    if (minChars.trim() && maxChars.trim()) {
      body.band = { min_chars: Number(minChars), max_chars: Number(maxChars), reason: reason.trim(), reference: reference.trim() };
    }
    return body;
  };
  const key = JSON.stringify(request());
  const canPlan = model.trim() !== '' && inputId.trim() !== '';
  const canBuild = plan !== null && plan.buildable && plannedFor === key && datasetId.trim() !== '';

  return (
    <section className={card} data-testid="fit-corpus-card">
      <h2 className="text-base font-semibold">Fitting corpus</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Plain text cut and banded the way miWorkbench fits a J-Lens, sampled to exactly n rows (at least 100) in one split
        named fit. The band comes from the model&apos;s built-in recipe, else from miWorkbench&apos;s measurement, else from
        what you enter below with the measurement it comes from.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <input aria-label="Model" placeholder="Model (repository ID)" className={input} value={model} onChange={(e) => setModel(e.target.value)} />
        <select aria-label="Input kind" className={input} value={kind} onChange={(e) => setKind(e.target.value as 'source' | 'version')}>
          <option value="source">Source</option>
          <option value="version">Version</option>
        </select>
        <input aria-label="Input ID" placeholder="Source or version ID" className={input} value={inputId} onChange={(e) => setInputId(e.target.value)} />
        <input aria-label="Rows (n)" placeholder="Rows (n)" inputMode="numeric" className={`${input} w-24`} value={n} onChange={(e) => setN(e.target.value)} />
        <input aria-label="Seed" placeholder="Seed" inputMode="numeric" className={`${input} w-20`} value={seed} onChange={(e) => setSeed(e.target.value)} />
      </div>
      <details>
        <summary className="cursor-pointer text-sm">Enter the band (only when miWorkbench has no measurement)</summary>
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <input aria-label="Minimum characters" placeholder="Minimum characters" inputMode="numeric" className={`${input} w-40`} value={minChars} onChange={(e) => setMinChars(e.target.value)} />
          <input aria-label="Maximum characters" placeholder="Maximum characters" inputMode="numeric" className={`${input} w-40`} value={maxChars} onChange={(e) => setMaxChars(e.target.value)} />
          <input aria-label="Measured how" placeholder="Measured how" className={input} value={reason} onChange={(e) => setReason(e.target.value)} />
          <input aria-label="Measurement reference" placeholder="Measurement reference" className={input} value={reference} onChange={(e) => setReference(e.target.value)} />
        </div>
      </details>
      <div className="flex flex-wrap items-end gap-2">
        <button type="button" className={secondary} disabled={!canPlan}
          onClick={async () => { if (await planFitCorpus(request())) setPlannedFor(key); }}>
          Plan
        </button>
        <input aria-label="Dataset ID" placeholder="Dataset ID" className={input} value={datasetId} onChange={(e) => setDatasetId(e.target.value)} />
        <button type="button" className={primary} disabled={!canBuild}
          onClick={() => void buildFitCorpus({ ...request(), dataset_id: datasetId.trim() })}>
          Build
        </button>
      </div>
      {plan && (
        <div className="stack-y-1 text-sm" data-testid="fit-plan">
          <p>
            {plan.recipe}: {plan.n.toLocaleString('en-US')} rows, {plan.band.min_chars} to {plan.band.max_chars} characters, seed {plan.seed}.
          </p>
          <p data-testid="fit-band-source">{bandSourceWords(plan.band)}</p>
          <p>
            {plan.rows_available.toLocaleString('en-US')} rows of the inputs fall inside the band (the floor is {plan.floor}).
          </p>
          {plan.sensitivity && (
            <p data-testid="fit-sensitivity">
              {plan.sensitivity.value === 'not_sensitive'
                ? 'Declared not sensitive: every input is a public, ungated Hub dataset.'
                : `Declared sensitive (${plan.sensitivity.inputs.filter((i) => !i.public).map((i) => i.why).join(', ') || 'no inputs'}); miWorkbench will not fit a J-Lens on it.`}
            </p>
          )}
          {plan.refusals.length > 0 ? (
            <ul className="list-disc pl-5 text-red-700 dark:text-red-300" data-testid="fit-refusals">
              {plan.refusals.map((r) => <li key={r.code + r.message}>{r.code}: {r.message}</li>)}
            </ul>
          ) : (
            <p className="text-green-700 dark:text-green-300">Ready to build.</p>
          )}
        </div>
      )}
      {built && (
        <p className="text-sm" data-testid="fit-built">
          Recipe {built.recipe_id} saved.{' '}
          {built.build === 'existing'
            ? `An identical build already made version ${built.version_id}.`
            : `Build job ${built.job_id} ${built.build === 'running' ? 'is already running' : 'started'}.`}
        </p>
      )}
    </section>
  );
}
