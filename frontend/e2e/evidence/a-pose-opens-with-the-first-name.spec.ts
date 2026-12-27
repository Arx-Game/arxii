import { expect, test } from '@playwright/test';
import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

// Review evidence for #5994: a pose that opens with the first name reads as it was typed, and
// that name opens the same menu as a full name does.
test('the first name that opens a pose has the menu of the name', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  const persona = { id: 12, name: 'Corvin Swale' };
  for (const [id, line] of [
    [903, 'Corvin turns a coin over.'],
    [904, 'Corvin Swale puts the coin away.'],
  ] as const) {
    pushForeignPose(connection, { id, persona, content: line, line });
  }
  await expect(page.getByRole('button', { name: 'Corvin Swale', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Corvin', exact: true }).click();
  await expect(page.getByRole('menuitem', { name: 'Look' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('first-name-menu.png') });
});
