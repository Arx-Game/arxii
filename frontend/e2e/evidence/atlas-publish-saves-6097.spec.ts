import { expect, test } from '@playwright/test';

import {
  makeWorldBuilderArea,
  makeWorldBuilderAreaManager,
  makeWorldBuilderRoom,
} from '../../src/test/utils/worldBuilderFixtures';
import { mockRestRoutes } from '../support/gameHarness';

/**
 * #6097: Publish on a room's Atlas page saves the typed name and description first, so the
 * room list shows the new name, and Nearby rooms opens a room no square shows. The API is answered by a fixture that keeps what it is sent.
 */
for (const colorScheme of ['light', 'dark'] as const) {
  test(`Publish carries the typed name to the room list, ${colorScheme}`, async ({
    page,
  }, info) => {
    const area = makeWorldBuilderArea({ id: 3, name: 'West Side', level: 10 });
    const room = makeWorldBuilderRoom({ id: 100, name: '[PLACEHOLDER] street', area_id: 3 });
    const inside = makeWorldBuilderRoom({ id: 101, name: 'The Old Chapel', area_id: 3 });
    Object.assign(inside, { grid_x: null, grid_y: null });
    const exitTo = (id: number, name: string, to: typeof room) => ({
      id,
      name,
      to_room_id: to.id,
      to_room_name: to.name,
      can_open: true,
      kind: 'door',
      is_open: true,
      aliases: [],
      one_way: false,
    });
    const sent: string[] = [];
    await page.emulateMedia({ colorScheme });
    await mockRestRoutes(page, { staff: true });
    await page.route('**/api/actions/characters/*/dispatch/', async (route) => {
      const { ref, kwargs } = route.request().postDataJSON();
      sent.push(ref.registry_key);
      if (ref.registry_key === 'staff_edit_room') {
        Object.assign(room, { name: kwargs.name, description: kwargs.description });
      } else room.published_at = '2026-01-01T00:00:00Z';
      await route.fulfill({ json: { success: true, message: `${room.name} done.` } });
    });
    await page.route('**/api/world-builder/**', async (route) => {
      const { pathname, searchParams } = new URL(route.request().url());
      const shown = searchParams.get('room_id') === '101' ? inside : room;
      const manager = makeWorldBuilderAreaManager({ area, rooms: [room, inside] });
      if (pathname.endsWith('/manager/')) await route.fulfill({ json: manager });
      else if (pathname.endsWith('/room-detail/')) {
        await route.fulfill({
          json: {
            id: shown.id,
            room: shown,
            catalogs: manager.catalogs,
            breadcrumb: manager.breadcrumb,
            exits: shown === room ? [exitTo(1, 'in', inside)] : [exitTo(2, 'out', room)],
            comfort: { level: 0, points: 0, amenity: 0, axes: [] },
            ambient_lines: [],
            ambient_emits: [],
            resonances: [],
            dominant_affinity: null,
          },
        });
      } else if (pathname.endsWith('/grants/')) {
        await route.fulfill({ json: { is_staff: true, grants: [] } });
      } else if (pathname.endsWith('/areas/')) {
        await route.fulfill({ json: { count: 1, next: null, previous: null, results: [area] } });
      } else await route.fulfill({ json: [] });
    });

    await page.goto('/staff/world-builder');
    const rail = page.getByTestId('index-rail');
    await rail.getByRole('button', { name: 'West Side', exact: true }).click();
    await rail.getByRole('button', { name: '[PLACEHOLDER] street' }).click();
    await page.getByTestId('room-name-input').fill('The Quiet Street');
    await page.getByTestId('room-description-input').fill('Nobody has walked here in years.');
    await page.getByTestId('publish-button').click();

    await expect(rail.getByRole('button', { name: 'The Quiet Street' })).toHaveCount(2);
    await expect(rail.getByRole('button', { name: '[PLACEHOLDER] street' })).toHaveCount(0);
    await expect(page.getByTestId('unpublished-flag')).toHaveCount(0);
    expect(sent).toEqual(['staff_edit_room', 'staff_publish_room']);
    await page.screenshot({ path: info.outputPath(`atlas-publish-${colorScheme}.png`) });

    await page.getByRole('button', { name: 'in: The Old Chapel' }).click();
    await expect(page.getByTestId('room-name-input')).toHaveValue('The Old Chapel');
    await page.getByRole('button', { name: 'out: The Quiet Street' }).click();
    await expect(page.getByTestId('room-name-input')).toHaveValue('The Quiet Street');
  });
}
