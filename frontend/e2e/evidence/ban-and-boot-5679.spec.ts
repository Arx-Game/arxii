import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Review evidence for #5679: what a player reads after a staff `boot`, and where a banned
 * player is refused. The server's answers here have the shape
 * `src/integration_tests/test_ban_and_boot_journeys.py` reads off the real one.
 */
const REFUSED = 'This account is not allowed to sign in.';

test.use({ viewport: { width: 1280, height: 800 } });

test('a booted player lands outside the game with the line', async ({ page }, testInfo) => {
  await mockRestRoutes(page);
  const [connection] = await reachReadySession(page, { scene: false });
  const line = 'Staff ended this session. Reason given: Shouting in the square';
  connection.route.send(JSON.stringify(['session_ended', [], { message: line }]));
  await connection.route.close({ code: 1000, reason: 'boot' });

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText(line)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('boot.png') });
});

test.describe('a banned player who signs in', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/user/', (route) => route.fulfill({ status: 200, body: '' }));
  });

  test('is refused on the sign-in page', async ({ page }, testInfo) => {
    const errors = [{ message: REFUSED, code: 'sign_in_refused' }];
    await page.route('**/auth/login', (route) =>
      route.fulfill({ status: 403, json: { status: 403, errors } })
    );
    await page.goto('/login');
    await page.getByPlaceholder('Username or Email').fill('ysmay');
    await page.getByPlaceholder('Password').fill('a made-up password');
    await page.getByRole('button', { name: 'Log In', exact: true }).click();

    await expect(page.getByText(REFUSED)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('sign-in-refused.png') });
  });

  test('is refused when they come back from another site', async ({ page }, testInfo) => {
    await page.goto('/auth/callback?error=sign_in_refused&error_process=login');

    await expect(page.getByText(REFUSED)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('other-site-refused.png') });
  });
});
