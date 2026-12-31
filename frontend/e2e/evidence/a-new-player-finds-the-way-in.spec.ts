import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';
import { makeInteraction } from '../../src/test/utils/interactionFixtures';
import { BEGINNING, CRADLE, DRAFT_ID, mockCg } from './fixtures/cgLineage';

/**
 * A new player's first evening, on the built site: the button that enters the world, the line
 * a page says when the player is not in it, an item from a GM in an open Items panel, and the
 * note on a character that was sent back. Each on a desktop and on a phone.
 */
const SIZES = [
  { name: 'desktop', width: 1280, height: 800 },
  { name: 'phone', width: 390, height: 844 },
];

async function shot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
}

const empty = { count: 0, next: null, previous: null, results: [] };

const carried = (id: number, name: string) => ({
  id,
  display_name: name,
  display_image_url: null,
  game_object_id: id * 10,
  quality_tier: null,
  quantity: 1,
  charges: 0,
  is_open: false,
  template: { id, name, is_container: false },
});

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
  'scenes/1/': {
    id: 1,
    name: 'Evening in the courtyard',
    description: '',
    date_started: '2026-12-27T17:00:00Z',
    date_finished: null,
    is_active: true,
    location: { id: 2, name: 'Quiet courtyard' },
    participants: [],
    is_owner: false,
    viewer_can_gm: false,
    viewer_can_name_tag_resonance: false,
    viewer_can_set_level: false,
    running_beat: null,
    privacy_mode: 'public',
    is_ephemeral: false,
    personas: [],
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
  },
};

for (const size of SIZES) {
  test.describe(size.name, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test('a button enters the world as the only character', async ({ page }, info) => {
      await mockRestRoutes(page);
      // Nothing chosen yet: the page a player reaches with no character in the world.
      await page.route('**/api/user/', (route) =>
        route.fulfill({
          json: {
            id: 1,
            username: 'test-player',
            display_name: 'Test player',
            email: '',
            email_verified: true,
            last_login: null,
            can_create_characters: false,
            is_staff: false,
            is_gm: false,
            available_characters: [],
            pending_applications: [],
            selected_entry_id: null,
            selected_entry: null,
          },
        })
      );
      let connections = 0;
      await page.routeWebSocket('**', () => {
        connections += 1;
      });
      await page.goto('/game');
      const enter = page.getByRole('button', { name: `Enter the world as ${CHARACTER.name}` });
      await expect(enter).toBeVisible();
      await shot(page, info, `enter-${size.name}`);
      await enter.click();
      await expect.poll(() => connections).toBe(1);
      await expect(enter).toBeHidden();
    });

    test('Wear after a reload says to enter the world first', async ({ page }, info) => {
      await mockRestRoutes(page, {
        availableCharacters: [{ ...CHARACTER, roster_entry_id: CHARACTER.id }],
      });
      await page.route('**/api/items/outfits/**', (route) =>
        route.fulfill({
          json: {
            ...empty,
            count: 1,
            results: [
              {
                id: 1,
                name: 'Travel clothes',
                description: '',
                character_sheet: CHARACTER.character_id,
                wardrobe: 2,
                slots: [],
              },
            ],
          },
        })
      );
      await page.route('**/api/items/inventory/**', (route) => route.fulfill({ json: empty }));
      await page.route('**/api/items/equipped-items/**', (route) => route.fulfill({ json: empty }));
      await page.goto('/wardrobe');
      await page.getByRole('button', { name: 'Wear', exact: true }).click();
      await expect(page.getByText('You must enter or return to the world first.')).toBeVisible();
      await shot(page, info, `wear-${size.name}`);
    });

    // An emit goes out as a typed line, and has no answer to wait for as a say has.
    test('a line emitted on a reloaded scene page is kept', async ({ page }, info) => {
      await mockRestRoutes(page);
      for (const [path, json] of Object.entries(SCENE_PAGE)) {
        await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
      }
      await page.goto('/scenes/1');
      await page.getByRole('button', { name: 'Pose', exact: true }).click();
      await page.getByRole('menuitem', { name: 'Emit' }).click();
      const line = page.locator('.play-composer-safe textarea');
      await line.fill('Rain falls on the stones.');
      await line.press('Enter');
      await expect(
        page.getByText('You must enter or return to the world first.', { exact: true })
      ).toBeVisible();
      await expect(line).toHaveValue('Rain falls on the stones.');
      await expect(line).toBeEnabled();
      await shot(page, info, `emit-${size.name}`);
    });

    test('a line said on a reloaded scene page is kept', async ({ page }, info) => {
      await mockRestRoutes(page);
      for (const [path, json] of Object.entries(SCENE_PAGE)) {
        await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
      }
      await page.goto('/scenes/1');
      await page.getByRole('button', { name: 'Pose', exact: true }).click();
      await page.getByRole('menuitem', { name: 'Say' }).click();
      const line = page.locator('.play-composer-safe textarea');
      await line.fill('Is there wine left?');
      await line.press('Enter');
      await expect(
        page.getByText('You must enter or return to the world first.', { exact: true })
      ).toBeVisible();
      await expect(
        page.getByText('Not sent. You must enter or return to the world first.')
      ).toBeVisible();
      await expect(line).toHaveValue('Is there wine left?');
      await expect(line).toBeEnabled();
      await shot(page, info, `say-${size.name}`);
    });

    test('a scene reads in order and shows a new pose and an open speaker line', async ({
      page,
    }, info) => {
      const pose = (id: number, name: string, content: string) => ({
        ...makeInteraction({ id, content, timestamp: `2026-12-27T17:0${id}:00Z` }),
        persona: { id: id === 1 ? 99 : CHARACTER.persona_id, name },
      });
      // Newest first, as the server sends them.
      const poses = [pose(2, CHARACTER.name, 'sits down.'), pose(1, 'Nyx', 'opens the door.')];
      const line = { id: 1, room: 2, scene: 1, is_active: true, opened_by: 7, entries: [] };
      let lineIsOpen = false;
      await mockRestRoutes(page);
      for (const [path, json] of Object.entries(SCENE_PAGE)) {
        await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
      }
      await page.route('**/api/interactions/?*', (route) =>
        route.fulfill({
          json: { results: route.request().url().includes('mode=action') ? [] : poses, next: null },
        })
      );
      await page.route('**/api/interactions/submit-pose/', (route) => {
        const { content } = route.request().postDataJSON() as { content: string };
        poses.unshift(pose(3, CHARACTER.name, content));
        return route.fulfill({ status: 201, json: { id: 3 } });
      });
      await page.route('**/api/speaker-queues/**', (route) => {
        if (route.request().method() === 'POST') lineIsOpen = true;
        return route.fulfill({ json: lineIsOpen ? [line] : [] });
      });
      await page.goto('/scenes/1');
      await page.getByRole('button', { name: 'Open Speaker Line' }).click();
      await expect(page.getByRole('button', { name: 'Join', exact: true })).toBeVisible();

      const box = page.locator('.play-composer-safe textarea');
      await box.fill('pours the wine.');
      await box.press('Enter');
      const newest = page.getByText('pours the wine.');
      await expect(newest).toBeVisible();
      const top = async (text: string) => (await page.getByText(text).boundingBox())!.y;
      expect(await top('opens the door.')).toBeLessThan(await top('sits down.'));
      expect(await top('sits down.')).toBeLessThan(await top('pours the wine.'));
      await newest.scrollIntoViewIfNeeded();
      await shot(page, info, `scene-page-${size.name}`);
    });

    test('a long running scene keeps its newest pose above the composer', async ({
      page,
    }, info) => {
      const poses = Array.from({ length: 40 }, (_, i) => ({
        ...makeInteraction({
          id: 40 - i,
          content: `Line ${40 - i} of the evening.`,
          timestamp: `2026-12-27T17:${String(40 - i).padStart(2, '0')}:00Z`,
        }),
      }));
      let running = true;
      await mockRestRoutes(page);
      for (const [path, json] of Object.entries(SCENE_PAGE)) {
        await page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
      }
      await page.route('**/api/scenes/1/', (route) =>
        route.fulfill({ json: { ...SCENE_PAGE['scenes/1/'], is_active: running } })
      );
      await page.route('**/api/interactions/?*', (route) =>
        route.fulfill({
          json: { results: route.request().url().includes('mode=action') ? [] : poses, next: null },
        })
      );
      const first = page.getByText('Line 1 of the evening.', { exact: true });
      const newest = page.getByText('Line 40 of the evening.', { exact: true });
      const composer = page.locator('.play-composer-safe textarea');
      await page.goto('/scenes/1');
      await composer.scrollIntoViewIfNeeded();
      await expect(newest).toBeInViewport();
      await expect(first).not.toBeInViewport();
      await shot(page, info, `long-running-scene-${size.name}`);

      // A finished scene is read from its first pose.
      running = false;
      await page.reload();
      await expect(first).toBeInViewport();
      await expect(newest).not.toBeInViewport();
    });

    test('an open Items panel shows what a GM gave', async ({ page }, info) => {
      const lantern = carried(4, 'Old Lantern');
      let items: object[] = [lantern];
      await mockRestRoutes(page);
      await page.route('**/api/items/inventory/**', (route) =>
        route.fulfill({ json: { ...empty, count: items.length, results: items } })
      );
      await page.route('**/api/items/equipped-items/**', (route) => route.fulfill({ json: empty }));
      // The harness signs in on a wide window.
      await page.setViewportSize({ width: 1280, height: 800 });
      const [connection] = await reachReadySession(page, { scene: false });
      await page.setViewportSize({ width: size.width, height: size.height });
      // On a phone the sidebar is a pane of its own.
      if (size.name === 'phone')
        await page.getByRole('button', { name: 'Sidebar', exact: true }).click();
      await page.getByRole('button', { name: 'Items', exact: true }).click();
      const row = (name: string) => page.getByText(name, { exact: true }).filter({ visible: true });
      // The panel has read what she carries. Until then it looks empty too.
      await expect(row('Old Lantern')).toBeVisible();

      items = [lantern, carried(5, 'Silver Ring')];
      connection.route.send(
        JSON.stringify([
          'text',
          ['You have a new item: Silver Ring.'],
          { type: 'narrative', category: 'system', inventory_changed: true },
        ])
      );
      await expect(row('Silver Ring')).toBeVisible();
      await shot(page, info, `items-${size.name}`);
      if (size.name === 'phone') {
        await page.getByRole('button', { name: 'Story', exact: true }).click();
        await expect(page.getByText('You have a new item: Silver Ring.')).toBeVisible();
        await shot(page, info, 'item-line-phone');
      }
    });

    test('the staff note comes first on a character that was sent back', async ({ page }, info) => {
      await mockCg(page, CRADLE);
      await page.route(`**/api/character-creation/drafts/${DRAFT_ID}/application/`, (route) =>
        route.fulfill({
          json: {
            id: 1,
            status: 'revisions_requested',
            player_name: 'Test player',
            reviewed_at: '2026-12-27T17:00:01Z',
            submission_notes: '',
            expires_at: null,
            comments: [
              {
                id: 1,
                author: 99,
                author_name: 'Keeper',
                text: `Please say more about your ${BEGINNING.name} childhood.`,
                comment_type: 'message',
                created_at: '2026-12-27T17:00:00Z',
              },
              // She sent it in again, and then took it back to edit some more.
              {
                id: 2,
                author: null,
                author_name: null,
                text: 'Application resubmitted for review.',
                comment_type: 'status_change',
                created_at: '2026-12-27T18:00:00Z',
              },
              {
                id: 3,
                author: null,
                author_name: null,
                text: 'Player resumed editing.',
                comment_type: 'status_change',
                created_at: '2026-12-27T18:05:00Z',
              },
            ],
          },
        })
      );
      await page.goto('/characters/create');
      const note = page.getByRole('region', { name: 'Staff note' });
      await expect(note).toBeInViewport();
      const heading = page.locator('.interview h1').first();
      await expect(heading).toBeVisible();
      expect((await note.boundingBox())!.y).toBeLessThan((await heading.boundingBox())!.y);
      await shot(page, info, `sent-back-${size.name}`);
    });
  });
}
