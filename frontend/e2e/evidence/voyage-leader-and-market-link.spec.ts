import { expect, test } from '@playwright/test';
import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for two repairs found by playing: the leader of a voyage has Depart and
 * Cancel in the Travel panel, and the World menu links to the Market. Every `/api/**` call is
 * answered here with made-up rows.
 */

test('the leader of a voyage can depart', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.route('**/api/travel/voyages/', (route) =>
    route.fulfill({
      json: [
        {
          id: 1,
          leader_id: CHARACTER.active_persona_id,
          leader_name: CHARACTER.name,
          status: 'DRAFT',
          origin_name: 'Example Quay',
          destination_name: 'Example Harbor',
          travel_method_id: 1,
          travel_method_name: 'Ferry',
          current_leg_index: 0,
          route_hubs: [],
          participants: [{ id: 1, persona_id: 7, persona_name: CHARACTER.name }],
          started_at: '2026-12-26T06:00:00Z',
          completed_at: null,
        },
      ],
    })
  );
  await reachReadySession(page, { scene: false });
  await page.getByRole('button', { name: 'Travel', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Depart' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('voyage-leader.png') });
});

test('the World menu links to the Market', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page);
  await page.goto('/roster');
  await page.getByRole('button', { name: 'World' }).click();
  await expect(page.getByRole('link', { name: 'Market' })).toHaveAttribute('href', '/market');
  await page.screenshot({ path: testInfo.outputPath('world-menu.png') });
});
