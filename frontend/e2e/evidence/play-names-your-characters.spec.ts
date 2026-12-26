import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/** Play, opened before any character is in the world: the prompt and the characters show. */
for (const [name, size] of [
  ['desktop', { width: 1280, height: 800 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`Play offers the characters at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await mockRestRoutes(page);
    // The account has not chosen a character yet, as after the first approval.
    await page.route('**/api/user/', async (route) => {
      await route.fulfill({
        json: {
          id: 1,
          username: 'test-player',
          display_name: 'Test player',
          email: '',
          email_verified: true,
          last_login: null,
          can_create_characters: false,
          is_staff: false,
          is_gm: false,
          available_characters: [],
          pending_applications: [],
          selected_entry_id: null,
          selected_entry: null,
        },
      });
    });
    await page.goto('/game');
    const choice = page.getByText('Choose a character to enter the world.');
    await expect(choice).toBeVisible();
    // A trial click fails on a target another pane covers: with no conversations rail, the
    // story pane once stood in the rail's empty column, under the sidebar.
    await choice.click({ trial: true, timeout: 5000 });
    // The top bar offers each character by name, and that button enters the world.
    await page.getByRole('button', { name: /Tehom/ }).first().click({ trial: true, timeout: 5000 });
    await page.screenshot({ path: testInfo.outputPath(`play-${name}.png`) });
  });
}
