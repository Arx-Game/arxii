import { expect, test } from '@playwright/test';
import {
  CHARACTER,
  type Connection,
  executeActionFrames,
  mockRestRoutes,
  NYX,
  pushLine,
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
  pushLine(connection, {
    id: 903,
    persona: { id: CHARACTER.active_persona_id, name: CHARACTER.name, thumbnail_url: '' },
    content: 'Meet me by the east gate.',
    line: 'Tehom whispers, "Meet me by the east gate."',
    mode: 'whisper',
    scene_id: sceneId,
    receiver_persona_ids: [NYX.persona_id],
  });
}

/**
 * Review evidence for #5759: Tehom whispered to Nyx in a room with no scene and Nyx has not
 * answered. The row on the left and the composer both name Nyx, and what Tehom sends next goes
 * to her.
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
  // Both the mode button and the empty box say who hears it.
  await expect(page.getByText(`Whisper to ${NYX.name}`, { exact: true })).toHaveCount(2);
});

/**
 * Two people in the room wear the same mask. A room row describes the mask, and a live line
 * carries the mask's own name, as the server sends both. The answer goes to the one who wrote.
 */
test('a whisper from behind a mask is answered to the one who wrote it', async ({
  page,
}, testInfo) => {
  const WRITER = 62;
  const masked = (persona_id: number) => ({
    ...NYX,
    persona_id,
    name: 'a man wearing a stag mask',
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, {
    scene: false,
    characters: [masked(61), masked(WRITER)],
  });
  pushLine(connection, {
    id: 904,
    persona: { id: WRITER, name: 'Stag Mask', thumbnail_url: '' },
    content: 'You did not see me here.',
    line: 'Stag Mask whispers, "You did not see me here."',
    mode: 'whisper',
    scene_id: null,
    receiver_persona_ids: [CHARACTER.active_persona_id],
  });

  await page.getByTestId('rail-row').filter({ hasText: 'whisper' }).click();
  await page.locator('.play-composer-safe textarea').fill('See whom?');
  await page.screenshot({ path: testInfo.outputPath('masked-whisper.png') });
  await page.locator('.play-composer-safe textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([expect.objectContaining({ text: 'See whom?', target_persona_id: WRITER })]);
});

/** A pose addressed to Tehom from behind a mask is answered: the box does not refuse the mask. */
test('a pose from behind a mask is answered to the one who wrote it', async ({
  page,
}, testInfo) => {
  const WRITER = 62;
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, {
    scene: false,
    characters: [{ ...NYX, persona_id: WRITER, name: 'a man wearing a stag mask' }],
  });
  pushLine(connection, {
    id: 905,
    persona: { id: WRITER, name: 'Stag Mask', thumbnail_url: '' },
    content: 'bows to Tehom.',
    line: 'Stag Mask bows to Tehom.',
    mode: 'pose',
    scene_id: null,
    target_persona_ids: [CHARACTER.active_persona_id],
  });

  await page.getByTestId('rail-row').filter({ hasText: 'Stag Mask' }).click();
  await page.locator('.play-composer-safe textarea').fill('bows back.');
  await page.screenshot({ path: testInfo.outputPath('masked-pose.png') });
  await expect(page.getByTestId('tag-refusal')).toHaveCount(0);
  await page.locator('.play-composer-safe textarea').press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'pose'))
    .toEqual([expect.objectContaining({ text: 'bows back.', target_names: ['Stag Mask'] })]);
});

/** Review evidence for #6054: the mode menu asks who hears the whisper, and it goes to her only. */
test('a whisper begun from the mode menu names who hears it', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page);
  const box = page.locator('.play-composer-safe textarea');

  await page.getByRole('button', { name: 'Pose', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Whisper' }).press('ArrowRight');
  const nyx = page.getByRole('menuitem', { name: NYX.name, exact: true });
  await expect(nyx).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath('whisper-menu-lists-people.png'),
    animations: 'disabled',
  });
  await nyx.click();
  await box.fill('Meet me by the east gate.');
  await expect(page.getByRole('button', { name: `Whisper to ${NYX.name}` })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('whisper-names-its-reader.png') });
  await box.press('Enter');

  await expect
    .poll(() => executeActionFrames(connection, 'whisper'))
    .toEqual([
      expect.objectContaining({
        text: 'Meet me by the east gate.',
        target_persona_id: NYX.persona_id,
      }),
    ]);
  expect(executeActionFrames(connection, 'pose')).toEqual([]);
});
