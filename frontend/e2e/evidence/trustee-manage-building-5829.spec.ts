import { expect, test } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5829: a trustee's Here panel offers Manage Building beside Set as
 * Home, and the building page it opens has no Style button. Made-up rows throughout.
 */

const PANEL = {
  building_id: 7,
  is_owner: false,
  is_tenant: true,
  can_manage: true,
  is_primary_home_here: false,
  visitor_entries: [],
  resident_room: null,
};

const BUILDING = {
  building: {
    id: 7,
    name: 'Example House',
    kind: 'House',
    style: null,
    renovation_cost: 1000,
    space_budget: 100,
    space_used: 25,
    space_remaining: 75,
    entry_room_id: 1,
    floors: [0],
  },
  rooms: [
    {
      id: 1,
      name: 'Example Hall',
      description: '',
      is_public: false,
      size_name: null,
      size_units: null,
      grid_x: 0,
      grid_y: 0,
      floor: 0,
      is_entry: true,
      tenancies: [],
      may_appoint_trustee: false,
    },
  ],
  exits: [],
};

test('a trustee reaches the building page', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/buildings/manager/for-room/**', (route) =>
    route.fulfill({ json: PANEL })
  );
  await page.route('**/api/buildings/manager/7/', (route) => route.fulfill({ json: BUILDING }));
  await reachReadySession(page, { scene: false });
  const here = page.getByTestId('play-sidebar-scroll');
  await expect(here.getByRole('button', { name: 'Set as Home' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('trustee-panel.png') });

  await here.getByRole('button', { name: 'Manage Building' }).click();
  await expect(page.getByRole('button', { name: 'Extend Building' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Style' })).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath('trustee-building-page.png'),
    animations: 'disabled',
  });
});
