import { expect, test } from '@playwright/test';

import { mockRestRoutes, pushForeignPose, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5695: a refused emoji reaction says why. Before the change the button
 * did nothing and said nothing. A line that arrives live is on the page of somebody who may
 * not react to it yet, so the sentence has to be true for a line the player can see.
 *
 * The answer is given here; that the server gives it is shown by
 * `test_a_line_the_player_may_not_read_is_answered_as_missing`.
 */
const REFUSAL = "You can't react to that line or favorite it.";

for (const [name, size] of [
  ['wide', { width: 1440, height: 1000 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`a refused reaction says why, ${name} screen`, async ({ page }, testInfo) => {
    // The shared harness waits for words a phone does not show, so enter on a wide screen.
    await page.setViewportSize({ width: 1440, height: 1000 });
    await mockRestRoutes(page);
    await page.route('**/api/reaction-emoji/', (route) =>
      route.fulfill({ json: { results: [{ emoji: '👍', valence: 0, sort_order: 1 }] } })
    );
    await page.route('**/api/interaction-reactions/', (route) =>
      route.fulfill({ status: 400, json: { interaction: [REFUSAL] } })
    );
    const [connection] = await reachReadySession(page);
    pushForeignPose(connection);
    await page.setViewportSize(size);

    await page.getByTestId('pose-unit').first().getByRole('button', { name: '👍' }).click();

    const notice = page.locator('[data-sonner-toast]').filter({ hasText: REFUSAL });
    // It fades in; take the picture when it is readable.
    await expect(notice).toHaveCSS('opacity', '1');
    await expect(notice).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: testInfo.outputPath(`refused-reaction-${name}.png`) });
  });
}
