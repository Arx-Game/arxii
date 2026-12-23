import { test, expect, type Page } from '@playwright/test';

/**
 * Anima blocks lethal damage (#5664), against a live server with nothing mocked. Staff press
 * the default-rows button, then a GM resolves rounds of a fight in which an ogre's club is
 * bigger than the health Ysmay Vale has left. Every roll is the game's own: none is forced.
 *
 * Expected, from the spec's rules 1 to 4 and call 23, written before the first run:
 *  - The button lists three groups about anima. Pressed together, they are gone from the page.
 *  - A blow that leaves Ysmay above 0 health costs no anima and shows no line about anima.
 *  - A blow that takes her past 0 shows one line, and only then: "Your anima blocks N damage.
 *    Cost: M anima." or "Your anima blocks no damage." The anima bar falls by exactly M.
 *  - Of L lethal damage, blocked and cost are one of: all for 2, 5 or 10 anima in 10 (L known
 *    from the bar), half for 10 in 10, or nothing for nothing. Never more anima than she had.
 *  - If all of it was blocked her health bar reads 0, not below. Every blow leaves an injury.
 */

const PASSWORD = 'TestPass123!';
const PLAYER = 'e2e_test_account';
const STAFF = 'rt_5664_gm';
const CHARACTER = 'Ysmay Vale';
const SCENE = 'The Gatehouse Falls';
const GROUPS = ['Anima pools', 'Anima ritual percentages', 'Anima against lethal damage'];

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 20000 });
}

async function openCombat(page: Page) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${CHARACTER}"], button[title="Switch to ${CHARACTER}"], ` +
        `button[title="${CHARACTER}"], button:has-text("${CHARACTER}")`
    )
    .first()
    .click({ timeout: 30000 });
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click({ timeout: 30000 });
  await expect(page.getByTestId('vital-pools-section')).toBeVisible({ timeout: 30000 });
}

/** What each bar reads, "75 / 100". */
async function bars(page: Page): Promise<{ health: string; anima: string }> {
  const text = await page.getByTestId('vital-pools-section').innerText();
  const read = (label: string) => new RegExp(`${label}\\s+(-?\\d+ / \\d+)`).exec(text)?.[1] ?? '?';
  return { health: read('Health'), anima: read('Anima') };
}

test.describe.configure({ mode: 'serial' });

test('staff press the button for the three anima groups', async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1300, height: 1000 });
  await logIn(page, STAFF);
  await page.goto('/admin/_default_rows/');
  // A group whose rows all exist is not listed, so tick the ones that are.
  let ticked = 0;
  for (const group of GROUPS) {
    const box = page.getByRole('checkbox', { name: new RegExp(`^${group}`) });
    if ((await box.count()) === 0) continue;
    await box.check();
    await box.scrollIntoViewIfNeeded();
    ticked += 1;
  }
  if (ticked > 0) {
    await page.screenshot({ path: testInfo.outputPath('button-ticked.png') });
    await page.getByRole('button', { name: 'Make the ticked groups' }).click();
    await expect(page.locator('.messagelist')).toBeVisible({ timeout: 30000 });
    console.log('PRESSED', (await page.locator('.messagelist').innerText()).trim());
  }
  await expect(page.getByRole('checkbox', { name: new RegExp(`^${GROUPS[2]}`) })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('button-pressed.png') });
});

test('a fight goes on past 0 health', async ({ browser }, testInfo) => {
  test.setTimeout(600_000);
  const options = { viewport: { width: 1500, height: 1200 } };
  const player = await (await browser.newContext(options)).newPage();
  const gm = await (await browser.newContext(options)).newPage();
  await logIn(player, PLAYER);
  await logIn(gm, STAFF);
  await openCombat(player);

  const res = await gm.request.get(`/api/scenes/?search=${encodeURIComponent(SCENE)}`);
  const { results } = (await res.json()) as { results: { id: number; name: string }[] };
  const scene = results.find((row) => row.name === SCENE);
  if (!scene) throw new Error(`${SCENE} is not in the scene list`);
  await gm.goto(`/scenes/${scene.id}`);
  await gm.getByRole('tab', { name: 'GM', exact: true }).click({ timeout: 30000 });

  const begin = gm.getByTestId('begin-round-btn');
  const resolve = gm.getByTestId('resolve-round-btn');
  let before = await bars(player);
  let linesSeen = 0;
  for (let round = 1; round <= 14; round += 1) {
    // A fight that has ended shows neither button.
    const open = await begin
      .or(resolve)
      .first()
      .waitFor({ state: 'visible', timeout: 15000 })
      .then(() => true)
      .catch(() => false);
    if (!open) break;
    if (await begin.isVisible()) await begin.click();
    await resolve.click({ timeout: 30000 });
    await player.waitForTimeout(4000);
    const after = await bars(player);
    const lines = await player.getByText(/Your anima blocks/).allInnerTexts();
    const conditions = await player
      .getByText(/^(Unconscious|Bleeding Out|Soulfray|Dead)$/)
      .allInnerTexts();
    console.log(
      JSON.stringify({
        round,
        before,
        after,
        anima: [...new Set(lines)],
        conditions: [...new Set(conditions)],
      })
    );
    if (lines.length > 0)
      await player
        .getByText(/Your anima blocks/)
        .last()
        .scrollIntoViewIfNeeded();
    await player
      .getByTestId('vital-pools-section')
      .scrollIntoViewIfNeeded()
      .catch(() => undefined);
    await player.screenshot({
      path: testInfo.outputPath(`round-${String(round).padStart(2, '0')}.png`),
    });
    before = after;
    linesSeen = Math.max(linesSeen, lines.length);
  }
  // The fight always goes past 0, so a run with no line means anima did nothing.
  expect(linesSeen).toBeGreaterThan(0);
  console.log('FEED', await player.locator('main').innerText());
});
