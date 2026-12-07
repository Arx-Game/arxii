import { readFileSync } from 'node:fs';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Real-browser evidence for #5412 (a target's consent settings bind social actions), against a
 * live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/consent-binds-5412.spec.ts` on the `rt_5412` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_consent_binds_spec` writes. The coordinator
 * writes its result as JSON to the file named by CONSENT_BINDS_SEED (default
 * /tmp/consent-binds-seed.json) before the run.
 *
 * The scene is The Lantern: Hobb (the account the tool signs in), Ysmay, Wat and Tam, one pose
 * each. Wat is a player character and Tam is a Story NPC. Ysmay's Romantic group is her
 * whitelist alone with Wat on it and Hobb not; every other setting of hers is a default.
 *
 * What is expected comes from the approved rules, not from what the page prints:
 *
 * - A closed action is absent from the sender's menu for that target, never present and grey.
 *   Hobb's menu for Ysmay lists no Flirt and no Seduce, and lists Intimidate, Persuade and
 *   Deceive because antagonism is open until a player closes it. No menu lists a Boon ask.
 * - Wat and Tam are open to Hobb: their menus list Flirt and Seduce. A Story NPC has no
 *   settings to read.
 * - A request a target's settings close is refused with the one neutral line
 *   "<name> is not receptive." and writes no request.
 * - The Privacy page shows what her settings are: Romantic is the whitelist mode with Wat on
 *   it, Hostile and Theft & Antagonism read as their own defaults, and a blacklist control
 *   stands under Romantic because the blacklist refuses in every mode.
 * - Nothing waits for Ysmay to answer, because the refused request was never opened.
 *
 * The menu opens from the pose line's avatar on the scene page with a left click: a pose line
 * leaves the right button to its sorting menu (`contextMenu: false` in PoseUnit), so there is
 * no right-click menu on this page.
 *
 * One named PNG per numbered step is written to the test's own output folder, which
 * `just shot` lists when the run ends.
 */

interface Character {
  name: string;
  character_id: number;
  persona_id: number;
  username: string;
}

interface Seed {
  scene_id: number;
  password: string;
  hobb: Character;
  ysmay: Character;
  wat: Character;
  tam: Character;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.CONSENT_BINDS_SEED ?? '/tmp/consent-binds-seed.json', 'utf8')
  ) as Seed;
}

const VIEWPORT = { width: 1440, height: 900 };
const ANTAGONISM_OPEN = ['Intimidate', 'Persuade', 'Deceive'];
const ROMANTIC = ['Flirt', 'Seduce'];

test.describe.configure({ mode: 'serial' });

async function signIn(browser: Browser, username: string, password: string): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

/** Print what the page showed, so the report quotes readings and not assertions. */
function seen(label: string, value: unknown): void {
  console.log(`[seen] ${label}: ${JSON.stringify(value)}`);
}

async function menuItems(menu: Locator): Promise<string[]> {
  const texts = await menu.getByRole('menuitem').allInnerTexts();
  return texts.map((text) => text.replace(/\s+/g, ' ').trim());
}

async function shot(testInfo: TestInfo, name: string, page: Page) {
  await page.screenshot({ path: testInfo.outputPath(name), fullPage: true });
}

/** The scene page, with the pose line of `name` showing. */
async function openScene(page: Page, seed: Seed, name: string): Promise<void> {
  await page.goto(`/scenes/${seed.scene_id}`);
  await expect(poseOf(page, name)).toBeVisible({ timeout: 20000 });
}

function poseOf(page: Page, name: string): Locator {
  return page.locator(`[data-testid="pose-unit"][data-persona-name="${name}"]`).first();
}

/**
 * Open the persona menu on `name`'s pose avatar and wait until the server's answer is in: the
 * Identify row is on every loaded menu of a person in the room, so a menu still reading
 * "Loading..." cannot pass the absence checks by being empty.
 */
async function openMenuOn(page: Page, name: string): Promise<Locator> {
  await poseOf(page, name).getByTestId('pose-avatar').getByRole('button').click();
  const menu = page.getByRole('menu').first();
  await expect(menu).toBeVisible();
  await expect(menu.getByText('Identify', { exact: true })).toBeVisible();
  return menu;
}

async function closeMenu(page: Page): Promise<void> {
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0);
}

async function expectListed(menu: Locator, names: string[]): Promise<void> {
  for (const name of names) {
    await expect(menu.getByText(name, { exact: true }).first()).toBeVisible();
  }
}

async function expectAbsent(menu: Locator, names: string[]): Promise<void> {
  for (const name of names) {
    await expect(menu.getByText(name, { exact: true })).toHaveCount(0);
  }
}

test('Hobb: the menu and the action panel honour Ysmay settings', async ({ browser }, testInfo) => {
  test.setTimeout(150_000);
  const seed = readSeed();
  const { hobb, ysmay, wat, tam } = seed;
  const page = await signIn(browser, hobb.username, seed.password);
  // Tall enough that the whole menu, and the toast at the foot of the window, are in the picture.
  await page.setViewportSize({ width: 1440, height: 2200 });
  await openScene(page, seed, ysmay.name);

  // 1. Ysmay closed Romantic to everyone but her whitelist, and Hobb is not on it.
  let menu = await openMenuOn(page, ysmay.name);
  await expectListed(menu, ANTAGONISM_OPEN);
  await expectAbsent(menu, ROMANTIC);
  await expect(menu.getByText(/Boon/)).toHaveCount(0);
  seen('Hobb menu on Ysmay', await menuItems(menu));
  await shot(testInfo, '01-hobb-menu-on-ysmay.png', page);
  await closeMenu(page);

  // 2. Wat has changed nothing, so the same two actions are open on Wat.
  menu = await openMenuOn(page, wat.name);
  await expectListed(menu, ROMANTIC);
  await expect(menu.getByText(/Boon/)).toHaveCount(0);
  seen('Hobb menu on Wat', await menuItems(menu));
  await shot(testInfo, '02-hobb-menu-on-wat.png', page);
  await closeMenu(page);

  // 3. Tam is a Story NPC with no settings to read.
  menu = await openMenuOn(page, tam.name);
  await expectListed(menu, ROMANTIC);
  await expect(menu.getByText(/Boon/)).toHaveCount(0);
  seen('Hobb menu on Tam', await menuItems(menu));
  await shot(testInfo, '03-hobb-menu-on-tam.png', page);
  await closeMenu(page);

  // 4. The action panel still offers Flirt; sending it at Ysmay is refused with the one line.
  await page.locator('.play-action-fab button').first().click();
  await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: /^Flirt\b/ }).click();
  const picker = page
    .locator('[data-radix-popper-content-wrapper]')
    .filter({ has: page.getByText('Select target', { exact: true }) });
  await expect(picker).toBeVisible();
  await picker.getByRole('button', { name: ysmay.name, exact: true }).click();
  const refusal = page
    .locator('[data-sonner-toast]')
    .getByText(`${ysmay.name} is not receptive.`, { exact: true });
  await expect(refusal).toBeVisible();
  seen('toasts after Flirt at Ysmay', await page.locator('[data-sonner-toast]').allInnerTexts());
  // Nothing was opened: no success toast, and Hobb's own request list for the scene is empty.
  await expect(page.locator('[data-sonner-toast][data-type="success"]')).toHaveCount(0);
  await expect(page.getByText(/You move to/)).toHaveCount(0);
  // The toast slides in; the picture waits until it has come to rest.
  await page
    .locator('[data-sonner-toast]')
    .first()
    .evaluate((toast) => Promise.all(toast.getAnimations().map((animation) => animation.finished)));
  await shot(testInfo, '04-panel-flirt-ysmay-refused.png', page);
  const sent = await page.request.get(`/api/action-requests/?scene=${seed.scene_id}`);
  expect(sent.ok()).toBe(true);
  const sentBody = (await sent.json()) as { results: unknown[] };
  seen('Hobb action requests in the scene', { status: sent.status(), results: sentBody.results });
  expect(sentBody.results).toHaveLength(0);
});

test('Ysmay: her Privacy page shows her settings and no request waits for her', async ({
  browser,
}, testInfo) => {
  test.setTimeout(150_000);
  const seed = readSeed();
  const { ysmay, wat, hobb } = seed;
  const page = await signIn(browser, ysmay.username, seed.password);

  // 5. The Privacy page for Ysmay's character.
  await page.goto('/profile/privacy');
  await page.getByRole('combobox').filter({ hasText: 'Select tenure' }).click();
  await page.getByRole('option', { name: new RegExp(ysmay.name) }).click();
  const row = (category: string): Locator =>
    page.getByTestId('category-row').filter({ has: page.getByText(category, { exact: true }) });

  const romantic = row('Romantic');
  await expect(romantic).toBeVisible({ timeout: 15000 });
  // Whitelist mode, with Wat on the list and Hobb not.
  await expect(romantic.getByRole('combobox')).toHaveText('Allowlist only');
  await expect(
    romantic.getByRole('button', { name: new RegExp(`Remove .*${wat.name}.* from allowlist`) })
  ).toBeVisible();
  await expect(romantic.getByRole('button', { name: new RegExp(hobb.name) })).toHaveCount(0);
  // The blacklist refuses in every mode, so its control shows although the mode is not the
  // blacklist mode.
  await expect(romantic.getByPlaceholder('Search character to bar...')).toBeVisible();
  // Groups she never set read as their own default.
  await expect(row('Hostile').getByRole('combobox')).toHaveText(
    'Default (Everyone except blacklist)'
  );
  await expect(row('Theft & Antagonism').getByRole('combobox')).toHaveText(
    'Default (Friends + whitelist)'
  );
  for (const category of ['Romantic', 'Hostile', 'Theft & Antagonism', 'All Antagonism']) {
    seen(`Privacy row ${category}`, await row(category).getByRole('combobox').first().innerText());
  }
  seen(
    'Romantic allowlist chips',
    await romantic
      .getByRole('button', { name: /from allowlist/ })
      .evaluateAll((nodes) => nodes.map((node) => node.getAttribute('aria-label')))
  );
  await romantic.scrollIntoViewIfNeeded();
  await shot(testInfo, '05-ysmay-privacy-page.png', page);

  // 6. The scene's pending list for Ysmay is empty: the refused Flirt was never opened.
  const pending = page.waitForResponse(
    (response) =>
      response.request().method() === 'GET' &&
      response.url().includes('/api/action-requests/') &&
      response.url().includes(`scene=${seed.scene_id}`) &&
      response.url().includes('status=pending') &&
      response.url().includes('role=incoming')
  );
  await openScene(page, seed, ysmay.name);
  const body = (await (await pending).json()) as { results: unknown[] };
  seen('Ysmay pending incoming requests', body.results);
  expect(body.results).toHaveLength(0);
  await expect(page.getByTestId('consent-actions')).toHaveCount(0);
  await expect(page.getByText(/wants to use/)).toHaveCount(0);
  await shot(testInfo, '06-ysmay-no-pending-request.png', page);
});
