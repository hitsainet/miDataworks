// ENH-014 FR-PW2.23 (D8, Q-PW2-5 (a)): the saved drafts on New dataset. Lists every draft
// (GET /recipe-drafts, newest first): its name, recipe, dataset, current step, who last wrote it
// and when (ET). Open switches the page to that draft with one GET and keeps the current one;
// "Start a new draft" makes one more without deleting anything ("Start over" keeps its meaning).
// A link to one draft is #/new-dataset/<draft id> (NewDatasetPanel opens it).
import { useEffect } from 'react';

import { Button } from '@/components/common/Button';
import { WhoBadge } from '@/components/common/WhoBadge';
import { useDatasetsStore } from '@/stores/datasetsStore';
import { useDraftsStore } from '@/stores/draftsStore';
import { useRecipesStore } from '@/stores/recipesStore';
import type { RecipeDraft } from '@/types/recipes';
import { formatEt } from '@/utils/format';

/** The address that opens one draft on New dataset (an agent can hand this to the operator). */
export const draftLink = (id: string): string => `#/new-dataset/${encodeURIComponent(id)}`;

const draftName = (d: RecipeDraft): string => {
  const choices = (d.flow_state.choices ?? {}) as { dataset_name?: unknown };
  return d.name ?? (typeof choices.dataset_name === 'string' && choices.dataset_name ? choices.dataset_name : 'Untitled draft');
};

export function SavedDrafts() {
  const drafts = useDraftsStore((s) => s.drafts);
  const total = useDraftsStore((s) => s.draftsTotal);
  const current = useDraftsStore((s) => s.draft);
  const fetchDrafts = useDraftsStore((s) => s.fetchDrafts);
  const openDraft = useDraftsStore((s) => s.openDraft);
  const startNewDraft = useDraftsStore((s) => s.startNewDraft);
  const recipes = useRecipesStore((s) => s.recipes);
  const datasets = useDatasetsStore((s) => s.datasets);
  const fetchRecipes = useRecipesStore((s) => s.fetchRecipes);
  const fetchDatasets = useDatasetsStore((s) => s.fetchDatasets);
  useEffect(() => {
    void fetchDrafts();
    void fetchRecipes();
    void fetchDatasets();
  }, [fetchDrafts, fetchRecipes, fetchDatasets]);
  // Opening or starting a draft changes the current one; the list is read again so it shows it.
  const currentId = current?.id;
  useEffect(() => {
    if (currentId) void fetchDrafts();
  }, [currentId, fetchDrafts]);

  const recipeName = (id: string | null) => (id ? (recipes.find((r) => r.id === id)?.name ?? id) : 'none yet');
  const datasetName = (id: string | null) => (id ? (datasets.find((d) => d.id === id)?.name ?? id) : 'none yet');
  const list = drafts ?? [];

  return (
    <details className="mb-5 rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-4" data-testid="saved-drafts">
      <summary className="cursor-pointer font-semibold">
        Saved drafts{drafts ? ` (${total.toLocaleString('en-US')}${total > list.length ? `, the newest ${list.length.toLocaleString('en-US')} shown` : ''})` : ''}
      </summary>
      <p className="text-xs text-slate-500 dark:text-slate-400 mt-2 mb-3">
        Every guided draft, newest first, the agent's included. Open one to continue it here; the draft you leave is kept. A link to a draft is this screen's address followed by /&lt;draft ID&gt;.
      </p>
      {drafts !== null && list.length === 0 && <p className="text-sm text-slate-500 dark:text-slate-400">No saved drafts.</p>}
      {list.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left" data-testid="saved-drafts-table">
            <thead>
              <tr className="text-slate-500 dark:text-slate-400">
                {['Draft', 'Recipe', 'Dataset', 'Step', 'Last written by', 'When (ET)', ''].map((h) => <th key={h} scope="col" className="px-2 py-1 font-medium">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {list.map((d) => {
                const isCurrent = d.id === currentId;
                return (
                  <tr key={d.id} className="border-t border-slate-200 dark:border-slate-700" data-testid="saved-draft-row" data-current={isCurrent ? 'yes' : 'no'}>
                    <td className="px-2 py-1">{draftName(d)}{isCurrent && <span className="ml-1 text-slate-500 dark:text-slate-400">(open now)</span>}</td>
                    <td className="px-2 py-1">{recipeName(d.recipe_id)}</td>
                    <td className="px-2 py-1">{datasetName(d.dataset_id)}</td>
                    <td className="px-2 py-1">{d.flow_state.step ?? 'import'}</td>
                    <td className="px-2 py-1"><WhoBadge who={d.updated_by} /></td>
                    <td className="px-2 py-1">{formatEt(d.updated_at) ?? 'not recorded'}</td>
                    <td className="px-2 py-1 text-right">
                      <Button size="sm" variant="secondary" disabled={isCurrent} onClick={() => void openDraft(d.id)} aria-label={`Open draft ${draftName(d)}`}>
                        Open
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex justify-end mt-3">
        <Button size="sm" variant="secondary" onClick={() => void startNewDraft()}>
          Start a new draft
        </Button>
      </div>
    </details>
  );
}
