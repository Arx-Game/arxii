import { readFileSync } from 'node:fs';

import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';

/**
 * What a player meets when a request names a character that is not theirs (#5690), against a
 * live server (no mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_own_character_spec` writes, with its ids in
 * the JSON file named by OWN_CHARACTER_SEED. One player has Ysmay, Isolde, Orla and Perrin;
 * another has Hobb.
 *
 * The pages offer a player only their own characters. So the last three tests open a character's
 * pages as their player, staff end that tenure in the admin, and the tab left open then sends its
 * requests. They give Orla, Perrin and Isolde up, so a second run needs a fresh database.
 */

interface Seed {
  player_username: string;
  other_username: string;
  staff_username: string;
  staff_password: string;
  ysmay_id: number;
  ysmay_entry_id: number;
  ysmay_persona_id: number;
  hobb_id: number;
  isolde_id: number;
  isolde_entry_id: number;
  isolde_tenure_id: number;
  orla_id: number;
  orla_entry_id: number;
  orla_tenure_id: number;
  perrin_id: number;
  perrin_entry_id: number;
  perrin_tenure_id: number;
  npc_summons_id: number;
  scene_id: number;
  deed_id: number;
}

const PASSWORD = 'TestPass123!';

const readSeed = (): Seed =>
  JSON.parse(
    readFileSync(process.env.OWN_CHARACTER_SEED ?? '/tmp/own-character-seed.json', 'utf8')
  );

async function logIn(page: Page, username: string, password = PASSWORD): Promise<void> {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

/** Prints every write the page sends with the server's answer, as the evidence to paste. */
function printWrites(page: Page): void {
  page.on('response', async (response) => {
    const request = response.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'GET' || !path.startsWith('/api/')) return;
    const body = await response.text().catch(() => '');
    console.log(`${request.method()} ${path} ${request.postData() ?? ''}`);
    console.log(`  -> ${response.status()} ${body.slice(0, 300)}`);
  });
}

/** A request the page never sends, with the signed-in player's own session and CSRF token. */
async function post(page: Page, path: string, characterId: number, data: object) {
  const cookies = await page.context().cookies();
  const response = await page.request.post(path, {
    data,
    headers: {
      'X-CSRFToken': cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '',
      'X-Character-ID': String(characterId),
    },
  });
  const body = await response.text();
  console.log(`POST ${path} as ${characterId} ${JSON.stringify(data)}`);
  console.log(`  -> ${response.status()} ${body}`);
  return { status: response.status(), body: JSON.parse(body) as Record<string, unknown> };
}

async function invitations(page: Page): Promise<number[]> {
  const response = await page.request.get('/api/gm/summon-offers/');
  expect(response.status()).toBe(200);
  const rows = (await response.json()) as { target_character_id: number }[];
  return rows.map((row) => row.target_character_id);
}

const toastFor = (page: Page, name: string): Locator =>
  page.getByTestId('summon-prompt-toast').filter({ hasText: name });

const sections = (page: Page) =>
  page.getByRole('navigation', { name: 'Character sheet sections' }).getByRole('button');

/** Staff end a tenure in the admin, so the character is no longer its player's. */
async function endTenure(browser: Browser, seed: Seed, tenureId: number): Promise<void> {
  const staff = await browser.newContext();
  const admin = await staff.newPage();
  await logIn(admin, seed.staff_username, seed.staff_password);
  await admin.goto(`/admin/arxii/rostertenure/${tenureId}/change/`);
  await admin.locator('#id_end_date_0').fill('2026-01-02');
  await admin.locator('#id_end_date_1').fill('00:00:00');
  await admin.locator('input[name="_continue"]').click();
  await expect(admin.locator('.messagelist .success')).toBeVisible();
  await staff.close();
}

interface SavedWill {
  testament_text: string;
  executors: { persona_name: string }[];
}

/** The character's wills as the server holds them, read by staff, who see everybody's. */
async function savedWills(browser: Browser, seed: Seed, characterId: number) {
  const staff = await browser.newContext();
  const reader = await staff.newPage();
  await logIn(reader, seed.staff_username, seed.staff_password);
  const response = await reader.request.get(`/api/estates/wills/?character_sheet=${characterId}`);
  expect(response.status()).toBe(200);
  const { results } = (await response.json()) as { results: SavedWill[] };
  await staff.close();
  console.log('saved wills:', JSON.stringify(results));
  return results;
}

/** Opens the will of one of the player's own characters. */
async function openWill(page: Page, seed: Seed, entryId: number): Promise<void> {
  await logIn(page, seed.player_username);
  await page.goto(`/characters/${entryId}`);
  await sections(page).filter({ hasText: 'Estate' }).click();
  await expect(page.getByPlaceholder('The testament read aloud')).toBeVisible();
  // Isolde's invitation comes up on every page and closes itself. Let it, so it does not
  // count as a word that went.
  await expect(toastFor(page, 'Isolde')).toBeVisible();
  await expect(toastFor(page, 'Isolde')).toHaveCount(0, { timeout: 15000 });
}

/** The words on the page, a line at a time. */
const words = async (page: Page) =>
  (await page.locator('body').innerText())
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

/** Prints and returns the lines that came and went between two readings of the page. */
function difference(before: string[], after: string[]) {
  const without = (lines: string[], other: string[]) => {
    const left = [...other];
    return lines.filter((line) => {
      const at = left.indexOf(line);
      if (at >= 0) left.splice(at, 1);
      return at < 0;
    });
  };
  const found = { added: without(after, before), gone: without(before, after) };
  console.log('page words:', JSON.stringify(found));
  return found;
}

test.describe.configure({ mode: 'serial' });
test.use({ viewport: { width: 1280, height: 1100 } });

test('a GM invitation: the player it was sent to answers it, and nobody else can', async ({
  browser,
  page,
}) => {
  const seed = readSeed();
  const decline = { ref: { backend: 'registry', registry_key: 'decline_gm_summon' }, kwargs: {} };

  // Hobb's player is shown no toast, so the page never sends this answer. This sends it.
  const others = await browser.newContext();
  const other = await others.newPage();
  await logIn(other, seed.other_username);
  const inbox = other.waitForResponse((r) => r.url().includes('/api/gm/summon-offers/'));
  await other.goto('/');
  expect(await (await inbox).json()).toEqual([]);
  await expect(other.getByTestId('summon-prompt-toast')).toHaveCount(0);
  const refused = await post(
    other,
    `/api/actions/characters/${seed.ysmay_id}/dispatch/`,
    seed.hobb_id,
    decline
  );
  expect(refused.status).toBe(403);
  await others.close();

  await logIn(page, seed.player_username);
  printWrites(page);
  const toast = toastFor(page, 'Ysmay');
  await expect(toast).toBeVisible({ timeout: 20000 });
  await toast.hover();
  console.log('toast:', JSON.stringify(await toast.innerText()));
  await page.screenshot({ path: test.info().outputPath('invitation-1.png') });
  // Hobb's answer changed nothing.
  expect(await invitations(page)).toContain(seed.ysmay_id);
  await toast.getByTestId('summon-toast-decline-btn').click();
  await expect(toast).toHaveCount(0);
  expect(await invitations(page)).not.toContain(seed.ysmay_id);
});

test('an NPC summons: anyone else is told it was not found', async ({ browser, page }) => {
  const seed = readSeed();
  const path = `/api/npc-services/summons/${seed.npc_summons_id}/respond/`;
  const others = await browser.newContext();
  const other = await others.newPage();
  await logIn(other, seed.other_username);
  const refused = await post(other, path, seed.hobb_id, { accept: false });
  expect(refused).toEqual({ status: 404, body: { detail: 'That summons was not found.' } });
  await others.close();

  await logIn(page, seed.player_username);
  const answered = await post(page, path, seed.ysmay_id, { accept: false });
  expect(answered.status).toBe(200);
  expect(answered.body.message).toBe('You decline the summons.');
});

test('a tale: a player who took no part in the scene is refused on the page', async ({ page }) => {
  const seed = readSeed();
  await logIn(page, seed.player_username);
  await page.goto('/game');
  await page
    .locator(
      'button[title="Connect as Ysmay"], button[title="Switch to Ysmay"], button[title="Ysmay"]'
    )
    .first()
    .click({ timeout: 30000 });
  await expect(page.getByText('In world', { exact: true })).toBeVisible({ timeout: 30000 });
  printWrites(page);
  // Moves to the sheet inside the page, so the tab stays in the scene.
  await page.evaluate((path) => {
    window.history.pushState({}, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, `/characters/${seed.ysmay_entry_id}`);
  await sections(page).filter({ hasText: 'Ties' }).click();
  await page.getByRole('button', { name: 'Spread a Tale' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Tale to spread').click();
  await page.getByRole('option', { name: 'The Lamps of Harbor Row' }).click();
  await dialog.getByLabel('How you tell it').fill('She lit every lamp on the row.');
  await dialog.getByRole('button', { name: 'Tell the tale' }).click();
  const refusal = dialog.getByText('You are not a participant in that scene.');
  await expect(refusal).toBeVisible();
  console.log('page says:', await refusal.innerText());
  await page.screenshot({ path: test.info().outputPath('tale-refused.png') });
});

test('a trial: the page names the case and nobody else', async ({ page }) => {
  const seed = readSeed();
  await logIn(page, seed.player_username);
  printWrites(page);
  await page.goto(`/characters/${seed.ysmay_entry_id}`);
  await sections(page).filter({ hasText: 'Estate' }).click();
  const heard = page.waitForResponse((r) => r.url().endsWith('/api/justice/cases/trial/'));
  await page.getByRole('button', { name: 'Stand trial now' }).click();
  const answer = await heard;
  expect(answer.status()).toBe(200);
  expect(Object.keys(answer.request().postDataJSON() as object)).toEqual(['case']);
});

test('an executor: a player who no longer has the character is refused', async ({
  browser,
  page,
}) => {
  test.setTimeout(60_000);
  const seed = readSeed();
  await openWill(page, seed, seed.orla_entry_id);
  await expect(page.getByPlaceholder('The testament read aloud')).toHaveValue('All to the crows.');
  await endTenure(browser, seed, seed.orla_tenure_id);

  printWrites(page);
  const before = await words(page);
  await page.screenshot({ path: test.info().outputPath('executor-1-before.png') });
  // The bequest's search box is the first on the page and the executor's is the last.
  await page.getByPlaceholder('Search characters…').last().fill('Hobb');
  const answered = page.waitForResponse((r) => r.url().endsWith('/api/estates/executors/'));
  await page.getByRole('button', { name: 'Hobb', exact: true }).last().click();
  const answer = await answered;
  const { will } = answer.request().postDataJSON() as { will: number };
  expect(answer.status()).toBe(400);
  expect(await answer.json()).toEqual({ will: [`Invalid pk "${will}" - object does not exist.`] });

  // Long enough for a message to come up, if the page had one.
  await page.waitForTimeout(3000);
  expect(difference(before, await words(page))).toEqual({ added: [], gone: [] });
  await page.getByText('No executors named.').scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath('executor-2-refused.png') });
  expect((await savedWills(browser, seed, seed.orla_id)).map((w) => w.executors)).toEqual([[]]);
});

test('a first will: a player who no longer has the character is refused', async ({
  browser,
  page,
}) => {
  test.setTimeout(60_000);
  const seed = readSeed();
  await openWill(page, seed, seed.perrin_entry_id);
  await expect(page.getByText('No will written.')).toBeVisible();
  await endTenure(browser, seed, seed.perrin_tenure_id);

  printWrites(page);
  const testament = page.getByPlaceholder('The testament read aloud');
  await testament.fill('All to the ravens.');
  const before = await words(page);
  await page.screenshot({ path: test.info().outputPath('first-will-1-before.png') });
  const answered = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/api/estates/wills/')
  );
  await page.getByRole('button', { name: 'Write will' }).click();
  const answer = await answered;
  expect(answer.status()).toBe(400);
  expect(await answer.json()).toEqual({
    character_sheet: [`Invalid pk "${seed.perrin_id}" - object does not exist.`],
  });

  await page.waitForTimeout(3000);
  expect(difference(before, await words(page))).toEqual({ added: [], gone: [] });
  await expect(testament).toHaveValue('All to the ravens.');
  await expect(page.getByRole('button', { name: 'Write will' })).toBeEnabled();
  await page.screenshot({ path: test.info().outputPath('first-will-2-refused.png') });
  expect(await savedWills(browser, seed, seed.perrin_id)).toEqual([]);
});

test('a tab left open after the character changed hands is refused', async ({ browser, page }) => {
  test.setTimeout(60_000);
  const seed = readSeed();
  await logIn(page, seed.player_username);
  await page.goto(`/characters/${seed.isolde_entry_id}`);
  await sections(page).filter({ hasText: 'Estate' }).click();
  await expect(page.getByPlaceholder('The testament read aloud')).toHaveValue('All to the crows.');
  const toast = toastFor(page, 'Isolde');
  await toast.hover();

  await endTenure(browser, seed, seed.isolde_tenure_id);

  printWrites(page);
  // The toast's own refusal, from the check every action makes on whose character it is.
  await toast.getByTestId('summon-toast-accept-btn').click();
  const refusal = toast.getByTestId('summon-toast-error');
  await expect(refusal).toHaveText('You do not have permission to perform this action.');
  console.log('toast says:', await refusal.innerText());
  await page.screenshot({ path: test.info().outputPath('left-open-1-invitation.png') });

  await page.getByPlaceholder('Search characters…').first().fill('Hobb');
  await page.getByRole('button', { name: 'Hobb', exact: true }).first().click();
  await page.getByRole('button', { name: 'Add bequest' }).click();
  const line = page.getByText('object does not exist');
  await expect(line).toBeVisible();
  console.log('will says:', await line.innerText());
  await line.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath('left-open-2-will.png') });

  await sections(page).filter({ hasText: 'Growth' }).click();
  // The page asks again a few times before it gives up.
  const ledger = page.getByText('The XP ledger could not be read.');
  await expect(ledger).toBeVisible({ timeout: 15000 });
  console.log('growth says:', await ledger.innerText());
  await expect(page.getByText('Stat points', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Maturation', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath('left-open-3-growth.png') });
});
