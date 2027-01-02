import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

const area = (id: number, name: string, level: number, parent_id: number | null) => ({
  id,
  name,
  level,
  parent_id,
  map_color: '',
  owner_color: '',
});
const MAP = {
  areas: [
    area(1, 'Harbor City', 50, null),
    area(2, 'The Ward of the Compass', 30, 1),
    area(3, 'North Echoes north', 30, 1),
    area(4, 'North Echoes northeast', 30, 1),
    area(5, 'Lower Gate', 30, 1),
  ],
  rooms: Array.from({ length: 24 }, (_, index) => {
    const [x, y] = [index % 6, Math.floor(index / 6)];
    const east = x > 2;
    const north = y > 1;
    return {
      id: 100 + index,
      name: `Street ${index + 1}`,
      area_id: (north ? [3, 4] : [2, 5])[east ? 1 : 0],
      x,
      y,
      floor: 0,
    };
  }),
  exits: [],
  inside: [],
  buildings: [],
};
const ITEM = {
  id: 5,
  display_name: 'Linen Tunic',
  display_image_url: null,
  quality_tier: null,
  template: { id: 10, name: 'Linen Tunic', image_url: '' },
};

/** Pictures and a walk for #6277: seven small faults of the Play page's sidebar. */
test('the faults of #6277', async ({ page, context }, info) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page, { availableCharacters: [{ id: 18, name: 'Tehom' }] });
  await page.route('**/api/areas/**', (route) =>
    route.fulfill({
      json: route.request().url().includes('/city-map/') ? MAP : { who: [], where: [] },
    })
  );
  await page.route('**/api/travel/**', (route) => route.fulfill({ json: [] }));
  await page.route(/\/api\/items\/(inventory|equipped)/, (route) => {
    const url = route.request().url();
    return route.fulfill({
      json: url.includes('equipped')
        ? []
        : { count: 1, next: null, previous: null, results: [ITEM] },
    });
  });
  await page.route(/menu/, (route) => {
    return route.fulfill({
      json: {
        actor_id: 18,
        target: { kind: 'items', target_id: 5 },
        label: 'Linen Tunic',
        groups: [{ key: 'items', label: 'Items' }],
        entries: ['Look', 'Wear', 'Drop'].map((label) => ({
          key: label,
          label,
          group: 'items',
          ref: { backend: 'registry', registry_key: label.toLowerCase() },
          kwargs: {},
          available: true,
          reasons: [],
          inputs: [],
          action: null,
        })),
      },
    });
  });
  await page.route('**/api/vitals/**', (route) => {
    return route.fulfill({
      json: {
        health: 90,
        max_health: 100,
        health_percentage: 0.9,
        wound_description: '',
        status: 'alive',
        fatigue: {
          physical: { current: 0, capacity: 10, percentage: 0, zone: 'fresh' },
          social: { current: 0, capacity: 8, percentage: 0, zone: 'fresh' },
          mental: { current: 0, capacity: 8, percentage: 0, zone: 'fresh' },
        },
        rest_ap_cost: 25,
        held_breath: [],
      },
    });
  });
  const [connection] = await reachReadySession(page, { scene: false, characters: [] });
  connection.route.send(
    JSON.stringify([
      'room_state',
      [],
      {
        room: {
          dbref: '#100',
          name: 'The Above Street',
          description: 'Carts wait their turn.',
          ancestry: [{ id: 1 }, { id: 2 }],
        },
        characters: [],
        objects: [],
        exits: [{ dbref: '#90', name: 'north', thumbnail_url: null }],
        scene: null,
        directions: null,
      },
    ])
  );
  const fold = page.getByTestId('actions-fold');
  const shot = (name: string) => page.screenshot({ path: info.outputPath(`${name}.png`) });
  await expect(page.getByTestId('play-sidebar-scroll')).toContainText('The Above Street');

  await fold.getByText('Status', { exact: true }).click();
  await page.getByRole('button', { name: 'Wake' }).click();
  connection.route.send(
    JSON.stringify([
      'action_result',
      [],
      { success: true, message: 'You wake from your dream.', data: null },
    ])
  );
  // Once in the feed, once under the button.
  await expect(page.getByText('You wake from your dream.')).toHaveCount(2);
  await expect(page.getByRole('button', { name: 'Back to The Above Street' })).toBeVisible();
  await shot('1-wake');
  await page.getByRole('button', { name: /^Rest/ }).click();
  connection.route.send(
    JSON.stringify(['action_result', [], { success: true, message: 'You rest.', data: null }])
  );
  await expect(page.getByText('You rest.')).toHaveCount(2);
  // The Sleeping condition writes the feed's line, so the panel writes only its own.
  await page.getByRole('button', { name: 'Sleep' }).click();
  connection.route.send(
    JSON.stringify(['action_result', [], { success: true, message: 'You sleep.', data: null }])
  );
  await expect(page.getByText('You sleep.')).toHaveCount(1);
  await shot('1-rest-and-sleep');

  // Pressing the open section again brings the room back.
  await fold.getByText('Status', { exact: true }).click();
  await expect(page.getByRole('button', { name: 'Back to The Above Street' })).toHaveCount(0);
  await expect(page.getByTestId('play-sidebar-scroll')).toContainText('north');
  await shot('1-closed-again');

  await fold.getByText('Items', { exact: true }).click();
  await page.getByText('Linen Tunic').click();
  await expect(page.getByRole('menuitem', { name: 'Wear' })).toBeVisible();
  await shot('2-items');
  await page.keyboard.press('Escape');

  await fold.getByText('Map', { exact: true }).click();
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await shot('3-map');

  await fold.getByText('Travel', { exact: true }).click();
  await expect(page.getByText('No travel methods available.')).toBeVisible();
  await shot('4-travel');

  await fold.getByText('Events', { exact: true }).click();
  await expect(page.getByRole('link', { name: 'Create Event' })).toBeVisible();
  await shot('5-events');

  const opened = context.waitForEvent('page');
  await fold.getByText('Codex', { exact: true }).click();
  expect((await opened).url()).toContain('/codex');
});

test('the Atlas draws the same area names', async ({ page }, info) => {
  await mockRestRoutes(page, { staff: true });
  const city = {
    ...{ id: 1, name: 'Harbor City', slug: 'harbor-city', level: 40, level_display: 'City' },
    ...{ origin: 'authored', parent: null, children_count: 4, grid_x: null, grid_y: null },
    ...{ realm: null, climate: null, dominant_society: null, effective_climate: null },
    ...{ art_url: null, description: '', color: '', permit_eligibility: 'none' },
  };
  // The staff map names its doors and rooms in more detail than the players' one.
  const staffMap = {
    ...{ areas: MAP.areas, exits: [], doors: [], loose_buildings: [] },
    rooms: MAP.rooms.map((room) => ({ ...room, published: true, leads_off: [], inside_id: null })),
  };
  await page.route('**/api/world-builder/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/city-map/')) return route.fulfill({ json: staffMap });
    if (path.endsWith('/manager/')) {
      const empty = { catalogs: {}, breadcrumb: [], rooms: [], resonances: [], exits: [] };
      return route.fulfill({ json: { area: city, ...empty } });
    }
    if (path.endsWith('/grants/')) return route.fulfill({ json: { is_staff: true, grants: [] } });
    if (path === '/api/world-builder/areas/') {
      const results = route.request().url().includes('has_parent=false') ? [city] : [];
      return route.fulfill({ json: { count: 1, next: null, previous: null, results } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('/staff/world-builder');
  await page
    .getByRole('button', { name: /^Harbor City/ })
    .first()
    .click();
  await expect(page.getByTestId('city-map')).toBeVisible();
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await page.screenshot({ path: info.outputPath('7-atlas.png') });
});
