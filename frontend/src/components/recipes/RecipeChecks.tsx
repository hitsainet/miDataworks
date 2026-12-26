// ENH-014 FR-PW2.24 - .26: the checks a recipe offers before it is built or changed.
// - BuildPlanView: the dry run of a build (POST /versions/plan); writes nothing.
// - UpgradePlanView: per step, the current operator version and whether the step's parameters
//   would be valid against it (POST /operators/upgrade-plan).
// - CompareWith: every difference from one recipe or generation template to another
//   (POST /differences), as RFC 6901 (JSON Pointer) paths.
import { useState } from 'react';

import { Button } from '@/components/common/Button';
import { useRecipesStore } from '@/stores/recipesStore';
import type { BuildPlan, CloneDifference, UpgradePlan } from '@/types/recipes';

const n = (v: number) => v.toLocaleString('en-US');
const field = 'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500';

/** FR-PW2.24: what Build would count against the agent labelling window and the cell caps. */
export function BuildPlanView({ plan }: { plan: BuildPlan }) {
  const l = plan.labelling;
  const problems = [...plan.validation.body_errors, ...plan.validation.steps.flatMap((s) => s.errors)].map((e) => e.message);
  return (
    <div className="mt-3 rounded-control border border-slate-200 dark:border-slate-700 p-3 text-xs" data-testid="build-plan">
      <p className={plan.valid ? 'text-green-700 dark:text-green-300' : 'text-amber-700 dark:text-amber-300'}>
        {plan.valid ? `The build would run on ${n(plan.rows_in)} input rows.` : `The build would be refused: ${problems.join(' ') || plan.bindings_error?.message || plan.column_roles_error?.message || 'the recipe does not validate.'}`}
      </p>
      <p className="mt-1">
        Agent labelling window: {n(l.rows_counted)} rows would count ({n(l.rows_per_step)} per labelling step, {l.counted_steps.length} step{l.counted_steps.length === 1 ? '' : 's'}); {n(l.window_total_now)} already counted in the last {l.window_hours} hours, against {n(l.threshold)}. {l.agent_needs_approval ? 'An agent asking for this build would wait for your approval.' : 'An agent would not need approval.'}
      </p>
      {plan.balancers.map((b) => (
        <p key={b.step} className="mt-1">
          Step {b.step}, cell balancer on {b.column} by {b.label_column}:{' '}
          {b.refused ? `refused (${b.refused.code}): ${b.refused.message}` : b.computable ? `cap ${n(b.cap ?? 0)} rows per cell${b.exact === false ? ' (estimated)' : ''}; keeps ${n(b.rows_kept ?? 0)} of ${n(b.rows_in ?? 0)} rows, drops ${n(b.rows_dropped ?? 0)}` : `not computable: ${b.reason ?? 'no reason given'}`}
        </p>
      ))}
      <p className="mt-1 text-slate-500 dark:text-slate-400">{plan.writes}</p>
    </div>
  );
}

/** FR-PW2.25: per step, the current version and whether its parameters stay valid. */
export function UpgradePlanView({ plan }: { plan: UpgradePlan }) {
  const changing = plan.steps.filter((s) => s.changes).length;
  return (
    <div className="mt-3 rounded-control border border-slate-200 dark:border-slate-700 p-3 text-xs" data-testid="upgrade-plan">
      <p className="mb-1">{changing === 0 ? 'Every step already uses its operator\'s current version.' : `${changing} of ${plan.steps.length} steps have a newer operator version.`} Nothing changes until you save a revision.</p>
      <table className="w-full text-left">
        <thead>
          <tr className="text-slate-500 dark:text-slate-400">
            {['Step', 'Operator', 'Now', 'Current', 'Parameters'].map((h) => <th key={h} scope="col" className="px-2 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {plan.steps.map((s) => (
            <tr key={s.index} className="border-t border-slate-200 dark:border-slate-700">
              <td className="px-2">{s.index}</td>
              <td className="px-2 font-mono">{s.operator}</td>
              <td className="px-2 font-mono">{s.from}</td>
              <td className="px-2 font-mono">{s.to ?? 'none runnable'}</td>
              <td className={`px-2 ${s.params_valid ? 'text-green-700 dark:text-green-300' : 'text-amber-700 dark:text-amber-300'}`}>
                {s.params_valid ? 'valid' : `not valid: ${s.errors.map((e) => `${e.pointer || 'step'} ${e.message}`).join('; ')}`}
                {s.conformance_note ? ` (${s.conformance_note})` : ''}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** FR-PW2.26: "Compare with…" one other recipe or template of the same kind. */
export function CompareWith({ kind, a, aLabel, others }: { kind: 'recipe' | 'generation_template'; a: string; aLabel: string; others: Array<{ id: string; label: string }> }) {
  const compareObjects = useRecipesStore((s) => s.compareObjects);
  const [b, setB] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CloneDifference | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const answer = await compareObjects(kind, a, b);
      if (typeof answer === 'string') setError(answer);
      else setResult(answer);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-3 text-xs" data-testid={`compare-${a}`}>
      <div className="flex flex-wrap items-end gap-2">
        <label>
          <span className="block text-slate-500 dark:text-slate-400 mb-1">Compare {aLabel} with</span>
          <select aria-label={`Compare ${aLabel} with`} className={field} value={b} onChange={(e) => { setB(e.target.value); setResult(null); }}>
            <option value="">Choose one…</option>
            {others.filter((o) => o.id !== a).map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
        <Button size="sm" variant="secondary" loading={busy} disabled={!b || busy} onClick={() => void run()}>
          Show the differences
        </Button>
      </div>
      {error && <p role="alert" className="mt-1 text-red-700 dark:text-red-300">{error}</p>}
      {result && (
        <div className="mt-2" data-testid="compare-result">
          {result.same ? (
            <p>No difference in {result.compared.join(', ')}.</p>
          ) : (
            <ul className="stack-y-0.5 font-mono">
              {result.difference.map((d, i) => (
                <li key={i}>
                  {d.op} {d.path}
                  {'old' in d ? ` · was ${JSON.stringify(d.old)}` : ''}
                  {'new' in d ? ` · now ${JSON.stringify(d.new)}` : ''}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
