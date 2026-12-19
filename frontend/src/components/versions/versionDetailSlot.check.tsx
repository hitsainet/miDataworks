// ENH-014 FR-PW2.29: Run a check over every row. Pick an allowed operator whose manifest says
// `check` (it changes no row), set its parameters with the operator settings form, and post
// POST /versions/{id}/checks; the slot follows the job and shows pass, or the refusal with its code.
// It reads rows, calls no model and writes nothing.
import { useEffect, useState } from 'react';

import { Button } from '@/components/common/Button';
import { SchemaForm } from '@/components/operators/SchemaForm';
import type { VersionSlot } from '@/components/versions/versionSlots';
import { useCurationStore } from '@/stores/curationStore';
import type { Job } from '@/types/api';
import type { VersionCheckResult } from '@/types/curation';
import type { OperatorEntry } from '@/types/operators';
import type { Version } from '@/types/versions';

const control = 'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-sm';

export function VersionCheckSlot({ version }: { version: Version }) {
  const operators = useCurationStore((s) => s.checkOperators);
  const fetchCheckOperators = useCurationStore((s) => s.fetchCheckOperators);
  const fetchOperatorEntry = useCurationStore((s) => s.fetchOperatorEntry);
  const runVersionCheck = useCurationStore((s) => s.runVersionCheck);
  const running = useCurationStore((s) => s.running.versionCheck ?? false);
  const error = useCurationStore((s) => s.errors.versionCheck ?? null);
  const [ref, setRef] = useState('');
  const [entry, setEntry] = useState<OperatorEntry | null>(null);
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [split, setSplit] = useState('');
  const [job, setJob] = useState<Job | null>(null);
  useEffect(() => {
    void fetchCheckOperators();
  }, [fetchCheckOperators]);

  const choose = async (value: string) => {
    setRef(value);
    setEntry(null);
    setParams({});
    setJob(null);
    const chosen = operators?.find((o) => o.ref === value);
    if (chosen) setEntry(await fetchOperatorEntry(chosen.name, chosen.version));
  };
  const run = async () => {
    if (!entry) return;
    setJob(null);
    setJob(await runVersionCheck(version.id, { name: entry.name, version: entry.version, ...(split ? { split } : {}), params }));
  };
  const result = job?.result as VersionCheckResult | null | undefined;

  if (operators !== null && operators.length === 0)
    return <p className="text-sm text-slate-500 dark:text-slate-400">No allowed operator is a check (its manifest must say it changes no row). Allow one on the Operators screen.</p>;
  return (
    <div className="text-sm stack-y-3">
      <div className="flex flex-wrap gap-3 items-end">
        <label className="text-xs text-slate-600 dark:text-slate-300">
          <span className="block">Check operator</span>
          <select aria-label="Check operator" value={ref} onChange={(e) => void choose(e.target.value)} className={control}>
            <option value="">Choose a check…</option>
            {(operators ?? []).map((o) => (
              <option key={o.ref} value={o.ref}>{o.ref}{o.description ? ` · ${o.description}` : ''}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-600 dark:text-slate-300">
          <span className="block">Split</span>
          <select aria-label="Split to check" value={split} onChange={(e) => setSplit(e.target.value)} className={control}>
            <option value="">Every split</option>
            {version.splits.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
          </select>
        </label>
      </div>
      {entry?.manifest && <SchemaForm schema={entry.manifest.params_schema} values={params} onChange={setParams} />}
      <Button size="sm" variant="secondary" loading={running} disabled={!entry || running} onClick={() => void run()}>
        Run a check
      </Button>
      {job && job.status !== 'completed' && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-300">The check job {job.id} ended {job.status}{job.error ? `: ${job.error}` : '.'}</p>
      )}
      {result && result.verdict === 'pass' && (
        <p className="text-xs text-green-700 dark:text-green-300" data-testid="check-verdict">
          Pass: {result.operator} read {(result.rows_checked ?? 0).toLocaleString('en-US')} of {result.rows_in_scope.toLocaleString('en-US')} rows ({result.split ?? 'every split'}) and refused none.
        </p>
      )}
      {result && result.verdict === 'refused' && (
        <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="check-verdict">
          Refused by {result.operator} ({result.refusal?.code}): {result.refusal?.message}
        </p>
      )}
      {error && <p role="alert" className="text-xs text-red-700 dark:text-red-300">{error}</p>}
    </div>
  );
}

const slot: VersionSlot = {
  id: 'version-check',
  order: 140,
  title: 'Run a check over every row',
  applies: (v) => v.state !== 'deleted' && v.splits.length > 0,
  Component: VersionCheckSlot,
};
export default slot;
