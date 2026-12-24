import { expect, test } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  executeActionFrames,
  mockRestRoutes,
  NYX,
  reachReadySession,
} from '../support/gameHarness';

/** The scene of `reachReadySession`, with every field the server always sends. */
const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: 'Rain rests on the stones.',
  date_started: '2026-12-24T11:00:00Z',
  date_finished: null,
  is_active: true,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  personas: [],
  is_owner: false,
  viewer_can_gm: false,
  viewer_can_name_tag_resonance: false,
  viewer_can_set_level: false,
  running_beat: null,
  privacy_mode: 'public',
  is_ephemeral: false,
  positions: [],
  position_adjacency: [],
  position_nodes: [],
  position_edges: [],
  persona_positions: [],
  active_round: null,
  declared_risk: null,
  clock: null,
  art_url: null,
  level: null,
  beat_level: null,
  has_unseen_presence: false,
};

/** Tehom's own whisper to Nyx, as the server sends it back to him. */
function whisperToNyx(connection: Connection, sceneId: number | null): void {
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
        scene_id: sceneId,
        place_id: null,
        place_name: null,
        receiver_persona_ids: [NYX.persona_id],
        target_persona_ids: [],
      },
    ])
  );
}

/**
 * Review evidence for #5759: Tehom whispered to Nyx in a room with no scene and Nyx has not
 * answered. The row on the left and the composer both name Nyx, and what Tehom sends next goes
 * to her. `player-words.spec.ts` shows the same in a scene, against a live server.
 */
test('an unanswered whisper names the person it was sent to', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { scene: false });
  whisperToNyx(connection, null);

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

/** The same whisper in a scene: the scene page's list names Nyx too, and so does its box. */
test("the scene page's list names the person an unanswered whisper was sent to", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/scenes/1/', (route) => route.fulfill({ json: SCENE }));
  const [connection] = await reachReadySession(page);
  whisperToNyx(connection, 1);

  await page.locator('a[href="/scenes/1"]').first().click();
  const row = page
    .getByRole('navigation', { name: 'Thread sidebar' })
    .getByRole('button', { name: /^Whisper: / });
  await row.click();
  await expect(row).toHaveText(`Whisper: ${NYX.name}`);
  await page.locator('.play-composer-safe').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('unanswered-whisper-scene-page.png') });
  await expect(page.getByText(`Whisper \u2192 ${NYX.name}`, { exact: true })).toBeVisible();
});
