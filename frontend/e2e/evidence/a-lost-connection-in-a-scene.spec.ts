import { expect, test } from '@playwright/test';

import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence: a player in a scene loses the connection for longer than the page tries by
 * itself. The page used to show nothing but a red dot at the top. Now it says so above the
 * scene, offers Reconnect, and tries again by itself when the network comes back.
 */
test('a scene says the connection is lost and offers a way back', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.clock.install();
  await mockRestRoutes(page);
  const connections = await reachReadySession(page);
  pushForeignPose(connections[0], { content: 'warms her hands at the brazier.' });
  await page.getByRole('textbox').last().fill('Tehom draws a slow breath and');

  // The first loss and the six tries after it.
  for (let lost = 1; lost <= 7; lost += 1) {
    await expect.poll(() => connections.length).toBe(lost);
    await connections[lost - 1].route.close({ code: 1001 });
    await page.clock.runFor(31_000);
  }
  await expect(page.getByText('Connection lost.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reconnect' })).toBeVisible();
  await expect(page.getByRole('textbox').last()).toHaveValue('Tehom draws a slow breath and');
  await page.screenshot({ path: testInfo.outputPath('01-connection-lost-in-a-scene.png') });

  // Nothing more is tried until the network is back, and then at once.
  await page.clock.runFor(120_000);
  expect(connections).toHaveLength(7);
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await expect.poll(() => connections.length).toBe(8);
});
