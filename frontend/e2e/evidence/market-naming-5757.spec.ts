import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Pictures for #5757: the pieces that wait for a name on the Market page, and the form that
 * names one. `e2e/market-goods.spec.ts` does the same against a real server.
 */
const SQUARE = {
  id: 1,
  name: 'Lantern Square',
  realm: null,
  stalls: [
    {
      id: 1,
      name: 'The Cookshop',
      owner_name: '',
      stock_listings: [{ id: 1, template: 1, template_name: 'Hot Pie', price: 30 }],
      ware_listings: [],
    },
  ],
};
const PIECES = [
  { id: 1, listing: 1, item_instance: 1, item_name: 'Plain Coat' },
  { id: 2, listing: 2, item_instance: 2, item_name: 'Riding Boots' },
];

for (const [name, size] of [
  ['desktop', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`pieces that wait for a name at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mockRestRoutes(page);
    await page.route('**/api/items/market-squares/', (route) => route.fulfill({ json: [SQUARE] }));
    await page.route('**/api/items/service-offers/', (route) => route.fulfill({ json: [] }));
    await page.route('**/api/items/finishing-passes/', (route) =>
      route.fulfill({ json: { count: 2, next: null, previous: null, results: PIECES } })
    );
    await page.goto('/market');
    await expect(page.getByText('Waiting for a name')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`waiting-${name}.png`) });

    await page.getByRole('button', { name: 'Name it' }).first().click();
    await expect(page.getByRole('dialog', { name: 'Plain Coat' })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`form-${name}.png`) });
  });
}
