import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Evidence for the web fixes of #5373, against a live server (no mocked /api/**), run by
 * `just shot --db rt_5373_fixc --spec e2e/evidence/check-display-fix-c-5373.spec.ts`.
 *
 * The database is a copy of the hand-test database: Mara and Hobb are in "Test Hall" with a
 * "Climb the face" challenge and the social actions, Sela is in a standoff at River Gate. Each
 * test signs in with a fresh browser context, picks the theme through next-themes' own storage
 * key, and writes named PNGs to its own output folder, which `just shot` lists at the end.
 *
 * Each frame is taken in both themes. What is expected comes from the issue:
 *
 * - An action that rolls shows its check card, with the Can kill mark when a result can kill,
 *   and rolls on the click after it (rule 7).
 * - The word pills, buttons and the discovery box read in light and dark.
 * - A roller's own wheel that can kill offers no skip.
 * - A social action shows its card in the target picker.
 *
 * Left out: the standoff press and terms card. The copied database's standoff had already ended,
 * and a new one needs a seeded group, approach and terms; the unit tests cover that markup.
 */

const PASSWORD = 'TestPass123!';
const VIEWPORT = { width: 1440, height: 900 };
const THEMES = ['light', 'dark'] as const;

async function signedInPage(
  browser: Browser,
  username: string,
  theme: (typeof THEMES)[number]
): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT, colorScheme: theme });
  await context.addInitScript((value) => {
    window.localStorage.setItem('theme', value);
  }, theme);
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

async function enterGame(page: Page, name: string) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${name}"], button[title="Switch to ${name}"], ` +
        `button[title="${name}"], button:has-text("${name}")`
    )
    .first()
    .click({ timeout: 30000 });
  // A scene ends when its last player leaves, so the first visit starts one.
  const start = page.getByRole('button', { name: 'Start Scene' });
  const fab = page.locator('.play-action-fab');
  await expect(start.or(fab)).toBeVisible({ timeout: 30000 });
  if (await start.isVisible()) await start.click();
  await expect(fab).toBeVisible({ timeout: 30000 });
}

async function shot(testInfo: TestInfo, name: string, target: Page | Locator) {
  await target.screenshot({ path: testInfo.outputPath(name) });
}

async function openPanel(page: Page): Promise<Locator> {
  await page.locator('.play-action-fab button').first().click();
  const panel = page.getByRole('dialog').or(page.locator('[data-radix-popper-content-wrapper]'));
  await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible();
  return panel.first();
}

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    test('the action panel shows the card before a challenge rolls, and the own lethal wheel has no skip', async ({
      browser,
    }, testInfo) => {
      test.setTimeout(120_000);
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await openPanel(page);
      // The climb is the approach with a result that can kill.
      const climb = page.getByRole('button', { name: /Climb the face/ }).first();
      await expect(climb).toBeVisible({ timeout: 30000 });
      await shot(testInfo, `01-action-panel-${theme}.png`, page);
      await climb.click();
      // The card's button is named for the action.
      const roll = page.getByTestId('action-confirm-card').getByRole('button', {
        name: /Climb the face/,
      });
      await expect(roll).toBeVisible();
      await expect(page.getByText('Results').first()).toBeVisible();
      await shot(testInfo, `02-challenge-card-before-roll-${theme}.png`, page);

      await roll.click();
      // The roller's own wheel: Radix gives the popover a dialog role too, so pick the one
      // that holds the wheel's disc.
      const wheel = page
        .getByRole('dialog')
        .filter({ has: page.getByTestId('check-wheel-level-disc') });
      await expect(wheel).toBeVisible({ timeout: 15000 });
      await expect(wheel.getByText('Click to skip')).toHaveCount(0);
      await page.keyboard.press('Escape');
      await expect(wheel).toBeVisible();
      await shot(testInfo, `03-wheel-spinning-${theme}.png`, page);
      await expect(wheel.getByTestId('check-wheel-result')).toBeVisible({ timeout: 20000 });
      await shot(testInfo, `04-wheel-landed-${theme}.png`, page);
    });

    test('a social action shows its card in the target picker', async ({ browser }, testInfo) => {
      const hobb = await signedInPage(browser, 'rt_hobb', theme);
      await enterGame(hobb, 'Hobb');
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await openPanel(page);
      await page.getByRole('button', { name: /^Persuade$/ }).click();
      await expect(page.getByText('Select target').first()).toBeVisible();
      await expect(page.getByText('Results').first()).toBeVisible();
      await expect(page.getByRole('button', { name: 'Hobb' })).toBeVisible();
      await page.waitForTimeout(800);
      await shot(testInfo, `05-social-target-picker-card-${theme}.png`, page);
    });
  });
}
