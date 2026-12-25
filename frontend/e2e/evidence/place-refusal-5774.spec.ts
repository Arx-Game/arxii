import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5774: a refused join says why. Before the change a click on a table
 * that could not be joined did nothing the player could see.
 *
 * Expected, from the issue: "A refused join says why", in the server's own words. The answer
 * is given here; that the server gives it is shown by the journeys and on a real server.
 */
const REFUSAL = "'The Long Table' not found.";

for (const [name, size] of [
  ['wide', { width: 1440, height: 1000 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`the place bar shows a refused join, ${name} screen`, async ({ page }, testInfo) => {
    // The shared harness waits for words a phone does not show, so enter on a wide screen.
    await page.setViewportSize({ width: 1440, height: 1000 });
    await mockRestRoutes(page);
    await page.route('**/api/places/?room=*', (route) =>
      route.fulfill({
        json: {
          count: 1,
          next: null,
          previous: null,
          results: [
            {
              id: 73,
              name: 'The Long Table',
              description: 'Scarred oak, and room for eight.',
              room: 2,
              status: 'active',
              created_at: '2026-12-24T12:00:00Z',
              presence_count: 1,
              viewer_is_present: false,
            },
          ],
        },
      })
    );
    await page.route('**/api/places/73/join/', (route) =>
      route.fulfill({ status: 400, json: { detail: REFUSAL } })
    );
    await reachReadySession(page);
    await page.setViewportSize(size);

    await page.getByRole('button', { name: 'The Long Table', exact: true }).click();

    const refusal = page.getByRole('alert').filter({ hasText: REFUSAL });
    await expect(refusal).toBeVisible();
    await expect(refusal).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: testInfo.outputPath(`refused-join-${name}.png`) });
  });
}
