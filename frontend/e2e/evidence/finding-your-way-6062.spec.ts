import { expect, test } from '@playwright/test';

import { playerMap, TO_THE_TAPROOM } from '../../src/test/utils/playerMapFixture';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** Pictures for #6062: the city map, directions that mark the next exit, and the where list. */
const person = (persona_id: number, name: string, is_friend = false) => ({
  persona_id,
  name,
  first_name: name.split(' ')[0],
  is_friend,
});
const CITY = { id: 1, name: '|yHarbor City|n' };
const WHERE = [
  {
    room_id: 21,
    room_name: 'Taproom',
    areas: [CITY, { id: 3, name: 'East Side' }, { id: 4, name: '|rThe Gilded Hare|n' }],
    people: [person(11, 'Bram Cooper'), person(12, 'Hobb Tanner', true), person(13, 'Wren Ash')],
  },
  {
    room_id: 11,
    room_name: 'Gate',
    areas: [CITY, { id: 2, name: 'West Side' }],
    people: [person(7, 'Tehom')],
  },
];

for (const colorScheme of ['light', 'dark'] as const) {
  test(`finding a friend across the city, ${colorScheme}`, async ({ page }, info) => {
    const sent: { ref: { registry_key: string }; kwargs: object }[] = [];
    await page.emulateMedia({ colorScheme });
    await page.setViewportSize({ width: 1400, height: 1000 });
    await mockRestRoutes(page);
    await page.route('**/api/areas/**', async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/city-map/')) await route.fulfill({ json: playerMap() });
      else if (path.endsWith('/presence/')) {
        await route.fulfill({ json: { who: [], where: WHERE } });
      } else await route.fulfill({ json: { results: [] } });
    });
    const [connection] = await reachReadySession(page, { scene: false, characters: [] });
    const stand = (room: { id: number; name: string }, directions: object | null) =>
      connection.route.send(
        JSON.stringify([
          'room_state',
          [],
          {
            room: {
              dbref: `#${room.id}`,
              name: room.name,
              description: 'Carts wait their turn.',
              ancestry: [{ id: 1 }, { id: 2 }],
            },
            characters: [],
            objects: [],
            exits: [
              { dbref: '#90', name: 'north', thumbnail_url: null },
              { dbref: `#${89 + room.id}`, name: 'east', thumbnail_url: null },
            ],
            scene: null,
            directions,
          },
        ])
      );
    await page.route('**/api/actions/characters/*/dispatch/', async (route) => {
      sent.push(route.request().postDataJSON());
      await route.fulfill({
        json: { success: true, message: 'Directions to Taproom: |weast|n (4 rooms away).' },
      });
      stand({ id: 11, name: 'Gate' }, TO_THE_TAPROOM);
    });
    stand({ id: 11, name: 'Gate' }, null);
    const shot = (name: string) =>
      page.screenshot({
        path: info.outputPath(`${name}-${colorScheme}.png`),
        animations: 'disabled',
      });
    const fold = page.getByTestId('actions-fold');

    await fold.getByRole('button', { name: 'Who' }).click();
    await expect(page.getByTestId('where-room-21')).toContainText('Taproom3DirectionsBramHobbWren');
    await shot('where-by-place');
    await page.getByRole('switch', { name: 'Friends' }).click();
    await expect(page.getByTestId('where-room-11')).toHaveCount(0);
    await page.getByRole('button', { name: 'Directions to Taproom' }).click();
    expect(sent).toEqual([
      { ref: { backend: 'registry', registry_key: 'directions' }, kwargs: { target: 21 } },
    ]);

    await fold.getByRole('button', { name: 'Map' }).click();
    await expect(page.getByTestId('way')).toHaveCount(3);
    await expect(page.getByTestId('directions-line')).toContainText('east, 4 rooms away');
    await shot('map-with-the-way');
    // The view stays where it was in a room the map does not show.
    const view = () => page.getByTestId('city-map').getAttribute('viewBox');
    const before = await view();
    stand({ id: 99, name: 'Back Room' }, TO_THE_TAPROOM);
    await expect(page.getByTestId('you-are-here')).toHaveCount(0);
    expect(await view()).toBe(before);
    stand({ id: 11, name: 'Gate' }, TO_THE_TAPROOM);
    await expect(page.getByTestId('you-are-here')).toHaveCount(1);
    // Fountain Court has no square; she is shown on the market it opens off (#6095).
    stand({ id: 31, name: 'Fountain Court' }, null);
    await expect(page.getByTestId('you-are-here')).toHaveAttribute('cx', '230');
    await shot('standing-in-a-room-inside-a-square');
    stand({ id: 11, name: 'Gate' }, TO_THE_TAPROOM);
    await expect(page.getByTestId('you-are-here')).toHaveAttribute('cx', '30');
    await page.getByRole('button', { name: 'Larger map' }).click();
    const large = page.getByRole('dialog');
    await large.getByRole('button', { name: 'Whole city' }).click();
    await large.getByTestId('city-room-14').click();
    await expect(large.getByTestId('picked-place')).toContainText('The Gilded Hare');
    await shot('larger-map-with-a-square-picked');
    await large.getByTestId('city-room-13').click();
    await expect(
      large
        .getByTestId('picked-place')
        .getByRole('button', { name: 'Directions to Fountain Court' })
    ).toBeVisible();
    await shot('a-room-inside-a-square');
    await page.keyboard.press('Escape');

    await page.locator('button[title="Gate"]').click();
    await expect(page.getByRole('button', { name: 'east', exact: true })).toHaveAttribute(
      'title',
      'Next on your way'
    );
    await shot('next-exit-marked');
  });
}
