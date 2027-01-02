import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** #6300: the Search button and its answer, and the staff field that makes an exit secret. */
const EXIT = {
  id: 9,
  name: 'east',
  to_room_id: 3,
  is_open: false,
  search_level: null,
  aliases: ['e'],
  one_way: false,
};
const ROOM = {
  id: 2,
  name: 'The Square',
  description: '',
  is_public: true,
  is_social_hub: false,
  is_outdoor: true,
  enclosure: 'open_air',
  size_name: null,
  grid_x: null,
  grid_y: null,
  floor: 0,
  fixture_key: 'the-square',
  origin: 'authored',
  exported_at: null,
  published_at: null,
  needs_prose: false,
  art_url: null,
  stats: [],
  area_id: null,
  size_units: null,
  default_blueprint: null,
  places: [],
  feature: null,
  functionaries: [],
  ambient_counts: { lines: 0, emits: 0 },
  travel_hub: null,
  starting_bindings: [],
  occupant_count: 0,
  clues: [],
  clue_triggers: [],
  portal_anchors: [],
  desc_variants: [],
};
const CATALOGS = Object.fromEntries(
  (
    'species resonances distinctions fame_tiers realms climates societies permit_options ' +
    'feature_kinds npc_roles blueprints size_tiers starting_areas beginnings'
  )
    .split(' ')
    .map((name) => [name, []])
);

for (const colorScheme of ['light', 'dark'] as const) {
  test(`a search finds a secret exit, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await mockRestRoutes(page);
    const [connection] = await reachReadySession(page);
    await page.screenshot({ path: info.outputPath(`before-the-search-${colorScheme}.png`) });
    await page.getByRole('button', { name: 'Search the room' }).click();
    await expect.poll(() => connection.sent.some((raw) => raw.includes('"search"'))).toBe(true);
    connection.route.send(JSON.stringify(['text', ['You find a secret exit:\n  down'], {}]));
    await expect(page.getByText('You find a secret exit:')).toBeVisible();
    await page.screenshot({ path: info.outputPath(`after-the-search-${colorScheme}.png`) });
  });

  test(`staff make an exit secret, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/world-builder/areas/**', async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/areas/')) {
        await route.fulfill({ json: { count: 0, next: null, previous: null, results: [] } });
      } else if (path.endsWith('/grants/')) {
        await route.fulfill({ json: { is_staff: true, grants: [] } });
      } else if (path.endsWith('/unfiled-rooms/')) {
        await route.fulfill({
          json: [{ ...ROOM, area_name: null }],
        });
      } else if (path.endsWith('/room-detail/')) {
        await route.fulfill({
          json: {
            id: ROOM.id,
            room: ROOM,
            catalogs: CATALOGS,
            breadcrumb: [],
            exits: [{ ...EXIT, kind: 'door' }],
            comfort: { level: 0, points: 0, amenity: 0, axes: [] },
            ambient_lines: [],
            ambient_emits: [],
            resonances: [],
            dominant_affinity: null,
          },
        });
      } else {
        await route.fulfill({ json: [] });
      }
    });
    await page.goto('/staff/world-builder');
    await page.getByTestId('index-unfiled-room').click();
    await page.getByTestId(`exit-chip-${EXIT.id}`).click();
    const level = page.getByLabel('Search level');
    await expect(level).toHaveValue('');
    await page.screenshot({ path: info.outputPath(`not-secret-${colorScheme}.png`) });
    await level.fill('4');
    await page.screenshot({ path: info.outputPath(`secret-${colorScheme}.png`) });
  });
}
