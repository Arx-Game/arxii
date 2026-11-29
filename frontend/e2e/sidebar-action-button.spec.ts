import { test, expect } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from './support/gameHarness';

// A scene's floating action button is fixed to the window's lower right corner, over the
// foot of the sidebar. Scrolled to its end, the sidebar must show its last controls above
// the button; before this rule the button stayed on the Actions grid at every scroll
// position. REST and the socket are fixtures; the layout is the real one.

test('the sidebar scrolls its last controls clear of the floating action button', async ({
  page,
}) => {
  // Short enough that the fixture room overflows the sidebar.
  await page.setViewportSize({ width: 1280, height: 560 });
  await mockRestRoutes(page);
  await reachReadySession(page);

  const sidebar = page.getByTestId('play-sidebar-scroll');
  const button = page.locator('div.fixed.bottom-6.right-6 button');
  await expect(button).toBeVisible();
  const overflows = await sidebar.evaluate((el) => el.scrollHeight > el.clientHeight);
  expect(overflows).toBe(true);

  await sidebar.evaluate((el) => el.scrollTo({ top: el.scrollHeight }));
  const last = await sidebar.getByTestId('actions-fold').boundingBox();
  const over = await button.boundingBox();
  expect(last!.y + last!.height).toBeLessThanOrEqual(over!.y);
});
