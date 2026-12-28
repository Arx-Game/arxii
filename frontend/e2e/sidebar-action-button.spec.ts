import { test, expect } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from './support/gameHarness';

// A scene's action button has a row of its own under the composer on the game page (#5997).
// Floating, it covered the foot of the sidebar. REST and the socket are fixtures; the layout is
// the real one.

test('the action button lies beside the sidebar, never over it', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 560 });
  await mockRestRoutes(page);
  await reachReadySession(page);

  const button = page.locator('.play-action-fab button');
  await expect(button).toBeVisible();
  const sidebar = await page.getByTestId('play-sidebar-scroll').boundingBox();
  const over = await button.boundingBox();
  expect(over!.x + over!.width).toBeLessThanOrEqual(sidebar!.x);
});
