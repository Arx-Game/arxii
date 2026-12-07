import { test, expect, type Page } from '@playwright/test';

/**
 * Screens #5424 changed, against a live server (no mocked /api/**): `just shot --spec
 * e2e/evidence/combat-levels-5424.spec.ts --db rt_5424`, after
 * `integration_tests.live_seeds.seed_combat_levels_spec()` has run on that database.
 *
 * Expected, written from the issue before running:
 *  - Your turn panel: no strain slider or strain commitment anywhere. A dodge is set ("Dodge in
 *    place" pressed) and stays set after a full reload, because the stance is held across the
 *    fight. She knows Blink Step, a magic way to defend, so "No magic in defense" shows. In
 *    this deadly fight pressing it first asks "Defend without magic in a deadly fight":
 *    "Keep using magic" leaves the dodge set, and "Defend without magic" turns magic off,
 *    which a reload still shows. (A character with no magic way to defend is shown neither
 *    control; the dodging journey checks the payload that decides it.)
 *  - In the deadly fight, with no anima left, choosing the strike's enchantment shows the
 *    Soulfray warning, which reads "Warning: risk of character loss" because a quarter of the
 *    Fraying stage's pool can lose the character (under half, so not the HIGH line). A scene
 *    cast never shows this line: a scene cast is never lethal.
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

    // Turning magic off in a deadly fight asks first; backing out keeps the dodge as it was.
    const off = page.getByTestId('dodge-off');
    await off.click();
    const dialog = page.getByTestId('dodge-drop-confirm');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Defend without magic in a deadly fight');
    await expect(dialog).toContainText(
      "Your magic won't help you defend until you turn it on again."
    );
    await expect(dialog).not.toContainText('Attacks that land');
    // Shot once the dialog has finished fading in, so its resting colours are what is seen.
    await expect(dialog).toHaveCSS('opacity', '1');
    await page.screenshot({ path: testInfo.outputPath('dodge-stop-dialog.png') });
    await dialog.getByRole('button', { name: 'Keep using magic' }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId('dodge-in-place')).toHaveAttribute('aria-pressed', 'true');

    // Confirming turns magic off, and a reload still shows it off.
    await off.click();
    await page.getByTestId('dodge-drop-confirm-action').click();
    await expect(page.getByTestId('dodge-drop-confirm')).toHaveCount(0);
    await page.reload();
    await openCombat(page);
    await expect(page.getByTestId('dodge-off')).toHaveAttribute('aria-pressed', 'true');
    await page
      .getByTestId('reactions')
      .screenshot({ path: testInfo.outputPath('your-turn-magic-off-reactions.png') });
  });

  test('the Soulfray warning names the risk of losing the character', async ({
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
    await expect(gate.getByTestId('soulfray-loss-risk')).toHaveText(
      'Warning: risk of character loss'
    );
    await page.screenshot({ path: testInfo.outputPath('soulfray-warning-loss-risk.png') });
    await control.screenshot({
      path: testInfo.outputPath('soulfray-warning-loss-risk-gate.png'),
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
