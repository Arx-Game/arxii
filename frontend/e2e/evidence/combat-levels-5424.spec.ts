import { test, expect, type Page } from '@playwright/test';

/**
 * Screens #5424 changed, against a live server (no mocked /api/**): `just shot --spec
 * e2e/evidence/combat-levels-5424.spec.ts --db rt_5424`, after
 * `integration_tests.live_seeds.seed_combat_levels_spec()` has run on that database.
 *
 * Expected, written from the issue before running:
 *  - Your turn panel: no strain slider or strain commitment anywhere. A dodge is set ("Dodge in
 *    place" pressed) and stays set after a full reload, because the stance is held across the
 *    fight. In a deadly fight, "No magic in defense" does not drop the stance at once: a dialog
 *    titled "Defend without magic in a deadly fight" asks first, with "Keep using magic" and
 *    "Defend without magic". "Keep using magic" closes it and leaves the dodge set; "Defend
 *    without magic" turns it off.
 *  - In the deadly fight, with no anima left, choosing the strike's enchantment shows the
 *    Soulfray warning, which reads "Chance of losing the character: N%." with N above 0 because
 *    the Fraying stage holds a row that can lose the character. A scene cast never shows this
 *    line: a scene cast is never lethal.
 *  - The scene action panel has no slider and no "Strain commitment" text on any action.
 *  - The technique builder's damage row has a "Size" select (Trace to Major) where the "Base
 *    dmg" and "x Intensity" number fields were.
 * The screenshots are the evidence; none of the tests casts or submits a round, so each can
 * run again on the same database.
 */

const PASSWORD = 'TestPass123!';
const FIGHT_ACCOUNT = 'e2e_test_account';
const FIGHT_CHARACTER = 'Strike Tester';
const SCENE_ACCOUNT = 'rt_5424_scene';
const STAFF_ACCOUNT = 'rt_5424_staff';
const SCENE_NAME = 'Shadows in the Hall';
const TECHNIQUE = 'Veil of Dusk';
const STRIKE_ENCHANTMENT = 'Wreathe the blade';
const SIZE_NAMES = [
  'Trace',
  'Tiny',
  'Slight',
  'Minor',
  'Small',
  'Moderate',
  'Sizable',
  'Large',
  'Major',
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

/** Enters the world as the fight's character and opens the Combat sidebar mode. */
async function openCombat(page: Page) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${FIGHT_CHARACTER}"], button[title="Switch to ${FIGHT_CHARACTER}"], ` +
        `button[title="${FIGHT_CHARACTER}"], button:has-text("${FIGHT_CHARACTER}")`
    )
    .first()
    .click({ timeout: 30000 });
  await page
    .getByRole('navigation', { name: 'Sidebar modes' })
    .getByRole('button', { name: 'Combat', exact: true })
    .click({ timeout: 30000 });
  await expect(page.getByTestId('your-turn-section')).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('dodge-plan')).toBeVisible({ timeout: 30000 });
}

async function openSceneCast(page: Page) {
  await logIn(page, SCENE_ACCOUNT);
  const id = await sceneId(page);
  await page.goto(`/scenes/${id}`);
  await page.locator('button:has(svg.lucide-swords)').click();
}

test.describe.configure({ mode: 'serial' });

test.describe('combat levels (#5424)', () => {
  test('Your turn has no strain controls, holds the dodge, and asks before dropping it', async ({
    page,
  }, testInfo) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width: 1500, height: 1100 });
    await logIn(page, FIGHT_ACCOUNT);
    await openCombat(page);

    const turn = page.getByTestId('your-turn-section');
    await expect(turn.getByRole('slider')).toHaveCount(0);
    await expect(turn.getByText('Strain commitment')).toHaveCount(0);

    // Set the dodge, then reload: the stance is held, so it is still set.
    const inPlace = page.getByTestId('dodge-in-place');
    await inPlace.click();
    await expect(inPlace).toHaveAttribute('aria-pressed', 'true');
    await page.reload();
    await openCombat(page);
    await expect(page.getByTestId('dodge-in-place')).toHaveAttribute('aria-pressed', 'true');
    await page.getByTestId('reactions').scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath('your-turn-dodge-set.png'), fullPage: true });
    await page
      .getByTestId('reactions')
      .screenshot({ path: testInfo.outputPath('your-turn-dodge-set-reactions.png') });

    // Dropping the stance in a deadly fight asks first.
    await page.getByTestId('dodge-off').click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Defend without magic in a deadly fight');
    await expect(dialog.getByRole('button', { name: 'Keep using magic' })).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Defend without magic' })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('dodge-stop-dialog.png') });

    // Keep using magic: the dialog closes and the dodge is still set.
    await dialog.getByRole('button', { name: 'Keep using magic' }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId('dodge-in-place')).toHaveAttribute('aria-pressed', 'true');

    // Defend without magic: the stance goes off. Put it back so the next run starts set.
    await page.getByTestId('dodge-off').click();
    await dialog.getByRole('button', { name: 'Defend without magic' }).click();
    await expect(page.getByTestId('dodge-off')).toHaveAttribute('aria-pressed', 'true', {
      timeout: 15000,
    });
    await page.getByTestId('reactions').scrollIntoViewIfNeeded();
    await page.screenshot({
      path: testInfo.outputPath('your-turn-dodge-stopped.png'),
      fullPage: true,
    });
    await page.getByTestId('dodge-in-place').click();
    await expect(page.getByTestId('dodge-in-place')).toHaveAttribute('aria-pressed', 'true', {
      timeout: 15000,
    });
  });

  test('the Soulfray warning shows the chance of losing the character', async ({
    page,
  }, testInfo) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1500, height: 1100 });
    await logIn(page, FIGHT_ACCOUNT);
    await openCombat(page);
    await page.getByTestId('leading-pick').click();
    const control = page.getByTestId('strike-control');
    await control
      .locator('[data-testid^="strike-enchant-"]', { hasText: STRIKE_ENCHANTMENT })
      .click();

    const gate = control.getByTestId('soulfray-accept-gate');
    await expect(gate).toBeVisible({ timeout: 15000 });
    await gate.scrollIntoViewIfNeeded();
    const chance = gate.getByTestId('soulfray-loss-chance');
    await expect(chance).toHaveText(/^Chance of losing the character: [1-9]\d*%\.$/);
    await page.screenshot({ path: testInfo.outputPath('soulfray-warning-loss-chance.png') });
    await control.screenshot({
      path: testInfo.outputPath('soulfray-warning-loss-chance-gate.png'),
    });
  });

  test('the scene action panel has no strain slider', async ({ page }, testInfo) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1440, height: 900 });
    await openSceneCast(page);
    await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByRole('slider')).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath('action-panel-open.png') });

    await page.getByRole('button', { name: /Cast/ }).click();
    await page
      .locator('#cast-section')
      .getByRole('button', { name: new RegExp(TECHNIQUE) })
      .first()
      .click();
    await expect(page.getByRole('button', { name: new RegExp(`^Cast ${TECHNIQUE}$`) })).toBeVisible(
      { timeout: 15000 }
    );
    await expect(page.getByRole('slider')).toHaveCount(0);
    await expect(page.getByText('Strain commitment')).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath('action-panel-cast-card.png') });
  });

  test('the technique builder offers a damage size, not budget numbers', async ({
    page,
  }, testInfo) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1440, height: 1100 });
    await logIn(page, STAFF_ACCOUNT);
    await page.goto('/techniques/build');
    await expect(page.locator('#tech-gift')).toBeVisible({ timeout: 30000 });

    const section = page.getByText('Damage Profiles', { exact: true }).locator('xpath=../..');
    await section.getByRole('button', { name: '+ Add' }).click();
    await expect(section.getByText('Size', { exact: true })).toBeVisible();
    await expect(section.getByText('Base dmg')).toHaveCount(0);
    await expect(section.getByText('×Intensity')).toHaveCount(0);
    const size = section.getByRole('combobox').nth(1);
    await expect(size).toHaveText('Large');
    await section.scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath('builder-damage-size.png') });

    await size.click();
    for (const name of SIZE_NAMES) {
      await expect(page.getByRole('option', { name, exact: true })).toBeVisible();
    }
    await page.screenshot({ path: testInfo.outputPath('builder-damage-size-open.png') });
    await page.getByRole('option', { name: 'Minor', exact: true }).click();
    await expect(size).toHaveText('Minor');
  });
});
