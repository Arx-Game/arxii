import { expect, test } from '@playwright/test';

import {
  executeActionFrames,
  mockRestRoutes,
  NYX,
  pushForeignPose,
  reachReadySession,
  type Connection,
} from '../support/gameHarness';

/** What the server says to a new connection: the same room and scene, and this character. */
function enterAgain(connection: Connection): void {
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
        characters: [NYX],
        objects: [],
        exits: [],
        scene: {
          id: 1,
          name: 'Evening in the courtyard',
          description: '',
          has_unseen_observer: false,
        },
      },
    ])
  );
  connection.route.send(
    JSON.stringify([
      'puppet_changed',
      [],
      { session_id: 163, character_id: 18, character_name: 'Tehom' },
    ])
  );
}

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

  // The first loss and the six tries after it, each after the page's own wait. No try stays
  // open for longer, as none would without a network.
  const waits = [1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 0];
  for (const [lost, wait] of waits.entries()) {
    await expect.poll(() => connections.length).toBe(lost + 1);
    await connections[lost].route.close({ code: 1001 });
    await page.clock.runFor(wait + 500);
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

  // The server answers the new connection, and the page is ready again.
  enterAgain(connections[7]);
  await expect(page.getByText('In world', { exact: true })).toBeVisible();
  await expect(page.getByText('Connection lost.', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('textbox').last()).toHaveValue('Tehom draws a slow breath and');
  await page.screenshot({ path: testInfo.outputPath('02-back-after-the-network-returns.png') });
});

/**
 * Review evidence: a line sent while the server restarts is dropped and never answered. The
 * page used to say "Sending…" until it was reloaded. Now it connects again after 15 seconds,
 * keeps the text and offers Check status and Retry.
 */
test('a line that is never answered is kept and can be sent once more', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.clock.install();
  await mockRestRoutes(page);
  const connections = await reachReadySession(page);
  await page.getByRole('button', { name: 'Pose', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Say' }).click();
  const editor = page.getByRole('textbox').last();
  await editor.fill('Is there wine left?');
  await editor.press('Enter');
  await expect.poll(() => executeActionFrames(connections[0], 'say').length).toBe(1);
  const requestId = executeActionFrames(connections[0], 'say')[0].client_request_id;
  await expect(page.getByTestId('send-pending-banner')).toBeVisible();

  // Nothing answers. The page waits 15 seconds, then connects again by itself.
  await page.clock.runFor(14_000);
  expect(connections).toHaveLength(1);
  await page.clock.runFor(2_000);
  await expect.poll(() => connections.length).toBe(2);
  enterAgain(connections[1]);

  const banner = page.getByTestId('send-unknown-banner');
  await expect(banner.getByRole('button', { name: 'Check status' })).toBeVisible();
  await expect(banner.getByRole('button', { name: 'Retry' })).toBeVisible();
  await expect(editor).toHaveValue('Is there wine left?');
  await page.screenshot({ path: testInfo.outputPath('03-a-line-that-was-never-answered.png') });

  await banner.getByRole('button', { name: 'Retry' }).click();
  await expect.poll(() => executeActionFrames(connections[1], 'say').length).toBe(1);
  expect(executeActionFrames(connections[1], 'say')[0].client_request_id).toBe(requestId);
  connections[1].route.send(
    JSON.stringify([
      'action_result',
      [],
      { success: true, message: null, data: null, client_request_id: requestId },
    ])
  );
  await expect(editor).toHaveValue('');
  await page.clock.runFor(20_000);
  expect(executeActionFrames(connections[1], 'say')).toHaveLength(1);
  expect(connections).toHaveLength(2);
});
