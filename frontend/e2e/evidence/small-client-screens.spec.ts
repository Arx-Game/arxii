import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence, and Regression for a "Here" panel wider than a phone: a long exit name
 * could not wrap, so the whole panel grew past the screen and was cut off at the right.
 */
test('a long exit name stays inside the Here panel on a phone', async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  // The shared harness waits for the words "In world", which a phone does not show, so the
  // player enters on a wide screen and the page is made phone-sized before anything is checked.
  const connections = await reachReadySession(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
  const exit = 'the long covered gallery toward the merchants quarter and the docks';
  connections[0].route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
        characters: [],
        objects: [],
        exits: [{ dbref: '#8', name: exit, thumbnail_url: null, commands: [] }],
        scene: null,
      },
    ])
  );
  await expect(page.getByRole('button', { name: exit })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('here-on-a-phone.png') });

  const pane = page.locator('.play-sidebar-pane');
  const widths = await pane.evaluate((element) => [element.scrollWidth, element.clientWidth]);
  expect(widths[0]).toBeLessThanOrEqual(widths[1]);
});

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
