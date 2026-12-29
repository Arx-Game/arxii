import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * #6085: a double-click on the Atlas's city map opens the room, and the list on the left
 * unfolds and scrolls to a room picked on the map. The API is answered by fixtures.
 */
const LEVELS: Record<number, string> = { 20: 'Neighborhood', 30: 'Ward', 40: 'Barony' };
const AREAS = [
  { id: 1, name: 'Harbor City', level: 40, parent_id: null },
  { id: 2, name: 'Old Town', level: 30, parent_id: 1 },
  { id: 3, name: 'West Side', level: 20, parent_id: 2 },
  { id: 4, name: 'East Side', level: 20, parent_id: 2 },
].map((area) => ({ ...area, map_color: '', owner_color: '' }));
const ROOMS = Array.from({ length: 24 }, (_, n) => ({
  id: 100 + n,
  name: `Square ${n + 1}`,
  area_id: n % 6 < 3 ? 3 : 4,
  x: n % 6,
  y: Math.floor(n / 6),
  floor: 0,
  published: true,
  leads_off: [],
}));

const builderArea = (id: number) => {
  const { name, level, parent_id } = AREAS.find((area) => area.id === id)!;
  return { id, name, level, level_display: LEVELS[level], parent: parent_id, children_count: 0 };
};
/** The areas from the top down to this one. */
const breadcrumb = (id: number | null): ReturnType<typeof builderArea>[] => {
  if (id == null) return [];
  const area = builderArea(id);
  return [...breadcrumb(area.parent), area];
};

for (const colorScheme of ['light', 'dark'] as const) {
  test(`the list follows the map, ${colorScheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1280, height: 520 });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/world-builder/**', async (route) => {
      const url = new URL(route.request().url());
      const managed = Number(url.pathname.match(/areas\/(\d+)\/manager\/$/)?.[1]);
      if (url.pathname.endsWith('/city-map/')) {
        await route.fulfill({
          json: { areas: AREAS, rooms: ROOMS, exits: [], doors: [], loose_buildings: [] },
        });
      } else if (managed) {
        const rooms = ROOMS.filter((room) => room.area_id === managed).map((room) => ({
          ...room,
          published_at: '2026-01-01T00:00:00Z',
        }));
        await route.fulfill({
          json: {
            area: builderArea(managed),
            breadcrumb: breadcrumb(managed),
            rooms,
            exits: [],
            resonances: [],
            catalogs: {},
          },
        });
      } else if (url.pathname.endsWith('/grants/')) {
        await route.fulfill({ json: { is_staff: true, grants: [] } });
      } else if (/(unfiled-rooms|room-search)\/$/.test(url.pathname)) {
        await route.fulfill({ json: [] });
      } else if (url.pathname.endsWith('/areas/')) {
        const parent = Number(url.searchParams.get('parent')) || null;
        const results = AREAS.filter((area) => area.parent_id === parent).map((area) =>
          builderArea(area.id)
        );
        await route.fulfill({
          json: { count: results.length, next: null, previous: null, results },
        });
      } else await route.fulfill({ status: 404, json: { detail: 'Not found.' } });
    });
    await page.goto('/staff/world-builder');
    const map = page.getByTestId('city-map');
    const rail = page.getByTestId('index-rail');
    const listed = (name: string) => rail.getByRole('button', { name, exact: true });
    await expect(map).toBeVisible();
    await expect(rail.getByText('Old Town')).toHaveCount(0);

    // Fourth row, west: the last square of West Side.
    await map.getByTestId('city-room-120').click();
    await expect(listed('Square 21')).toHaveAttribute('aria-current', 'location');
    await expect(map).toBeVisible();

    await map.getByTestId('city-room-123').click();
    await expect(listed('Square 24')).toHaveAttribute('aria-current', 'location');
    await expect(listed('Square 24')).toBeInViewport({ ratio: 1 });
    await expect(listed('Square 21')).not.toHaveAttribute('aria-current');
    // The list scrolled to get there, and the page under it did not.
    expect(await rail.locator('[data-rail]').evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    await page.screenshot({ path: info.outputPath(`atlas-list-${colorScheme}.png`) });

    const opened = page.waitForRequest(/room-detail\/\?room_id=110$/);
    await map.getByTestId('city-room-110').dblclick();
    await opened;
    await expect(map).toHaveCount(0);
  });
}
