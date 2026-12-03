import { test, expect, type Browser, type Page } from '@playwright/test';

/**
 * Regression for #5373: the action panel stays inside the viewport and scrolls inside itself.
 *
 * Run against a live server like the other evidence specs, with the hand-test database
 * (Mara in "Test Hall" with the "Climb the face" challenge and the social actions):
 * `just shot --db rt_5373_panel --spec e2e/evidence/action-panel-fits-5373.spec.ts`.
 *
 * Expected, from the report that the panel was 1395 px high with its top at y -571 on a
 * 1440x900 screen with a card open, and 701 px high on a 390x740 phone with 17 actions: the
 * panel's box lies wholly inside the viewport at both sizes and in both themes, with a card
 * open or not, and its own content scrolls.
 */

const PASSWORD = 'TestPass123!';
const SIZES = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'phone', width: 390, height: 740 },
] as const;
const THEMES = ['light', 'dark'] as const;

async function signedInPage(
  browser: Browser,
  size: (typeof SIZES)[number],
  theme: (typeof THEMES)[number]
): Promise<Page> {
  const context = await browser.newContext({
    viewport: { width: size.width, height: size.height },
    colorScheme: theme,
  });
  await context.addInitScript((value) => {
    window.localStorage.setItem('theme', value);
  }, theme);
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill('rt_mara');
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  await page.goto('/game');
  await page
    .locator(
      'button[title="Connect as Mara"], button[title="Switch to Mara"], ' +
        'button[title="Mara"], button:has-text("Mara")'
    )
    .first()
    .click({ timeout: 30000 });
  const start = page.getByRole('button', { name: 'Start Scene' });
  const fab = page.locator('.play-action-fab');
  await expect(start.or(fab)).toBeVisible({ timeout: 30000 });
  if (await start.isVisible()) await start.click();
  await expect(fab).toBeVisible({ timeout: 30000 });
  return page;
}

async function expectPanelInsideViewport(page: Page, size: (typeof SIZES)[number]) {
  const panel = page.locator('[data-radix-popper-content-wrapper] > *').first();
  await expect(panel).toBeVisible();
  const box = await panel.boundingBox();
  expect(box).not.toBeNull();
  if (box === null) return;
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(size.height);
  expect(box.x + box.width).toBeLessThanOrEqual(size.width);
  const scrolls = await panel.evaluate((el) => getComputedStyle(el).overflowY);
  expect(['auto', 'scroll']).toContain(scrolls);
}

for (const size of SIZES) {
  for (const theme of THEMES) {
    test(`the action panel fits a ${size.name} screen in the ${theme} theme`, async ({
      browser,
    }, testInfo) => {
      test.setTimeout(120_000);
      const page = await signedInPage(browser, size, theme);
      await page.locator('.play-action-fab button').first().click();
      await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible();
      await expectPanelInsideViewport(page, size);
      await page.screenshot({ path: testInfo.outputPath(`panel-${size.name}-${theme}.png`) });

      // A card open makes the panel taller still; it must still fit.
      const climb = page.getByRole('button', { name: /Climb the face/ }).first();
      await expect(climb).toBeVisible({ timeout: 30000 });
      await climb.click();
      await expect(page.getByText('Results').first()).toBeVisible();
      await expectPanelInsideViewport(page, size);
      await page.screenshot({
        path: testInfo.outputPath(`panel-card-${size.name}-${theme}.png`),
      });
    });
  }
}
