import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/** Pictures for #5775: a claim whose item cannot be taken back now says so and stays open. */
const REFUSAL = 'That item is out of your reach for now. Your claim stays open.';
const CLAIM = {
  id: 7,
  item_name: 'Silver Cup',
  status: 'open',
  origin: 'victim_report',
  trace_position: 1,
  trace_complete: true,
  steps: [{ position: 0, revealed_text: 'The trail shows it was stolen — it passed to Rook.' }],
};

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a refused take-back at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mockRestRoutes(page);
    await page.route('**/api/items/reclamation-claims/', (route) =>
      route.fulfill({ json: { claims: [CLAIM] } })
    );
    await page.route('**/api/items/reclamation-claims/claimable/', (route) =>
      route.fulfill({ json: { claimable: [] } })
    );
    await page.route('**/api/items/reclamation-claims/7/take-back/', (route) =>
      route.fulfill({ status: 400, json: { detail: REFUSAL } })
    );
    await page.goto('/reclamation');
    await page.getByRole('button', { name: 'Steal it back' }).click();
    await expect(page.getByText(REFUSAL)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`refused-${name}.png`) });
  });
}
