import { expect, test } from '@playwright/test';
import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence: on the building map a trustee's grant is not counted as a tenant, and a
 * trustee is offered no "Trustee" button. Made-up rows throughout.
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

const holder = (id: number, name: string, kind: 'tenant' | 'trustee') => ({
  id,
  tenant_persona_id: id,
  tenant_name: name,
  kind,
  is_primary_home: false,
  ends_at: null,
});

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
      tenancies: [holder(1, 'Example Trustee', 'trustee'), holder(2, 'Example Tenant', 'tenant')],
      may_appoint_trustee: false,
    },
  ],
  exits: [],
};

test('a trustee reads who holds a room', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/buildings/manager/for-room/**', (route) =>
    route.fulfill({ json: PANEL })
  );
  await page.route('**/api/buildings/manager/7/', (route) => route.fulfill({ json: BUILDING }));
  await reachReadySession(page, { scene: false });
  const here = page.getByTestId('play-sidebar-scroll');
  await here.getByRole('button', { name: 'Manage Building' }).click();
  const room = page.getByTestId('builder-room-node');
  await expect(room.getByText('1 tenant')).toBeVisible();
  await room.click();
  const grants = page.getByTestId('tenant-section');
  await expect(grants.getByRole('radio', { name: 'Tenant' })).toBeVisible();
  await expect(grants.getByRole('radio', { name: 'Trustee' })).toHaveCount(0);
  await grants.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: testInfo.outputPath('trustee-room-grants.png'),
    animations: 'disabled',
  });
});
