import { expect, test } from '@playwright/test';

/**
 * Review evidence, and Regression for a roster page whose black text stood on a dark gradient
 * in the light theme when no background picture was set. Both themes, with no picture.
 */
for (const theme of ['light', 'dark'] as const) {
  test(`the roster without a background picture, ${theme} theme`, async ({ page }, testInfo) => {
    await page.emulateMedia({ colorScheme: theme });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname === '/api/roster/rosters/') {
        await route.fulfill({ json: [{ id: 1, name: 'Available', description: '' }] });
      } else if (pathname === '/api/backgrounds/') {
        await route.fulfill({ json: [] });
      } else if (pathname === '/api/roster/entries/') {
        await route.fulfill({ json: { count: 0, next: null, previous: null, results: [] } });
      } else {
        await route.fulfill({ status: 404, json: { detail: 'Not provided by this fixture.' } });
      }
    });
    await page.goto('/roster');

    await expect(page.getByRole('heading', { name: 'Roster' })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`roster-${theme}.png`) });
    await expect(page.locator('html')).toHaveClass(new RegExp(theme));
  });
}
