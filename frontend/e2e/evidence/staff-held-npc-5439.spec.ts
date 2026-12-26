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
 * Real-browser evidence for #5439 (a Story NPC that a staff account holds is asked first, as a
 * player character is), against a live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/staff-held-npc-5439.spec.ts` on an `rt_` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_staff_held_npc_spec` writes. The
 * coordinator writes its result as JSON to the file named by STAFF_HELD_NPC_SEED (default
 * /tmp/staff-held-npc-seed.json) before the run.
 *
 * The scene is The Lantern: Hobb (a player character, the account the tool signs in),
 * Galleron (a Story NPC a staff account holds) and Tam (a Story NPC a GM's account holds), one
 * pose each. Nobody has changed a consent setting.
 *
 * What is expected comes from the approved spec on #5439, not from what the page prints:
 *
 * - Hobb's Flirt at Galleron waits for the staff member; the same Flirt at Tam resolves at once.
 * - The staff member sees the consent prompt a player sees, and Deny closes the request.
 * - The staff member's Privacy page holds Galleron's consent settings. With Romantic set to
 *   the allowlist, Hobb's menu for Galleron lists no Flirt and no Seduce, and a Flirt sent
 *   anyway reads "Galleron is not receptive."
 * - Tam is unchanged throughout: his menu keeps Flirt and Seduce.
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
  galleron: Character;
  tam: Character;
}

interface RequestRow {
  id: number;
  status: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.STAFF_HELD_NPC_SEED ?? '/tmp/staff-held-npc-seed.json', 'utf8')
  ) as Seed;
}

const ROMANTIC = ['Flirt', 'Seduce'];

test.describe.configure({ mode: 'serial' });

async function signIn(browser: Browser, username: string, password: string): Promise<Page> {
  // Tall enough that a whole menu, and the toast at the foot of the window, are in the picture.
  const context = await browser.newContext({ viewport: { width: 1440, height: 2200 } });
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

function poseOf(page: Page, name: string): Locator {
  return page.locator(`[data-testid="pose-unit"][data-persona-name="${name}"]`).first();
}

async function openScene(page: Page, seed: Seed, name: string): Promise<void> {
  await page.goto(`/scenes/${seed.scene_id}`);
  await expect(poseOf(page, name)).toBeVisible({ timeout: 20000 });
}

/** Open the persona menu on `name`'s pose avatar and wait until the server's answer is in. */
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

/**
 * Pick Flirt in the action panel, aim it at `target` and send it. Returns the status the
 * server gave the request and the body it answered with.
 */
async function flirtAt(page: Page, target: string): Promise<{ status: number; body: unknown }> {
  await page.locator('.play-action-fab button').first().click();
  await expect(page.getByText('Actions', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: /^Flirt\b/ }).click();
  const picker = page
    .locator('[data-radix-popper-content-wrapper]')
    .filter({ has: page.getByText('Select target', { exact: true }) });
  await expect(picker).toBeVisible();
  await picker.getByRole('button', { name: target, exact: true }).click();
  await expect(page.getByText(`Target: ${target}`, { exact: true })).toBeVisible();
  const answered = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' && response.url().includes('/api/action-requests/')
  );
  await page.getByRole('button', { name: 'Flirt', exact: true }).last().click();
  const response = await answered;
  return { status: response.status(), body: (await response.json()) as unknown };
}

/** Hobb's own requests in the scene, each with the name of the character it is aimed at. */
async function requestsByTarget(page: Page, seed: Seed): Promise<Record<string, string[]>> {
  const sent = await page.request.get(`/api/action-requests/?scene=${seed.scene_id}`);
  expect(sent.ok()).toBe(true);
  const body = (await sent.json()) as { results: RequestRow[] };
  const byTarget: Record<string, string[]> = {};
  for (const target of [seed.galleron, seed.tam]) {
    byTarget[target.name] = body.results
      .filter((row) => JSON.stringify(row).includes(`"${target.name}"`))
      .map((row) => row.status);
  }
  return byTarget;
}

async function settle(page: Page): Promise<void> {
  // A toast slides in; the picture waits until it has come to rest.
  const toast = page.locator('[data-sonner-toast]').first();
  if ((await toast.count()) > 0) {
    await toast.evaluate((node) =>
      Promise.all(node.getAnimations().map((animation) => animation.finished))
    );
  }
}

test('Hobb: a Flirt at the staff-held NPC waits and one at the GM-held NPC resolves', async ({
  browser,
}, testInfo) => {
  test.setTimeout(150_000);
  const seed = readSeed();
  const { hobb, galleron, tam } = seed;
  const page = await signIn(browser, hobb.username, seed.password);
  await openScene(page, seed, galleron.name);

  // 1. Nobody has changed a setting, so Flirt and Seduce are listed for Galleron.
  const menu = await openMenuOn(page, galleron.name);
  for (const name of ROMANTIC) {
    await expect(menu.getByText(name, { exact: true }).first()).toBeVisible();
  }
  seen('Hobb menu on Galleron before', await menuItems(menu));
  await shot(testInfo, '01-hobb-menu-on-galleron.png', page);
  await closeMenu(page);

  // 2. Hobb sends Flirt at Galleron, whom a staff member plays, and at Tam, whom a GM plays.
  const toGalleron = await flirtAt(page, galleron.name);
  seen('server answer to Flirt at Galleron', {
    status: toGalleron.status,
    request_status: (toGalleron.body as RequestRow).status,
  });
  expect(toGalleron.status).toBe(201);
  seen('toasts after Flirt at Galleron', await page.locator('[data-sonner-toast]').allInnerTexts());
  await settle(page);
  await shot(testInfo, '02-hobb-flirt-at-galleron-sent.png', page);
  await page.reload();
  await expect(poseOf(page, tam.name)).toBeVisible({ timeout: 20000 });
  const toTam = await flirtAt(page, tam.name);
  seen('server answer to Flirt at Tam', {
    status: toTam.status,
    request_status: (toTam.body as RequestRow).status,
  });
  expect(toTam.status).toBe(201);
  seen('toasts after Flirt at Tam', await page.locator('[data-sonner-toast]').allInnerTexts());

  // 3. Galleron's request waits; Tam's is already resolved.
  const requests = await requestsByTarget(page, seed);
  seen('Hobb requests by target', requests);
  expect(requests[galleron.name]).toEqual(['pending']);
  expect(requests[tam.name]).toHaveLength(1);
  expect(requests[tam.name][0]).not.toBe('pending');
  await settle(page);
  await shot(testInfo, '03-hobb-after-both-flirts.png', page);
});

test('The staff member: the prompt, the denial and the Privacy page', async ({
  browser,
}, testInfo) => {
  test.setTimeout(150_000);
  const seed = readSeed();
  const { hobb, galleron } = seed;
  const page = await signIn(browser, galleron.username, seed.password);
  await openScene(page, seed, galleron.name);

  // 4. The staff member reads the prompt a player reads.
  const prompt = page.getByTestId('consent-actions');
  await expect(prompt).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/wants to use/).first()).toContainText(hobb.name);
  seen(
    'prompt buttons',
    (await prompt.getByRole('button').allInnerTexts()).map((text) => text.trim())
  );
  await prompt.scrollIntoViewIfNeeded();
  await shot(testInfo, '04-staff-consent-prompt.png', page);

  // 5. Deny closes it.
  await prompt.getByRole('button', { name: 'Deny', exact: true }).click();
  await expect(page.getByTestId('consent-actions')).toHaveCount(0);
  await settle(page);
  await shot(testInfo, '05-staff-after-deny.png', page);

  // 6. Galleron's consent settings are on the staff member's Privacy page. Romantic becomes
  //    the allowlist, which holds nobody.
  await page.goto('/profile/privacy');
  await page.getByRole('combobox').filter({ hasText: 'Select character' }).click();
  await page.getByRole('option', { name: new RegExp(galleron.name) }).click();
  // The page lists the groups once the character has a settings row of its own, which the
  // first use of the pause switch makes. The staff member pauses and resumes.
  const pause = page.locator('#allow-social');
  await expect(pause).toBeVisible({ timeout: 15000 });
  await pause.click();
  await expect(pause).toBeChecked();
  await pause.click();
  await expect(pause).not.toBeChecked();
  const romantic = page
    .getByTestId('category-row')
    .filter({ has: page.getByText('Romantic', { exact: true }) });
  await expect(romantic).toBeVisible({ timeout: 15000 });
  seen('Romantic before', await romantic.getByRole('combobox').first().innerText());
  await romantic.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Allowlist only', exact: true }).click();
  await expect(romantic.getByRole('combobox').first()).toHaveText('Allowlist only');
  seen('Romantic after', await romantic.getByRole('combobox').first().innerText());
  await romantic.scrollIntoViewIfNeeded();
  await settle(page);
  await shot(testInfo, '06-staff-privacy-romantic-allowlist.png', page);
});

test('Hobb: the denied request and the closed menu', async ({ browser }, testInfo) => {
  test.setTimeout(150_000);
  const seed = readSeed();
  const { hobb, galleron, tam } = seed;
  const page = await signIn(browser, hobb.username, seed.password);
  await openScene(page, seed, galleron.name);

  // 7. The first request was denied, and nothing was rolled for it.
  const requests = await requestsByTarget(page, seed);
  seen('Hobb requests by target after the denial', requests);
  expect(requests[galleron.name]).toEqual(['denied']);

  // 8. Galleron's menu has lost Flirt and Seduce. Intimidate is still there.
  let menu = await openMenuOn(page, galleron.name);
  for (const name of ROMANTIC) {
    await expect(menu.getByText(name, { exact: true })).toHaveCount(0);
  }
  await expect(menu.getByText('Intimidate', { exact: true }).first()).toBeVisible();
  seen('Hobb menu on Galleron after', await menuItems(menu));
  await shot(testInfo, '07-hobb-menu-on-galleron-closed.png', page);
  await closeMenu(page);

  // 9. Tam, whom a GM plays, is unchanged.
  menu = await openMenuOn(page, tam.name);
  for (const name of ROMANTIC) {
    await expect(menu.getByText(name, { exact: true }).first()).toBeVisible();
  }
  seen('Hobb menu on Tam after', await menuItems(menu));
  await closeMenu(page);

  // 10. A Flirt sent from the action panel anyway is refused with the one line.
  const refused = await flirtAt(page, galleron.name);
  seen('server answer to the second Flirt at Galleron', refused);
  expect(refused.status).toBe(400);
  const refusal = page
    .locator('[data-sonner-toast]')
    .getByText(`${galleron.name} is not receptive.`, { exact: true });
  await expect(refusal).toBeVisible();
  seen('toasts after the second Flirt', await page.locator('[data-sonner-toast]').allInnerTexts());
  const after = await requestsByTarget(page, seed);
  seen('Hobb requests by target at the end', after);
  expect(after[galleron.name]).toEqual(['denied']);
  await settle(page);
  await shot(testInfo, '08-hobb-flirt-refused.png', page);
});
