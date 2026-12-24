import { expect, test } from '@playwright/test';

/**
 * Review evidence for #5745: CI takes the pictures of a changed screen. That change alters
 * no screen, so this spec photographs one that needs no fixture beyond a signed-out
 * visitor: the login page, at desktop width and at phone width.
 */
test.beforeEach(async ({ page }) => {
  // The real server answers the account check of a signed-out visitor with an empty body.
  await page.route('**/api/user/', (route) => route.fulfill({ status: 200, body: '' }));
});

for (const [name, size] of [
  ['desktop', { width: 1280, height: 800 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`the login page at ${name} width`, async ({ page }, testInfo) => {
    await page.setViewportSize(size);
    await page.goto('/login');
    await expect(page.locator('input[type="password"]')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`login-${name}.png`) });
  });
}
