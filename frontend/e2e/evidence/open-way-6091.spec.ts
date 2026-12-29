import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/** #6091: the Atlas's exit form offers an open way. The API is answered by fixtures. */
const EXIT = { id: 9, name: 'east', to_room_id: 3, is_open: false, aliases: ['e'], one_way: false };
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
  test(`an exit's kinds, ${colorScheme}`, async ({ page }, info) => {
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
            exits: [{ ...EXIT, kind: 'open_way' }],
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
    const kind = page.getByTestId('exit-editor-kind');
    await expect(kind).toHaveText('Open way');
    await expect(page.getByTestId('exit-editor-open')).toHaveCount(0);
    await kind.click();
    await expect(page.getByRole('option')).toHaveText(['Open way', 'Door', 'Window']);
    await page.screenshot({ path: info.outputPath(`exit-kinds-${colorScheme}.png`) });

    const opens = page.getByTestId('exit-editor-open');
    await page.getByRole('option', { name: 'Window' }).click();
    await expect(opens).toBeChecked();
    await page.screenshot({ path: info.outputPath(`window-${colorScheme}.png`) });
    await kind.click();
    await page.getByRole('option', { name: 'Door' }).click();
    await expect(opens).toHaveCount(0);
    await page.screenshot({ path: info.outputPath(`door-${colorScheme}.png`) });
  });
}
