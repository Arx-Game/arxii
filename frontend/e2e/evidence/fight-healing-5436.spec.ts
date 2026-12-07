import { test, expect, type Locator, type Page } from '@playwright/test';

/**
 * Screens #5436 changed, against a live server (no mocked /api/**): `just shot --spec
 * e2e/evidence/fight-healing-5436.spec.ts --db rt_5436`, after
 * `integration_tests.live_seeds.seed_fight_healing_spec()` has run on that database.
 *
 * Expected, written from the spec and the demo before running:
 *  - Your turn, round 3 of the fight: picking the healing technique "Field Mend" and then the
 *    ally "Brannoch Vale" opens a wound list under the target, headed "Wound to mend", with
 *    four rows, major wounds first, each with a radio dot at the left, the name over
 *    "Round N · Size N", and at the right a bold number over "can still heal":
 *      "Major wound",       "Round 2 · Size 45",  33
 *      "Major wound",       "Round 2 · Size 41",  30
 *      "Round 1 injuries",  "Round 1 · Size 21",  14
 *      "Round 3 injuries",  "Round 3 · Size 8",   "Heals next round"  (disabled, empty bar)
 *    The first row is shown as picked (dot filled) before anything is clicked, because a heal
 *    with no wound named mends the wound with the most left to heal (the 33). The rail is
 *    scrolled so the whole list and the Submit declarations button are in frame. No condition name shows
 *    anywhere in the list. Picking the "Round 1 injuries" row marks it picked, and declaring
 *    sends it. After a full reload the declaration is still held; picking the technique and the
 *    ally again shows the "Round 1 injuries" row still picked, not the 33.
 *  - Scene Treat panel, signed in as Brin Ashdale (not in the fight, so a scene Treat is not
 *    refused): the persona menu on Brannoch Vale offers "Treat", and its dialog lists one row
 *    headed "Treat Brannoch Vale with <treatment>", then one pickable row per open wound with
 *    the same figures as the picker (33, 30 and 14; the round 3 wound is still filling and is
 *    not offered), the same wound names, and no condition name. The 33 row is picked, picking
 *    another row moves the pick, and one "Offer treatment" button sits under the list.
 * The screenshots are the evidence. Nothing here resolves a round, so each test can run again on
 * the same database (the seed puts the fight back at round 3 with nothing declared).
 */

const PASSWORD = 'TestPass123!';
const HEALER_ACCOUNT = 'e2e_test_account';
const HEALER_CHARACTER = 'Strike Tester';
const SCENE_ACCOUNT = 'rt_5436_scene';
const ALLY = 'Brannoch Vale';
const SCENE_NAME = 'Skirmish at the Steading';
const TECHNIQUE = 'Field Mend';
/** The condition the seeded treatment targets; a wound never shows it. */
const CONDITION_NAME = 'Field wound';

/** The four wounds as the demo lists them, in the order the list shows them. */
const WOUNDS = [
  { name: 'Major wound', detail: 'Round 2 · Size 45', amount: '33' },
  { name: 'Major wound', detail: 'Round 2 · Size 41', amount: '30' },
  { name: 'Round 1 injuries', detail: 'Round 1 · Size 21', amount: '14' },
  { name: 'Round 3 injuries', detail: 'Round 3 · Size 8', amount: 'Heals next round' },
];

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function sceneId(page: Page): Promise<number> {
  const res = await page.request.get(`/api/scenes/?search=${encodeURIComponent(SCENE_NAME)}`);
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as { results?: { id: number; name: string }[] };
  const scene = (body.results ?? []).find((row) => row.name === SCENE_NAME);
  expect(scene, `${SCENE_NAME} is running`).toBeTruthy();
  return scene!.id;
}

/** Enters the world as the healer and opens the Combat sidebar mode. */
async function openCombat(page: Page) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${HEALER_CHARACTER}"], button[title="Switch to ${HEALER_CHARACTER}"], ` +
        `button[title="${HEALER_CHARACTER}"], button:has-text("${HEALER_CHARACTER}")`
    )
    .first()
    .click({ timeout: 30000 });
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click({ timeout: 30000 });
  await expect(page.getByTestId('your-turn-section')).toBeVisible({ timeout: 30000 });
}

/** Picks the healing technique, then the ally, and returns the wound list that opens. */
async function pickHealAndAlly(page: Page): Promise<Locator> {
  const turn = page.getByTestId('your-turn-section');
  // The focused action card is the first place the technique is offered.
  await turn
    .getByRole('button', { name: TECHNIQUE, exact: true })
    .first()
    .click({ timeout: 30000 });
  await page
    .getByTestId('combatant-target-picker')
    .getByRole('button', { name: ALLY })
    .first()
    .click({ timeout: 30000 });
  const picker = page.getByTestId('wound-picker');
  await expect(picker).toBeVisible({ timeout: 30000 });
  await picker.scrollIntoViewIfNeeded();
  return picker;
}

/** The row of the list whose second line reads `detail`. */
function rowWith(list: Locator, detail: string): Locator {
  return list.getByRole('button').filter({ hasText: detail });
}

/**
 * Scrolls the combat rail so the whole wound list and the Submit declarations button are in
 * frame, then checks both are inside the viewport so the screenshot shows them.
 */
async function frameListAndSubmit(page: Page, picker: Locator) {
  const submit = page.getByTestId('submit-declarations-btn');
  await submit.evaluate((el) => el.scrollIntoView({ block: 'end' }));
  await expect(picker.getByRole('button').first()).toBeInViewport();
  await expect(picker.getByRole('button').last()).toBeInViewport();
  await expect(submit).toBeInViewport();
}

test.describe.configure({ mode: 'serial' });

test.describe('fight healing (#5436)', () => {
  test('a heal aimed at an ally lists the ally wounds, and the picked wound is kept', async ({
    page,
  }, testInfo) => {
    test.setTimeout(240_000);
    await page.setViewportSize({ width: 1500, height: 1300 });
    await logIn(page, HEALER_ACCOUNT);
    await openCombat(page);

    const picker = await pickHealAndAlly(page);
    await expect(picker.getByText('Wound to mend', { exact: true })).toBeVisible();
    const rows = picker.getByRole('button');
    await expect(rows).toHaveCount(WOUNDS.length);
    for (const [index, wound] of WOUNDS.entries()) {
      const row = rows.nth(index);
      await expect(row).toContainText(wound.name);
      await expect(row).toContainText(wound.detail);
      await expect(row.getByText(wound.amount, { exact: true })).toBeVisible();
    }
    // Each open row says what a heal can still do; the waiting row says it heals next round.
    for (const index of [0, 1, 2]) await expect(rows.nth(index)).toContainText('can still heal');
    // The round 3 wound is still filling: listed, and cannot be picked.
    await expect(rowWith(picker, 'Size 8')).toBeDisabled();
    for (const index of [0, 1, 2]) await expect(rows.nth(index)).toBeEnabled();
    // Nothing is picked yet, so the row a bare heal mends (the 33) is shown as picked.
    await expect(rows.nth(0)).toHaveAttribute('aria-pressed', 'true');
    // No condition name anywhere in the list or the turn.
    await expect(picker).not.toContainText(CONDITION_NAME);
    await expect(page.getByTestId('your-turn-section')).not.toContainText(CONDITION_NAME);
    await frameListAndSubmit(page, picker);
    await page.screenshot({ path: testInfo.outputPath('wound-list-opened.png'), fullPage: true });

    // Pick the round 1 injuries row and declare the heal.
    const roundOne = rowWith(picker, 'Size 21');
    await roundOne.click();
    await expect(roundOne).toHaveAttribute('aria-pressed', 'true');
    await expect(rows.nth(0)).toHaveAttribute('aria-pressed', 'false');
    await frameListAndSubmit(page, picker);
    await page.screenshot({
      path: testInfo.outputPath('wound-round-1-picked.png'),
      fullPage: true,
    });

    await page.getByTestId('submit-declarations-btn').click();
    await expect(page.getByTestId('ready-badge')).toBeVisible({ timeout: 30000 });
    await page.getByTestId('ready-badge').scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath('heal-declared.png'), fullPage: true });

    // After a reload the declaration is held, and picking the heal and the ally again shows the
    // round 1 row still picked, not the largest wound.
    await page.reload();
    await openCombat(page);
    const again = await pickHealAndAlly(page);
    await expect(rowWith(again, 'Size 21')).toHaveAttribute('aria-pressed', 'true');
    await expect(rowWith(again, 'Size 45')).toHaveAttribute('aria-pressed', 'false');
    await frameListAndSubmit(page, again);
    await page.screenshot({
      path: testInfo.outputPath('wound-round-1-kept-after-reload.png'),
      fullPage: true,
    });
  });

  test('the scene Treat dialog lists one row per open wound', async ({ page }, testInfo) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await logIn(page, SCENE_ACCOUNT);
    const id = await sceneId(page);
    await page.goto(`/scenes/${id}`);

    const pose = page.locator(`[data-testid="pose-unit"][data-persona-name="${ALLY}"]`).first();
    await expect(pose).toBeVisible({ timeout: 20000 });
    await pose.getByTestId('pose-avatar').getByRole('button').click();
    const menu = page.getByRole('menu').first();
    await expect(menu).toBeVisible();
    // The server's answer is in once the Identify row shows, so Treat is read once it is final.
    await expect(menu.getByText('Identify', { exact: true })).toBeVisible();
    const treat = menu.getByRole('menuitem', { name: /^Treat/ });
    await expect(treat).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('persona-menu-treat.png'), fullPage: true });
    await treat.click();

    const dialog = page.getByRole('dialog', { name: `Offer treatment to ${ALLY}` });
    await expect(dialog).toBeVisible();
    const open = WOUNDS.slice(0, 3);
    const rows = dialog.locator('[data-testid^="treat-wound-"]');
    await expect(rows).toHaveCount(open.length, { timeout: 15000 });
    await expect(dialog.getByText(new RegExp(`^Treat ${ALLY} with `))).toBeVisible();
    for (const [index, wound] of open.entries()) {
      const row = rows.nth(index);
      await expect(row).toContainText(wound.name);
      await expect(row).toContainText(wound.detail);
      await expect(row.getByText(wound.amount, { exact: true })).toBeVisible();
      await expect(row).toContainText('can still heal');
    }
    // The wound with the most left is picked; picking another row moves the pick.
    await expect(rows.nth(0)).toHaveAttribute('aria-pressed', 'true');
    await rows.nth(2).click();
    await expect(rows.nth(2)).toHaveAttribute('aria-pressed', 'true');
    await expect(rows.nth(0)).toHaveAttribute('aria-pressed', 'false');
    await expect(dialog.getByRole('button', { name: 'Offer treatment', exact: true })).toHaveCount(
      1
    );
    // The round 3 wound is still filling, so no heal is offered for it.
    await expect(dialog).not.toContainText('Size 8');
    await expect(dialog).not.toContainText(CONDITION_NAME);
    await page.screenshot({ path: testInfo.outputPath('treat-dialog-wounds.png'), fullPage: true });
  });
});
