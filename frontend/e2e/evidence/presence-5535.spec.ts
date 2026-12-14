import { test, expect, type Page } from '@playwright/test';

/**
 * Screens #5534 changed (a hidden character is always shown as a nameless presence, and a
 * hider can let someone see them), against a live server (no mocked /api/**). Run
 * `integration_tests.live_seeds.seed_presence_spec()` on the database first, then
 * `just shot --spec e2e/evidence/presence-5535.spec.ts --db <db>`.
 *
 * The seed puts Ysmay Arden (`rt_5535_watcher`) and Hobb Rook (`rt_5535_hider`) in the
 * Lantern Taproom, where the public scene "Quiet Hour at the Lantern" runs and Ysmay has
 * posed once. Hobb is sneaking.
 *
 * Expected, written from the PR body before running:
 *  1. Scene page, signed in as Ysmay: under the scene header, a row with an eye-off icon
 *     reading "Unseen presence" and a Report button. Hobb's name appears nowhere on the page.
 *  2. Room panel in the game, signed in as Ysmay: the characters list holds the same
 *     "Unseen presence" row, and Hobb is not listed.
 *  3. Signed in as Hobb, who is hidden: his own room panel shows no "Unseen presence" row
 *     (the marker means someone is hidden from you), and on the scene page the persona menu
 *     opened on Ysmay's pose offers "Let them see you". The spec does not click it, so it
 *     can run again.
 * The screenshots are the evidence: one named PNG per screen state.
 */

const PASSWORD = 'TestPass123!';
const WATCHER_ACCOUNT = 'rt_5535_watcher';
const WATCHER = 'Ysmay Arden';
const HIDER_ACCOUNT = 'rt_5535_hider';
const HIDER = 'Hobb Rook';
const SCENE_NAME = 'Quiet Hour at the Lantern';
const ROOM_NAME = 'The Lantern Taproom';
const POSE = 'Ysmay wipes down the bar and listens to the rain.';
const MARKER = 'Unseen presence';
const REVEAL = 'Let them see you';

test.use({ viewport: { width: 1440, height: 1000 } });

async function signIn(page: Page, username: string): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function openScene(page: Page): Promise<void> {
  const res = await page.request.get(`/api/scenes/?search=${encodeURIComponent(SCENE_NAME)}`);
  expect(res.ok()).toBe(true);
  const body = (await res.json()) as { results?: { id: number; name: string }[] };
  const scene = (body.results ?? []).find((row) => row.name === SCENE_NAME);
  expect(scene, `${SCENE_NAME} is running (was the seed run?)`).toBeTruthy();
  await page.goto(`/scenes/${scene!.id}`);
  await expect(page.getByText(POSE).first()).toBeVisible({ timeout: 30000 });
}

test('scene page shows the nameless marker', async ({ page }, testInfo) => {
  await signIn(page, WATCHER_ACCOUNT);
  await openScene(page);
  const marker = page.getByTestId('scene-unseen-presence');
  await expect(marker).toBeVisible({ timeout: 30000 });
  await expect(marker).toContainText(MARKER);
  await expect(page.locator('body')).not.toContainText(HIDER);
  await page.screenshot({ path: testInfo.outputPath('1-scene-page-marker.png'), fullPage: true });
});

test('room panel shows the nameless marker', async ({ page }, testInfo) => {
  await signIn(page, WATCHER_ACCOUNT);
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${WATCHER}"], button[title="Switch to ${WATCHER}"], ` +
        `button[title="${WATCHER}"]`
    )
    .first()
    .click({ timeout: 30000 });
  const row = page.getByTestId('unseen-presence-row').first();
  await expect(row).toBeVisible({ timeout: 30000 });
  await expect(row).toContainText(MARKER);
  await expect(page.locator('body')).not.toContainText(HIDER);
  await page.screenshot({ path: testInfo.outputPath('2-room-panel-marker.png'), fullPage: true });
});

test('a hidden viewer is offered Let them see you', async ({ page }, testInfo) => {
  await signIn(page, HIDER_ACCOUNT);
  // The menu offers the reveal only to a hider standing in the room, so enter the world first.
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${HIDER}"], button[title="Switch to ${HIDER}"], ` +
        `button[title="${HIDER}"]`
    )
    .first()
    .click({ timeout: 30000 });
  // The marker means someone is hidden from you: the hider is never shown his own.
  await expect(page.getByText(ROOM_NAME).first()).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('unseen-presence-row')).toHaveCount(0);
  await openScene(page);
  const pose = page.getByTestId('pose-unit').filter({ hasText: POSE }).first();
  await expect(pose).toBeVisible({ timeout: 30000 });
  await pose.getByTestId('pose-avatar').getByRole('button').click();
  const menu = page.getByRole('menu').first();
  await expect(menu).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: REVEAL })).toBeVisible({ timeout: 30000 });
  // The menu opens near the page foot, so a full-page shot clips it; shoot the menu itself.
  await menu.getByRole('menuitem', { name: REVEAL }).scrollIntoViewIfNeeded();
  await menu.screenshot({ path: testInfo.outputPath('3-persona-menu-reveal.png') });
});
