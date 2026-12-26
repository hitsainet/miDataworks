// Feature 026 (FR-026.17 - .20): the fitting/evaluation overlap check. It never refuses a publish;
// it says what it found, and the set's detail names the decontaminate steps that would remove it.
import { useState } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';
import type { JlensOverlap } from '@/types/jlens';

import { card, input, primary } from './styles';

export function OverlapWords({ overlap }: { overlap: JlensOverlap | null }) {
  if (!overlap) return <span>No evaluation versions named.</span>;
  if (overlap.state === 'not_checked') return <span>Not checked: a report is missing or its pinned rows moved.</span>;
  const counts = overlap.counts ?? {};
  return (
    <span>
      Checked against {overlap.against.length} version{overlap.against.length === 1 ? '' : 's'}:{' '}
      {Object.entries(counts).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(', ') || 'no overlap'}.
    </span>
  );
}

export function OverlapCard() {
  const overlap = useJlensSetsStore((s) => s.overlap);
  const runOverlap = useJlensSetsStore((s) => s.runOverlap);
  const [fit, setFit] = useState('');
  const [evals, setEvals] = useState('');
  const ids = evals.split(/[\s,]+/).filter(Boolean);
  return (
    <section className={card} data-testid="overlap-card">
      <h2 className="text-base font-semibold">Overlap with evaluation sets</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Exact and near duplicates between the fitting version and up to 15 evaluation versions, and short evaluation
        prompts contained in a fitting row. Overlap never blocks a publish; it is carried as a caveat.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <input aria-label="Fitting version ID" placeholder="Fitting version ID" className={input} value={fit} onChange={(e) => setFit(e.target.value)} />
        <input aria-label="Evaluation version IDs" placeholder="Evaluation version IDs (comma separated)" className={`${input} w-full sm:w-auto sm:min-w-72`} value={evals} onChange={(e) => setEvals(e.target.value)} />
        <button type="button" className={primary} disabled={!fit.trim() || ids.length === 0 || ids.length > 15}
          onClick={() => void runOverlap(fit.trim(), ids)}>
          Check overlap
        </button>
      </div>
      {overlap && (
        <p className="text-sm" data-testid="overlap-result"><OverlapWords overlap={overlap.overlap} /></p>
      )}
    </section>
  );
}
