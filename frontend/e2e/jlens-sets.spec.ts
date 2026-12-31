import { expect, test } from '@playwright/test';

import { stubApi } from './fixtures';

// Feature 026 (FTASKS 9.6): the fitting-corpus journey on the J-Lens sets screen, in light and dark
// mode: plan (the band's source shown), build with exactly the planned values, check overlap, then
// send a published fitting corpus to miWorkbench from the shelf.
const theme = (t: string) =>
  window.localStorage.setItem('midataworks-ui-preferences', JSON.stringify({ state: { theme: t, sidebar: { collapsed: false, mobileOpen: false } }, version: 0 }));

const MODEL = 'org/model-a';
const BAND = {
  min_chars: 400,
  max_chars: 550,
  band_basis: { source: 'miworkbench_fit_default', reason: 'fit defaults', reference: 'the fitter', tokenizer_revision: null, upstream_max_chars: 2000 },
  miworkbench_read: null,
};
const SET = {
  version_id: 'ver_fit', dataset_id: 'ds_1', number: 1, state: 'ready', sensitivity: 'not_sensitive',
  set_kind: 'fit_corpus', model_id: MODEL, splits: ['fit'], created_at: null,
};

for (const mode of ['dark', 'light'] as const) {
  test(`J-Lens fitting corpus journey (${mode})`, async ({ page }) => {
    const posts: Array<{ path: string; body: unknown }> = [];
    await stubApi(page, {
      extra: (path, method, _url, body) => {
        if (method === 'POST' && path.startsWith('/api/v1/jlens/')) posts.push({ path, body });
        if (path === '/api/v1/jlens/sets' && method === 'GET') return { items: [SET] };
        if (path === '/api/v1/jlens/fit-corpus/plan') {
          return { model_id: MODEL, recipe: 'J-Lens fitting corpus: model A', n: 1200, seed: 0, concept_share_cap: 0.1, band: BAND, rows_available: 1500, floor: 100, buildable: true, refusals: [] };
        }
        if (path === '/api/v1/jlens/fit-corpus') {
          return { status: 202, body: { model_id: MODEL, recipe_id: 'rec_1', recipe_revision_id: 'rev_1', band: BAND, build: 'started', job_id: 'job_7', version_id: null, seed: 0, request_digest: 'd' } };
        }
        if (path === '/api/v1/jlens/overlap' && method === 'POST') {
          return { fit_version_id: 'ver_fit', leakage: {}, contamination: {}, overlap: { state: 'checked', against: ['ver_eval'], report_ids: ['r1', 'r2'], counts: { exact: 0, near: 1 } } };
        }
        if (path === '/api/v1/jlens/sets/ver_fit/send') return { version_id: 'ver_fit', request: {}, mistudio: {} };
        return undefined;
      },
    });
    await page.addInitScript(theme, mode);
    await page.goto('/#/jlens-sets');
    await expect(page.getByRole('heading', { level: 1, name: 'J-Lens sets' })).toBeVisible();
    // 026 added more cards with Build / Plan buttons: every fitting-corpus control is scoped to its card.
    const fit = page.getByTestId('fit-corpus-card');
    await fit.getByLabel('Model', { exact: true }).fill(MODEL);
    await fit.getByLabel('Input ID').fill('src_wikitext');
    await expect(fit.getByRole('button', { name: 'Build' })).toBeDisabled();
    await fit.getByRole('button', { name: 'Plan' }).click();
    await expect(page.getByTestId('fit-band-source')).toContainText("The recipe's own fit default");
    await expect(page.getByTestId('fit-plan')).toContainText('1,500 rows of the inputs fall inside the band');
    await fit.getByLabel('Dataset ID').fill('ds_1');
    await fit.getByRole('button', { name: 'Build' }).click();
    await expect(page.getByTestId('fit-built')).toContainText('Build job job_7 started');
    await page.getByLabel('Fitting version ID').fill('ver_fit');
    await page.getByLabel('Evaluation version IDs').fill('ver_eval');
    await page.getByRole('button', { name: 'Check overlap' }).click();
    await expect(page.getByTestId('overlap-result')).toContainText('Checked against 1 version: exact 0, near 1.');
    await page.screenshot({ path: `e2e/captures/${mode}-jlens-sets.png`, fullPage: true });
    await page.getByTestId('jlens-set-ver_fit').getByRole('button', { name: 'Send to miWorkbench' }).click();
    await expect(page.getByTestId('jlens-set-ver_fit')).toContainText('Sent to miWorkbench');
    expect(posts.map((p) => p.path)).toEqual([
      '/api/v1/jlens/fit-corpus/plan',
      '/api/v1/jlens/fit-corpus',
      '/api/v1/jlens/overlap',
      '/api/v1/jlens/sets/ver_fit/send',
    ]);
    expect(posts[1].body).toEqual({ model_id: MODEL, inputs: [{ kind: 'source', source_id: 'src_wikitext' }], dataset_id: 'ds_1' });
  });
}
