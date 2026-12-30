import { expect, test } from '@playwright/test';

import { mockRestRoutes, NYX, reachReadySession, type Connection } from '../support/gameHarness';

/** What the server says to the room: this scene, public or private, run by this character. */
function sendRoom(connection: Connection, privacyMode: 'public' | 'private'): void {
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: { dbref: '#2', name: 'Bedroom', description: 'A bedroom.', is_public: false },
        characters: [NYX],
        objects: [],
        exits: [],
        scene: {
          id: 1,
          name: 'Evening in the bedroom',
          description: '',
          has_unseen_observer: false,
          viewer_can_gm: true,
          privacy_mode: privacyMode,
        },
      },
    ])
  );
}

/**
 * Review evidence (#6124): the room panel says whether the scene is public or private, and the
 * scene's GM can change it. Going public asks first, because earlier poses are included.
 */
test('the GM of a private scene makes it public', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  sendRoom(connection, 'private');
  await expect(page.getByText('Private', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('01-a-private-scene.png') });

  await page.getByRole('button', { name: 'Make public' }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('02-going-public-asks-first.png') });
  await dialog.getByRole('button', { name: 'Make public' }).click();

  sendRoom(connection, 'public');
  await expect(page.getByText('Public', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Make private' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('03-now-public.png') });
});
