import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5828: the experience card counts what is locked to the character
 * from creation. The production build, with prepared data.
 */
const ANSWERS: Record<string, unknown> = {
  '/api/progression/account/': {
    xp: { total_earned: 10, total_spent: 0, current_available: 10 },
    kudos: { total_earned: 0, total_claimed: 0, current_available: 0 },
    xp_transactions: [],
    kudos_transactions: [],
    claim_categories: [],
  },
  '/api/character-sheets/18/xp-ledger/': { earned: 0, spent: 0, locked: 20 },
  '/api/magic/pending-alterations/': { count: 0, next: null, previous: null, results: [] },
  '/api/goals/my-goals/': {
    goals: [],
    points_total: 30,
    point_limit: 30,
    points_used: 0,
    points_remaining: 30,
  },
  '/api/progression/nominations/': { count: 0, next: null, previous: null, results: [] },
  '/api/progression/random-scene/': { count: 0, next: null, previous: null, results: [] },
};

test('the experience card counts locked experience', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockRestRoutes(page, { availableCharacters: [CHARACTER] });
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    return pathname in ANSWERS ? route.fulfill({ json: ANSWERS[pathname] }) : route.fallback();
  });

  await page.goto('/xp-kudos');

  await expect(page.getByText('Locked from creation: 20')).toBeVisible();
  await expect(page.getByText('30', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('xp-locked.png'), animations: 'disabled' });
});
