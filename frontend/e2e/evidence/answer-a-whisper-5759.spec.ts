import { expect, test } from '@playwright/test';
import {
  CHARACTER,
  executeActionFrames,
  mockRestRoutes,
  NYX,
  reachReadySession,
} from '../support/gameHarness';

/**
 * Review evidence for #5759: Tehom whispered to Nyx in a room with no scene and Nyx has not
 * answered. The row on the left and the composer both name Nyx, and what Tehom sends next goes
 * to her. `player-words.spec.ts` shows the same in a scene, against a live server.
 */
test('an unanswered whisper names the person it was sent to', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { scene: false });
  connection.route.send(
    JSON.stringify([
      'interaction',
      [],
      {
        id: 903,
        persona: { id: CHARACTER.active_persona_id, name: CHARACTER.name, thumbnail_url: '' },
        content: 'Meet me by the east gate.',
        line: 'Tehom whispers, "Meet me by the east gate."',
        mode: 'whisper',
        timestamp: new Date().toISOString(),
        scene_id: null,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [NYX.persona_id],
        target_persona_ids: [],
      },
    ])
  );

  await page.getByTestId('rail-row').filter({ hasText: NYX.name }).click();
  await page.locator('.play-composer-safe textarea').fill('After the bell.');
  await page.screenshot({ path: testInfo.outputPath('unanswered-whisper.png') });
  await page.locator('.play-composer-safe textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([
      expect.objectContaining({ text: 'After the bell.', target_persona_id: NYX.persona_id }),
    ]);
});
