// ENH-014 FR-PW2.36: Make an index source. A source of N rows made from nothing: one integer column
// (start .. start + rows - 1) that drives deterministic generators (POST /sources/index,
// IndexSourceIn). It imports through the same job as an upload and is content-addressed: the same
// request returns the same source. The bounds below are the server's; it refuses them the same way.
import { useState } from 'react';

import { Button } from '@/components/common/Button';
import { useSourcesStore } from '@/stores/sourcesStore';

const field =
  'w-full rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-hidden focus:ring-2 focus:ring-indigo-500';
export const MAX_INDEX_ROWS = 10_000_000;
const COLUMN = /^[A-Za-z][A-Za-z0-9_]{0,63}$/;
const SPLIT = /^[A-Za-z0-9_.-]{1,64}$/;

export function IndexSourceForm() {
  const createIndexSource = useSourcesStore((s) => s.createIndexSource);
  const [rows, setRows] = useState('1000');
  const [column, setColumn] = useState('idx');
  const [start, setStart] = useState('0');
  const [split, setSplit] = useState('train');
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  const n = /^\d+$/.test(rows.trim()) ? Number(rows.trim()) : NaN;
  const first = /^\d+$/.test(start.trim()) ? Number(start.trim()) : NaN;
  const problem = !Number.isSafeInteger(n) || n < 1 || n > MAX_INDEX_ROWS
    ? `Rows is a whole number from 1 to ${MAX_INDEX_ROWS.toLocaleString('en-US')}.`
    : !COLUMN.test(column)
      ? 'The column name starts with a letter and holds only letters, digits and underscores (at most 64).'
      : !Number.isSafeInteger(first)
        ? 'Start is a whole number, 0 or more.'
        : !SPLIT.test(split)
          ? 'The split name holds only letters, digits, dots, hyphens and underscores (at most 64).'
          : null;

  const make = async () => {
    if (problem) return;
    setBusy(true);
    setRefusal(null);
    try {
      const outcome = await createIndexSource({ rows: n, column, start: first, split });
      if (outcome.kind === 'refused') setRefusal(outcome.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="mb-6 rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-5" data-testid="index-source-form">
      <summary className="cursor-pointer font-semibold text-slate-900 dark:text-slate-100">Make an index source</summary>
      <p className="text-xs text-slate-500 dark:text-slate-400 mt-2 mb-3">
        Rows of one integer column, counting up from Start, to drive a generator that needs only a row count. Build from it with the column named as content: an integer column is not detected as text.
      </p>
      <div className="grid gap-3 sm:grid-cols-4">
        <label className="text-xs text-slate-600 dark:text-slate-300">Rows
          <input aria-label="Index rows" inputMode="numeric" value={rows} onChange={(e) => setRows(e.target.value)} className={field} />
        </label>
        <label className="text-xs text-slate-600 dark:text-slate-300">Column
          <input aria-label="Index column" value={column} onChange={(e) => setColumn(e.target.value)} className={`${field} font-mono`} />
        </label>
        <label className="text-xs text-slate-600 dark:text-slate-300">Start
          <input aria-label="Index start" inputMode="numeric" value={start} onChange={(e) => setStart(e.target.value)} className={field} />
        </label>
        <label className="text-xs text-slate-600 dark:text-slate-300">Split
          <input aria-label="Index split" value={split} onChange={(e) => setSplit(e.target.value)} className={`${field} font-mono`} />
        </label>
      </div>
      {problem && <p role="alert" className="text-xs mt-2 text-red-700 dark:text-red-400" data-testid="index-local-refusal">{problem}</p>}
      {refusal && <p role="alert" className="text-xs mt-2 text-red-700 dark:text-red-400" data-testid="index-refusal">{refusal}</p>}
      <div className="flex justify-end mt-3">
        <Button size="sm" loading={busy} disabled={Boolean(problem) || busy} onClick={() => void make()}>
          Make an index source
        </Button>
      </div>
    </details>
  );
}
