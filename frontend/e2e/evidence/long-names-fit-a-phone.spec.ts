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
