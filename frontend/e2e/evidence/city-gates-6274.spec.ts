import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** Pictures for #6274: a city gate is listed in its own room and nowhere else. */
const HUB = {
  anchor_id: 1,
  room_id: 21,
  room_name: 'Hub Square',
  kind_name: 'Old Gate',
  anchor_name: 'the hub gate',
};

test('a city gate leads to the hub from its own room', async ({ page }, info) => {
  const sent: object[] = [];
  let reachable = [HUB];
  await page.setViewportSize({ width: 1400, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/locations/portal-destinations/', (route) =>
    route.fulfill({
      json: { count: reachable.length, next: null, previous: null, results: reachable },
    })
  );
  await page.route('**/api/actions/characters/*/dispatch/', async (route) => {
    sent.push(route.request().postDataJSON());
    await route.fulfill({ json: { success: true, message: '' } });
  });
  const [connection] = await reachReadySession(page, { scene: false, characters: [] });
  const stand = (id: number, name: string) =>
    connection.route.send(
      JSON.stringify([
        'room_state',
        [],
        {
          room: { dbref: `#${id}`, name, description: 'Pale stone.', ancestry: [{ id: 1 }] },
          characters: [],
          objects: [],
          exits: [{ dbref: '#90', name: 'north', thumbnail_url: null }],
          scene: null,
          directions: null,
        },
      ])
    );

  stand(11, 'Harbor Square');
  const portals = page.getByTestId('portals-block');
  await expect(portals).toContainText('Old Gate : the hub gate, Hub Square');
  await page.screenshot({ path: info.outputPath('at-the-gate.png'), animations: 'disabled' });
  await portals.getByRole('button', { name: 'Travel' }).click();
  await expect
    .poll(() => sent)
    .toEqual([{ ref: { backend: 'registry', registry_key: 'travel_to' }, kwargs: { target: 21 } }]);

  reachable = [
    {
      ...HUB,
      anchor_id: 2,
      room_id: 11,
      room_name: 'Harbor Square',
      anchor_name: 'the harbor gate',
    },
    { ...HUB, anchor_id: 3, room_id: 31, room_name: 'Far Square', anchor_name: 'the far gate' },
  ];
  stand(21, 'Hub Square');
  await expect(portals).toContainText('Far Square');
  await expect(portals).toContainText('Harbor Square');
  await page.screenshot({ path: info.outputPath('at-the-hub.png'), animations: 'disabled' });

  reachable = [];
  stand(12, 'Old Street');
  await expect(portals).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('a-room-away.png'), animations: 'disabled' });
});
