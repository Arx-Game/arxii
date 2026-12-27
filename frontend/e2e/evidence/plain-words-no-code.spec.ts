import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * A claim names how it ended instead of the stored value, and a request that never gets an
 * answer says so in plain words instead of the browser's "Failed to fetch".
 */
const CLAIM = {
  id: 7,
  item_name: 'Silver Cup',
  status: 'open',
  status_display: 'Open',
  origin: 'victim_report',
  trace_position: 1,
  trace_complete: true,
  steps: [],
};
const ENDED = {
  ...CLAIM,
  id: 8,
  item_name: 'Signet Ring',
  status: 'recovered_lawful',
  status_display: 'Recovered (Lawful)',
};

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`claims and a lost connection at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mockRestRoutes(page);
    await page.route('**/api/items/reclamation-claims/', (route) =>
      route.fulfill({ json: { claims: [CLAIM, ENDED] } })
    );
    await page.route('**/api/items/reclamation-claims/claimable/', (route) =>
      route.fulfill({ json: { claimable: [] } })
    );
    await page.route('**/api/items/reclamation-claims/7/take-back/', (route) => route.abort());
    await page.goto('/reclamation');
    await expect(page.getByText('Recovered (Lawful)')).toBeVisible();
    await page.getByRole('button', { name: 'Steal it back' }).click();
    await expect(page.getByText('The game could not be reached. Please try again.')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`plain-words-${name}.png`) });
  });
}
