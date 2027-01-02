import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/** Picture for #6239: the Create Mission page no longer offers reward rules with no payout. */
test('the Create Mission page has no reward rule to pick', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await mockRestRoutes(page, { staff: true });
  await page.goto('/staff/missions/new');
  await expect(page.locator('#field-visibility')).toBeVisible();
  await expect(page.getByText('Reward rule')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('create-mission.png'), fullPage: true });
});
