import { expect, test } from '@playwright/test';

import { stubApi } from './fixtures';

// Train D4 (D4-Q2): the built app carries its build id in the shell; when the served shell names
// another build, the tab says so on its next check and Reload loads the new one. Live, an Edge tab
// ran a bundle older than a privacy fix for days (DW-1 3.1).
for (const mode of ['dark', 'light'] as const) {
  test(`a tab running an older build offers a reload (${mode})`, async ({ page }) => {
    await stubApi(page);
    await page.addInitScript((theme) => {
      window.localStorage.setItem('midataworks-ui-preferences', JSON.stringify({ state: { theme, sidebar: { collapsed: false, mobileOpen: false } }, version: 0 }));
    }, mode);
    let deployed = false;
    let shellFetches = 0;
    await page.route('**/index.html', async (route) => {
      shellFetches += 1;
      const response = await route.fetch();
      const html = await response.text();
      await route.fulfill({ response, body: deployed ? html.replace(/(name="midataworks-build" content=")[^"]+/, '$1a-newer-build') : html });
    });
    await page.clock.install();
    await page.goto('/#/dashboard');
    const running = await page.locator('meta[name="midataworks-build"]').getAttribute('content');
    expect(running).toMatch(/^[0-9a-f]{16}$/);

    // The same build served: nothing to say.
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect.poll(() => shellFetches).toBe(1);
    await expect(page.getByTestId('new-version-banner')).toHaveCount(0);

    // A new build is deployed; the next check (the interval, run early here) finds it.
    deployed = true;
    await page.clock.runFor(5 * 60 * 1000);
    await expect(page.getByTestId('new-version-banner')).toBeVisible();
    await page.screenshot({ path: `e2e/captures/${mode}-new-version.png`, fullPage: true });

    deployed = false;
    await page.getByRole('button', { name: 'Reload' }).click();
    await page.waitForLoadState('load');
    await expect(page.getByTestId('new-version-banner')).toHaveCount(0);
  });
}
