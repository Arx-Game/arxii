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
 * Review evidence for #5654, against a live server (no mocked /api/**).
 *
 * Needs the rows `integration_tests.live_seeds.seed_card_words_spec` writes (its result is
 * the JSON file named by CARD_WORDS_SEED): a player and a staff account, each with a
 * creation draft open on Final Touches, and the personality card Positive Reinforcement,
 * +1 on the lever the code calls `tagged_development` / `like`.
 *
 * The staff test rewords the card, so run the seed again before a second run. The texts
 * expected here are the ones the owner read on production on 2026-12-22 and the ones the
 * test types, never what the page happens to print.
 */

const VIEWPORT = { width: 1440, height: 1000 };

const NEW_WORDS = 'development when a check about a like succeeds';
const NEW_HOVER = 'Extra development for the skill you rolled, when the roll was about a like.';
const NEW_NAME = 'Praise Junkie';
const NEW_DESCRIPTION = 'Nothing teaches you like being told you did well.';

interface Seed {
  player_username: string;
  player_password: string;
  staff_username: string;
  staff_password: string;
  card_id: number;
  target_id: number;
  card_name: string;
  card_description: string;
  words_in_code: string;
  hover_text: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.CARD_WORDS_SEED ?? '/tmp/card-words-seed.json', 'utf8')
  ) as Seed;
}

async function signedInPage(browser: Browser, username: string, password: string): Promise<Page> {
  const context = await browser.newContext({ viewport: VIEWPORT });
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

async function shot(testInfo: TestInfo, name: string, target: Page | Locator) {
  await target.screenshot({ path: testInfo.outputPath(name) });
}

/** The one personality card on Final Touches, once the page has drawn it. */
async function openCard(page: Page): Promise<Locator> {
  await page.goto('/characters/create');
  const card = page.locator('.interview .stance').first();
  await expect(card).toBeVisible({ timeout: 20000 });
  return card;
}

async function csrf(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
}

/** What a step did and what came back, printed for the PR. */
function said(what: string, status: number, body: unknown) {
  console.log(`${what} -> ${status} ${JSON.stringify(body)}`);
}

test.describe.configure({ mode: 'serial' });
test.use({ viewport: VIEWPORT });

test.describe("Staff edit a card's words on the character creation page (#5654)", () => {
  test('a player reads the card and is offered no way to edit it', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.player_username, seed.player_password);
    const card = await openCard(page);

    await expect(card.getByRole('button', { name: seed.card_name, exact: true })).toBeVisible();
    await expect(card).toContainText(seed.card_description);
    // The line the owner read on production: the words in code.
    await expect(card.locator('.effect')).toContainText(seed.words_in_code);
    await expect(page.getByRole('switch', { name: 'Edit' })).toHaveCount(0);
    await expect(page.locator('.help-edit-mark')).toHaveCount(0);
    await shot(testInfo, '01-player-before.png', page);

    // The server decides, whatever the page draws: every route refuses the player.
    const headers = { 'X-CSRFToken': await csrf(page), 'Content-Type': 'application/json' };
    const cardUrl = `/api/distinctions/card-words/${seed.card_id}/`;
    const targetUrl = `/api/mechanics/target-words/${seed.target_id}/`;
    const read = await page.request.get(cardUrl);
    said('player GET the card editor', read.status(), await read.json());
    expect(read.status()).toBe(403);
    const write = await page.request.put(cardUrl, {
      headers,
      data: { name: 'Defaced', description: 'Defaced' },
    });
    said('player PUT the card', write.status(), await write.json());
    expect(write.status()).toBe(403);
    const words = await page.request.put(targetUrl, {
      headers,
      data: { player_words: 'defaced', description: 'defaced' },
    });
    said("player PUT the effect's words", words.status(), await words.json());
    expect(words.status()).toBe(403);
    await page.reload();
    await expect(page.locator('.interview .stance .effect').first()).toContainText(
      seed.words_in_code
    );
    await page.context().close();
  });

  test('staff reword the effect line, its hover text, the name and the description', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(180_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.staff_username, seed.staff_password);
    const card = await openCard(page);

    // No mark until the switch is on.
    await expect(page.locator('.help-edit-mark')).toHaveCount(0);
    await page.getByRole('switch', { name: 'Edit' }).click();
    const mark = card.getByRole('button', { name: `Edit ${seed.card_name}`, exact: true });
    await expect(mark).toBeVisible();
    await shot(testInfo, '02-staff-edit-on.png', page);

    // The mark opens the editor and does not pick the card.
    await mark.click();
    // The panel is named for the card, so it is found by its place once the name changes.
    await expect(page.getByRole('region', { name: `Editing ${seed.card_name}` })).toBeVisible();
    const editor = page.locator('aside .help-editor');
    await expect(editor.getByLabel('Name', { exact: true })).toHaveValue(seed.card_name);
    await expect(editor.getByLabel('Description', { exact: true })).toHaveValue(
      seed.card_description
    );
    const wordsBox = editor.getByLabel('Words on the card', { exact: true });
    await expect(wordsBox).toHaveValue(seed.words_in_code);
    await expect(editor.getByLabel('Hover text', { exact: true })).toHaveValue(seed.hover_text);
    await expect(card).not.toHaveClass(/\bon\b/);
    await shot(testInfo, '03-editor-open.png', page);

    // New words for the effect line: nothing of staff's is replaced, so no question.
    await wordsBox.fill(NEW_WORDS);
    await editor.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(editor.getByText('Saved.')).toBeVisible();
    await expect(card.locator('.effect')).toContainText(NEW_WORDS);
    await expect(card.locator('.effect')).not.toContainText(seed.words_in_code);
    await shot(testInfo, '04-new-words-on-the-card.png', page);

    // Hover text, name and description: each replaces a text, so the editor asks first
    // and shows what was there.
    await editor.getByLabel('Hover text', { exact: true }).fill(NEW_HOVER);
    await editor.getByLabel('Name', { exact: true }).fill(NEW_NAME);
    await editor.getByLabel('Description', { exact: true }).fill(NEW_DESCRIPTION);
    await editor.getByRole('button', { name: 'Save', exact: true }).click();
    const ask = editor.getByRole('alertdialog', { name: 'Replace existing text' });
    await expect(ask).toContainText(seed.card_name);
    await expect(ask).toContainText(seed.card_description);
    await expect(ask).toContainText(seed.hover_text);
    await shot(testInfo, '05-asks-before-replacing.png', page);
    await ask.getByRole('button', { name: 'Replace and save' }).click();
    await expect(page.locator('.interview .stance').first()).toContainText(NEW_NAME);
    const renamed = page.locator('.interview .stance').first();
    await expect(renamed).toContainText(NEW_DESCRIPTION);
    await expect(renamed).not.toContainText(seed.card_description);

    // The hover text a player reads on the effect.
    await renamed.locator('.effect').hover();
    await expect(page.getByText(NEW_HOVER).first()).toBeVisible();
    await shot(testInfo, '06-renamed-card-and-hover.png', page);
    await page.mouse.move(5, 5);

    // Every replaced text is listed with Restore.
    const versions = await page.request.get(
      `/api/distinctions/card-words/${seed.card_id}/versions/`
    );
    const kept = (await versions.json()) as { field: string; text: string; saved_by: string }[];
    said('staff GET the card versions', versions.status(), kept);
    expect(kept.map((row) => [row.field, row.text, row.saved_by]).sort()).toEqual(
      [
        ['description', seed.card_description, seed.staff_username],
        ['name', seed.card_name, seed.staff_username],
      ].sort()
    );
    const targetVersions = await page.request.get(
      `/api/mechanics/target-words/${seed.target_id}/versions/`
    );
    const keptWords = (await targetVersions.json()) as { field: string; text: string }[];
    said("staff GET the effect's versions", targetVersions.status(), keptWords);
    expect(keptWords.map((row) => [row.field, row.text])).toEqual([
      ['description', seed.hover_text],
    ]);
    await expect(editor.getByRole('button', { name: 'Restore' }).first()).toBeVisible();
    await shot(testInfo, '07-earlier-versions.png', page);

    // No delete and no create, for staff either.
    const headers = { 'X-CSRFToken': await csrf(page), 'Content-Type': 'application/json' };
    const gone = await page.request.delete(`/api/distinctions/card-words/${seed.card_id}/`, {
      headers,
    });
    said('staff DELETE the card', gone.status(), await gone.json());
    expect(gone.status()).toBe(405);
    const made = await page.request.post('/api/distinctions/card-words/', {
      headers,
      data: { name: 'New Card', description: 'x' },
    });
    said('staff POST a new card', made.status(), await made.text());
    expect([404, 405]).toContain(made.status());
    await page.context().close();
  });

  test("the player now reads staff's words", async ({ browser }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.player_username, seed.player_password);
    const card = await openCard(page);

    await expect(card.getByRole('button', { name: NEW_NAME, exact: true })).toBeVisible();
    await expect(card).toContainText(NEW_DESCRIPTION);
    await expect(card.locator('.effect')).toContainText(NEW_WORDS);
    await card.locator('.effect').hover();
    await expect(page.getByText(NEW_HOVER).first()).toBeVisible();
    await expect(page.locator('.help-edit-mark')).toHaveCount(0);
    await shot(testInfo, '08-player-after.png', page);
    await page.context().close();
  });
});
