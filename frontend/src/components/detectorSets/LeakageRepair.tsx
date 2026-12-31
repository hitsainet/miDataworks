// "Plan leakage repair" beside D-4 (ENH-014 PW2 FR-PW2.11; PII run F-4): per role that gives rows
// up, the rows it loses, and the one-step drop_leakage_pairs recipe to save on the Recipes screen.
// The plan records D-4's leakage report when it is the first read at these parameters (the recipe
// is pinned to it), so the button says so.
import { RefusalBox } from '@/components/common/RefusalBox';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import { navigate } from '@/utils/navigate';

import { ROLE_WORDS, count } from './format';

const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-2 py-1 text-xs focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';

export function LeakageRepair() {
  const plan = useDetectorSetsStore((s) => s.leakagePlan);
  const error = useDetectorSetsStore((s) => s.leakageError);
  const planLeakageRepair = useDetectorSetsStore((s) => s.planLeakageRepair);
  return (
    <div className="mt-2 stack-y-1" data-testid="leakage-repair">
      <button type="button" className={secondary} onClick={() => void planLeakageRepair()}>
        Plan leakage repair (records the leakage report)
      </button>
      <RefusalBox refusal={error} testId="leakage-repair-refusal" />
      {plan && (
        <div className="text-xs stack-y-1" data-testid="leakage-repair-plan">
          <p>{count(plan.crossing_pairs)} near-duplicate pairs cross between roles{plan.leakage_report_id ? ` (leakage report ${plan.leakage_report_id})` : ''}.</p>
          {plan.message && <p>{plan.message}</p>}
          {plan.repairs.map((r) => (
            <div key={r.role_id} className="rounded-control border border-slate-200 dark:border-slate-700/60 p-2" data-testid={`repair-${r.role_id}`}>
              <p>
                {ROLE_WORDS[r.role]} ({r.role_name}, split {r.split}) gives up {count(r.rows_to_drop)} rows; {r.keeps_whole.map((k) => ROLE_WORDS[k.role]).join(', ') || 'no role'} kept whole.
              </p>
              <details>
                <summary className="cursor-pointer">The one-step recipe</summary>
                <pre className="mt-1 overflow-x-auto font-mono">{JSON.stringify(r.recipe_body, null, 2)}</pre>
              </details>
            </div>
          ))}
          {plan.repairs.length > 0 && (
            <button type="button" className={secondary} onClick={() => navigate('recipes')}>Open Recipes to save and build it</button>
          )}
        </div>
      )}
    </div>
  );
}
