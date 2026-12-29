import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';
import { PIROPA_HOUSE_ID, REALM, buildPiropaDocument } from './fixtures/inferna';

/**
 * Pictures for #6002: the Atlas on one map of a whole city, and a house's two colors on its
 * Almanach page. The API is answered by fixtures; `atlas-city-map-live-6002.spec.ts` is the
 * same page against a real server.
 */
const CITY = 1;
const WEST = 3;

const mapArea = (
  id: number,
  name: string,
  level: number,
  parent_id: number | null,
  owner = ''
) => ({
  id,
  name,
  level,
  parent_id,
  map_color: '',
  owner_color: owner,
});
const AREAS = [
  mapArea(CITY, 'Harbor City', 40, null),
  mapArea(2, 'Old Town', 30, CITY, '#7a1f35'),
  mapArea(WEST, 'West Side', 20, 2, '#7a1f35'),
  mapArea(4, 'East Side', 20, 2, '#7a1f35'),
  mapArea(5, 'The Quays', 20, CITY),
];

// Three neighborhoods side by side, four rooms high, with the square at 1,2 left open.
const ROOMS = Array.from({ length: 36 }, (_, n) => ({ x: n % 9, y: Math.floor(n / 9) }))
  .filter(({ x, y }) => !(x === 1 && y === 2))
  .map(({ x, y }) => ({
    id: 100 + y * 9 + x,
    name: `${['Mill', 'Rope', 'Tanner', 'Lamp', 'Bell', 'Salt', 'Anchor', 'Gull', 'Net'][x]} ${['Lane', 'Street', 'Row', 'Walk'][y]}`,
    area_id: [WEST, 4, 5][Math.floor(x / 3)],
    x,
    y,
    floor: 0,
    published: !(x === 2 && y === 3),
    leads_off: [],
  }));
const EXITS = ROOMS.flatMap((from) =>
  [
    ['north', 0, 1],
    ['south', 0, -1],
    ['east', 1, 0],
    ['west', -1, 0],
  ].flatMap(([name, dx, dy], side) => {
    const to = ROOMS.find((r) => r.x === from.x + Number(dx) && r.y === from.y + Number(dy));
    return to
      ? [{ id: from.id * 10 + side, name: String(name), from_room_id: from.id, to_room_id: to.id }]
      : [];
  })
);
/** A room inside Rope Street, with no square of its own (#6095). */
const COURT = {
  ...ROOMS[0],
  id: 90,
  name: 'Fountain Court',
  x: null,
  y: null,
  published: false,
  inside_id: 110,
};
const CITY_MAP = {
  areas: AREAS,
  // The other has no square yet either, and nothing leads to it.
  rooms: [...ROOMS, COURT, { ...COURT, id: 91, name: 'Lost Court', inside_id: null }],
  exits: EXITS,
  doors: [{ room_id: 110, area_id: 50, name: 'Rope Hall' }],
  loose_buildings: [],
};

/** An area as the world-builder list and its manager page send it. */
function builderArea(id: number) {
  const { name, level, parent_id } = AREAS.find((a) => a.id === id)!;
  return {
    id,
    name,
    slug: name.toLowerCase().replaceAll(' ', '-'),
    level,
    level_display: { 20: 'Neighborhood', 30: 'Ward', 40: 'Barony' }[level],
    origin: 'authored',
    parent: parent_id,
    children_count: 0,
    grid_x: null,
    grid_y: null,
    realm: null,
    climate: null,
    dominant_society: null,
    effective_climate: null,
    art_url: null,
    description: '',
    color: '',
    map_color: '',
    permit_eligibility: 'none',
  };
}

const CATALOGS = Object.fromEntries(
  [
    'species',
    'resonances',
    'distinctions',
    'fame_tiers',
    'realms',
    'climates',
    'societies',
    'permit_options',
    'feature_kinds',
    'npc_roles',
    'blueprints',
    'size_tiers',
    'starting_areas',
    'beginnings',
  ].map((key) => [key, []])
);

async function openAtlas(page: Page) {
  await mockRestRoutes(page, { staff: true });
  await page.route('**/api/world-builder/**', async (route) => {
    const url = new URL(route.request().url());
    const managed = url.pathname.match(/areas\/(\d+)\/manager\/$/);
    if (url.pathname.endsWith('/city-map/')) await route.fulfill({ json: CITY_MAP });
    else if (managed) {
      const area = builderArea(Number(managed[1]));
      await route.fulfill({
        json: { area, catalogs: CATALOGS, breadcrumb: [], rooms: [], resonances: [], exits: [] },
      });
    } else if (url.pathname.endsWith('/grants/')) {
      await route.fulfill({ json: { is_staff: true, grants: [] } });
    } else if (/(unfiled-rooms|room-search)\/$/.test(url.pathname)) {
      await route.fulfill({ json: [] });
    } else if (url.pathname.endsWith('/areas/')) {
      const results = url.searchParams.get('has_parent') === 'false' ? [builderArea(CITY)] : [];
      await route.fulfill({ json: { count: results.length, next: null, previous: null, results } });
    } else await route.fulfill({ status: 404, json: { detail: 'Not found.' } });
  });
  await page.goto('/staff/world-builder');
  await expect(page.getByTestId('city-map')).toBeVisible();
}

for (const colorScheme of ['light', 'dark'] as const) {
  test(`the city on one map, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1400, height: 1000 });
    await openAtlas(page);
    await page.getByRole('button', { name: 'Whole city' }).click();
    await page.screenshot({ path: info.outputPath(`whole-city-${colorScheme}.png`) });

    await page.getByLabel('Go to').selectOption({ label: 'West Side (Old Town)' });
    await page.getByRole('button', { name: 'Rope Street', exact: true }).click();
    await expect(page.getByTestId('add-north')).toBeVisible();
    await expect(page.getByTestId('insert-east')).toBeVisible();
    await page.screenshot({ path: info.outputPath(`picked-room-${colorScheme}.png`) });

    // The new room starts in the picked room's neighborhood.
    await page.getByTestId('add-north').click();
    await expect(page.getByRole('dialog').getByLabel('Neighborhood')).toHaveValue(String(WEST));
    await page.screenshot({ path: info.outputPath(`new-room-${colorScheme}.png`) });
    await page.keyboard.press('Escape');

    await expect(page.getByTestId('city-room-panel')).toContainText('Fountain Court');
    const loose = page.getByTestId('off-the-map');
    await expect(loose).toContainText('Lost Court');
    await expect(loose).not.toContainText('Fountain Court');
    await page.screenshot({
      path: info.outputPath(`rooms-inside-${colorScheme}.png`),
      fullPage: true,
    });
    await page.getByRole('button', { name: 'Add a room inside Rope Street' }).click();
    await expect(page.getByRole('dialog')).toContainText('A room inside Rope Street');
    await page.screenshot({ path: info.outputPath(`room-inside-${colorScheme}.png`) });
  });
}

test('the map on a phone', async ({ page }, info) => {
  await page.setViewportSize({ width: 420, height: 900 });
  await openAtlas(page);
  const sideways = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect(sideways).toBeLessThanOrEqual(0);
  await page.screenshot({ path: info.outputPath('phone.png'), fullPage: true });
});

test("a house's two colors on its Almanach page", async ({ page }, info) => {
  const base = buildPiropaDocument(false);
  const document = {
    ...base,
    house: { ...base.house, primary_color: '#7a1f35', secondary_color: '#c09020' },
  };
  await mockRestRoutes(page, { staff: true });
  await page.route('**/api/almanach/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/document/')) await route.fulfill({ json: document });
    else {
      const results = path.endsWith('/realms/') ? [REALM] : [];
      await route.fulfill({ json: { count: results.length, next: null, previous: null, results } });
    }
  });
  await page.setViewportSize({ width: 1400, height: 1000 });
  await page.goto(`/staff/almanach/houses/${PIROPA_HOUSE_ID}`);
  await expect(page.getByLabel('main color', { exact: true })).toHaveValue('#7a1f35');
  await page.screenshot({ path: info.outputPath('house-colors.png') });
});
