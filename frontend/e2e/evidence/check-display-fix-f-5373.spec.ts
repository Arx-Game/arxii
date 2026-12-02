import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Evidence for the web changes of the last #5373 wave, against a live server (no mocked
 * /api/**), run by `just shot --db rt_5373_fixf --spec e2e/evidence/check-display-fix-f-5373.spec.ts`.
 *
 * The database is a copy of the hand-test database: Mara and Hobb are in "Test Hall" with a
 * "Climb the face" challenge and the social actions. Each test signs in with a fresh browser
 * context, picks the theme through next-themes' own storage key, and writes named PNGs to its
 * own output folder. What is expected comes from the issue and the approved demo:
 *
 * - The check card has the action's name as its title and its button, and Cancel.
 * - A difficulty word keeps the colour of the word.
 * - While the wheel spins, nobody's feed names the roll's result; it shows when the wheel lands.
 * - A result with the Can kill mark keeps the mark on the line of its name in the wheel list.
 * - The social action's target picker card carries the action's title.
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

async function openPanel(page: Page) {
  await page.locator('.play-action-fab button').first().click();
  await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible();
}

function wheelOf(page: Page): Locator {
  return page.getByRole('dialog').filter({ has: page.getByTestId('check-wheel-level-disc') });
}

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    test('the card is titled and its button named for the action, and the result waits for the wheel', async ({
      browser,
    }, testInfo) => {
      test.setTimeout(150_000);
      const hobb = await signedInPage(browser, 'rt_hobb', theme);
      await enterGame(hobb, 'Hobb');
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await openPanel(page);

      // Take the first action whose card lists a result that can kill; else the first one.
      const rows = page.locator('button', { has: page.locator('[data-testid="difficulty-word"]') });
      await expect(rows.first()).toBeVisible({ timeout: 30000 });
      const total = Math.min(await rows.count(), 8);
      const card = page.getByTestId('action-confirm-card');
      let actionName = '';
      for (let index = 0; index < total; index += 1) {
        await rows.nth(index).click();
        await expect(card).toBeVisible();
        const lethal = (await card.getByText('Can kill').count()) > 0;
        if (lethal || index === total - 1) {
          actionName = ((await card.locator('div.font-serif').textContent()) ?? '').trim();
          break;
        }
        await card.getByRole('button', { name: 'Cancel' }).click();
      }
      // The title is the action's name; the button carries the same name; Cancel stays.
      expect(actionName).not.toBe('');
      const confirm = card.getByRole('button', { name: actionName, exact: true });
      await expect(confirm).toBeVisible();
      await expect(card.getByRole('button', { name: 'Roll', exact: true })).toHaveCount(0);
      await expect(card.getByRole('button', { name: 'Cancel' })).toBeVisible();
      await shot(testInfo, `01-action-card-${theme}.png`, page);

      const feedLinesBefore = await hobb.getByTestId('check-line').count();
      await confirm.click();
      const wheel = wheelOf(hobb);
      await expect(wheel).toBeVisible({ timeout: 15000 });
      // While the wheel spins the viewer's feed holds the new roll without its result.
      const newest = hobb.getByTestId('check-line').nth(feedLinesBefore);
      await expect(newest).toBeVisible({ timeout: 15000 });
      await expect(newest.getByTestId('check-line-outcome')).toHaveCount(0);
      await expect(wheel.getByTestId('check-wheel-result')).toHaveCount(0);
      const spinningText = (await newest.textContent()) ?? '';
      await shot(testInfo, `02-bystander-wheel-spinning-${theme}.png`, hobb);

      const result = wheel.getByTestId('check-wheel-result');
      await expect(result).toBeVisible({ timeout: 25000 });
      const resultText = ((await result.textContent()) ?? '').trim();
      // The result shows in the feed once the wheel has landed.
      await expect(newest).toContainText(resultText.split('\n')[0].slice(0, 12), {
        timeout: 5000,
      });
      expect(spinningText).not.toContain(resultText.split('\n')[0].slice(0, 12));
      await shot(testInfo, `03-bystander-wheel-landed-${theme}.png`, hobb);

      // The Can kill mark sits on the same line as its result's name.
      const killRow = wheel.getByTestId('wheel-level-row').filter({ hasText: 'Can kill' }).first();
      if (await killRow.count()) {
        const nameBox = await killRow
          .getByText(/Critical Failure|Failure|Botch/)
          .first()
          .boundingBox();
        const markBox = await killRow.getByText('Can kill').boundingBox();
        expect(nameBox).not.toBeNull();
        expect(markBox).not.toBeNull();
        expect(Math.abs((markBox?.y ?? 0) - (nameBox?.y ?? 0))).toBeLessThan(8);
      }
    });

    test('the favor picker names its bonuses by size word, never a number', async ({
      browser,
    }, testInfo) => {
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await openPanel(page);
      await page.getByRole('button', { name: 'Call on favor' }).click();
      const bonuses = page.getByTestId('invocation-bonuses');
      await expect(bonuses).toBeVisible();
      const text = (await bonuses.textContent()) ?? '';
      expect(text).not.toMatch(/\+\d/);
      expect(text).toMatch(/bonus|none/);
      await shot(testInfo, `05-favor-picker-${theme}.png`, page);
    });

    test('a mission result names its outcome only after the wheel lands', async ({
      browser,
    }, testInfo) => {
      test.setTimeout(150_000);
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await page.getByRole('button', { name: 'Stories', exact: true }).click();
      const live = page
        .locator('[data-testid^="story-row-"]')
        .filter({ has: page.getByTestId('story-live-dot') })
        .first();
      await expect(live).toBeVisible({ timeout: 20000 });
      await live.getByRole('button').first().click();
      const options = page.getByTestId('beat-options');
      await expect(options).toBeVisible({ timeout: 30000 });
      await shot(testInfo, `06-mission-options-${theme}.png`, page);
      const rolled = page
        .getByTestId('beat-option')
        .filter({ has: page.getByTestId('difficulty-word') })
        .first();
      await rolled.getByRole('button').first().click();
      const result = page.getByTestId('beat-result');
      const wheel = wheelOf(page);
      // The wheel opens beside the answer; while it spins the card holds back the outcome name
      // and the story text, and Continue. An option with no wheel shows its result at once.
      await expect(result.or(wheel)).toBeVisible({ timeout: 40000 });
      const spun = await wheel
        .waitFor({ timeout: 8000 })
        .then(() => true)
        .catch(() => false);
      if (spun) {
        await expect(result.getByRole('button', { name: 'Continue' })).toHaveCount(0);
        await shot(testInfo, `07-mission-result-held-${theme}.png`, page);
        await expect(wheel.getByTestId('check-wheel-result')).toBeVisible({ timeout: 25000 });
        await shot(testInfo, `08-mission-wheel-landed-${theme}.png`, page);
        await page.keyboard.press('Escape');
      }
      testInfo.annotations.push({ type: 'the option spun a wheel', description: String(spun) });
      await expect(result.getByRole('button', { name: 'Continue' })).toBeVisible({
        timeout: 15000,
      });
      await shot(testInfo, `09-mission-result-shown-${theme}.png`, page);
    });

    test('the check called prompt lists no bare results', async ({ browser }, testInfo) => {
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      const sceneLink = page.locator('a[href^="/scenes/"]').first();
      await expect(sceneLink).toBeVisible({ timeout: 15000 });
      await sceneLink.click();
      const prompt = page.getByTestId('check-call-prompt-card');
      await expect(prompt).toBeVisible({ timeout: 20000 });
      await expect(prompt.getByText('calls for a check', { exact: false })).toBeVisible();
      await expect(prompt.getByText('Results')).toHaveCount(0);
      await expect(prompt.getByRole('button', { name: 'Roll', exact: true })).toBeVisible();
      await expect(prompt.getByRole('button', { name: 'Decline' })).toBeVisible();
      await shot(testInfo, `10-check-called-prompt-${theme}.png`, page);
    });

    test('a trap disarm toast waits for the wheel', async ({ browser }, testInfo) => {
      test.setTimeout(120_000);
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      const disarm = page.getByTestId('trap-disarm-1');
      await page.waitForTimeout(4000);
      // A trap a first run disarmed has no button; that run's frames are the evidence.
      test.skip((await disarm.count()) === 0, 'the trap was disarmed in an earlier theme');
      await expect(disarm).toBeVisible({ timeout: 20000 });
      await disarm.click();
      const wheel = wheelOf(page);
      await expect(wheel).toBeVisible({ timeout: 15000 });
      // While the wheel spins no toast names the result.
      await expect(page.locator('[data-sonner-toast]')).toHaveCount(0);
      await shot(testInfo, `11-trap-wheel-spinning-no-toast-${theme}.png`, page);
      await expect(wheel.getByTestId('check-wheel-result')).toBeVisible({ timeout: 25000 });
      // A disarm that sends a message toasts it now; one that sends none toasts nothing.
      const toasted = await page
        .locator('[data-sonner-toast]')
        .first()
        .waitFor({ timeout: 4000 })
        .then(() => true)
        .catch(() => false);
      testInfo.annotations.push({ type: 'toast after landing', description: String(toasted) });
      await shot(testInfo, `12-trap-wheel-landed-toast-${theme}.png`, page);
    });

    test('a social action shows its card titled with the action in the target picker', async ({
      browser,
    }, testInfo) => {
      const hobb = await signedInPage(browser, 'rt_hobb', theme);
      await enterGame(hobb, 'Hobb');
      const page = await signedInPage(browser, 'rt_mara', theme);
      await enterGame(page, 'Mara');
      await openPanel(page);
      await page.getByRole('button', { name: /^Persuade$/ }).click();
      await expect(page.getByText('Select target').first()).toBeVisible();
      await expect(page.locator('div.font-serif', { hasText: 'Persuade' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Hobb' })).toBeVisible();
      await page.waitForTimeout(800);
      await shot(testInfo, `04-social-target-picker-card-${theme}.png`, page);
    });
  });
}
