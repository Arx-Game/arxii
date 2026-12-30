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

  const dialog = page.getByRole('alertdialog');
  await page.getByRole('button', { name: 'Make public' }).click();
  await dialog.getByRole('button', { name: 'Keep private' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText('Private', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Make public' }).click();
  await expect(dialog).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('02-going-public-asks-first.png') });
  await dialog.getByRole('button', { name: 'Make public' }).click();

  sendRoom(connection, 'public');
  await expect(page.getByText('Public', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Make private' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('03-now-public.png') });
});

const empty = { count: 0, next: null, previous: null, results: [] };

// What the page of a running scene reads.
const SCENE_PAGE: Record<string, unknown> = {
  'magic/soul-tether/stage-advance/pending/**': empty,
  'magic/entry-flourish/pending/**': empty,
  'magic/anima-ritual-endorsements/**': empty,
  'reaction-windows/pending/**': empty,
  'precapture-consent-requests/**': [],
  'roster/tenures/mine/**': [],
  'scenes/1/highlight-reel/': { featured: null, index: [] },
  'places/**': empty,
};

test('the page of a scene says that it is private', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  for (const [path, json] of Object.entries({
    ...SCENE_PAGE,
    'scenes/1/': {
      id: 1,
      name: 'Evening in the bedroom',
      description: '',
      date_started: '2026-12-30T17:00:00Z',
      date_finished: null,
      is_active: true,
      location: { id: 2, name: 'Bedroom' },
      participants: [],
      personas: [],
      positions: [],
      position_adjacency: [],
      position_nodes: [],
      position_edges: [],
      persona_positions: [],
      active_round: null,
      privacy_mode: 'private',
    },
  })) {
    await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  }
  await page.goto('/scenes/1');
  await expect(page.getByText('Private', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('04-the-scene-page.png') });
});
