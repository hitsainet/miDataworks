import { expect, test } from '@playwright/test';

import { stubApi } from './fixtures';
import { META } from './fixtures002';

// Train D4 (2026-11-29; ENH-011 DW-1 3.1): the operator's live sequence on a floored recipe's guided
// draft, through the built app in a real browser. The drafts routes keep one stored row the way the
// backend does (a PUT stores what is sent, a GET answers it), so what each save saw is the body the
// app really wrote. Live, a tab older than the DW-1 fix wrote the first edit without the floor.
const STEP = { operator: 'empty_content', version: '1.0.0', params: {} };
const DRAFT = {
  id: 'draft-1', recipe_id: 'rec-1', dataset_id: null, name: 'floored guided draft',
  body: { format: 'dw.recipe/v1', steps: [STEP], visibility_floor: 'private_only' },
  step_labels: ['Drop empty rows'], inputs: [], flow_state: { step: 'curate', choices: {} }, updated_by: 'agent:dataworks-mcp', updated_at: '',
};
const EMPTY_CONTENT = {
  name: 'empty_content', version: '1.0.0', ref: 'empty_content@1.0.0', state: 'allowed', origin: 'native', provider: 'native', error: null,
  manifest_hash: 'a'.repeat(64), entry_point: null, kind: 'filter', description: 'Drops rows whose content columns are all empty or whitespace.',
  provider_version: 'midataworks-004', scope: 'row', has_thresholds: false, queue: 'curation', endpoint_role: null,
  manifest: { params_schema: { type: 'object', properties: {}, required: [], additionalProperties: false } },
};

for (const mode of ['dark', 'light'] as const) {
  test(`a floored recipe's guided draft is saved floored (${mode})`, async ({ page }) => {
    let stored: Record<string, unknown> = structuredClone(DRAFT);
    const puts: Array<Record<string, unknown>> = [];
    const saves: Array<{ status: number; body: unknown }> = [];
    await stubApi(page, {
      extra: (path, method, _url, body) => {
        if (path === '/api/v1/datasets/meta') return META;
        if (path === '/api/v1/operators' && method === 'GET') return { items: [{ ...EMPTY_CONTENT, manifest: undefined }], total: 1, page: 1, limit: 200, summary: { allowed: 1 } };
        if (path === '/api/v1/operators/empty_content/1.0.0') return EMPTY_CONTENT;
        if (path === '/api/v1/recipes/validate') return { valid: true, body_errors: [], steps: [] };
        if (path === '/api/v1/recipe-drafts/draft-1' && method === 'PUT') {
          puts.push(body as Record<string, unknown>);
          stored = { ...stored, ...(body as object) };
          return stored;
        }
        if (path === '/api/v1/recipe-drafts/draft-1' && method === 'GET') return stored;
        if (path === '/api/v1/recipe-drafts/draft-1/save') {
          const steps = (stored.body as { steps: Array<{ operator: string }> }).steps;
          const blank = steps.some((s) => !s.operator);
          saves.push({ status: blank ? 422 : 201, body: structuredClone(stored.body) });
          return blank
            ? { status: 422, body: { error: { code: 'recipe_invalid', message: 'The recipe is not runnable: steps [2] have problems.', details: {} } } }
            : { status: 201, body: { id: 'rev-2', recipe_id: 'rec-1', revision_number: 2, body: stored.body, step_labels: stored.step_labels, carried_declarations: [] } };
        }
        return undefined;
      },
    });
    await page.addInitScript((theme) => {
      window.localStorage.setItem('midataworks-ui-preferences', JSON.stringify({ state: { theme, sidebar: { collapsed: false, mobileOpen: false } }, version: 0 }));
      window.localStorage.setItem('midataworks-guided-draft', JSON.stringify({ id: 'draft-1' }));
    }, mode);
    await page.goto('/#/new-dataset');
    const note = page.getByLabel('Note for step 1');
    await expect(note).toHaveValue('Drop empty rows');
    await expect(page.getByTestId('step-no-settings')).toBeVisible();

    await page.getByRole('button', { name: 'Add another step' }).click();
    await expect.poll(() => puts.length).toBe(1);
    await page.getByRole('button', { name: 'Save draft as recipe' }).click();
    await expect.poll(() => saves.length).toBe(1);
    await page.getByRole('button', { name: 'Remove step 2' }).click();
    await note.fill('Keep empty rows');
    await page.getByRole('button', { name: 'Save draft as recipe' }).click();
    await expect.poll(() => saves.length).toBe(2);

    expect(saves.map((s) => s.status)).toEqual([422, 201]);
    expect(saves[1].body).toEqual({ format: 'dw.recipe/v1', steps: [STEP], visibility_floor: 'private_only' });
    for (const p of puts) expect((p.body as { visibility_floor?: string }).visibility_floor).toBe('private_only');
    await page.screenshot({ path: `e2e/captures/${mode}-guided-floor.png`, fullPage: true });
  });
}
