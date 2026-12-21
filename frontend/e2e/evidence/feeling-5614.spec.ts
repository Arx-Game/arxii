import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page, type TestInfo } from '@playwright/test';

/**
 * Review evidence for #5614, against a live server (no mocked /api/**), run by
 * `just shot --db <rt database> --spec e2e/evidence/feeling-5614.spec.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_attested_resonance_spec` writes (Daven, played
 * by e2e_test_account, and Ilsa in The Lantern with a live scene), plus what the coordinator adds
 * before each run and names in the JSON file FEELING_SEED points at: Fury (Primal) in Daven's
 * aura with a feeling property, a "Their own feeling" kindling row on Fury with Strength and
 * Reason text blank, a hidden scene-long condition that carries the property and stacks to 3
 * (`hidden_condition`), a condition others can see (`shown_condition`), Faint, Strong and Blazing
 * at a depth of 1, 2 and 3, a level cost of 3, and no mood option rows yet.
 *
 * Expected, from the spec on the issue and never from the code's output:
 *   1. staff cannot save a word whose condition others can see; a hidden one saves;
 *   2. before she declares, Fury reads "Not kindled";
 *   3. a pose with the word Seething and a reason reads Faint, with "Seething: <her reason>";
 *   4. the row then offers "Depth 1 of 3" and a cost of 3 mental fatigue for one level;
 *   5. a second word for the same feeling, two levels deeper, reads Blazing with the new reason;
 *   6. at the cap the Why and Add boxes are greyed and the line reads "Depth 3 of 3";
 *   7. another player in the room sees both poses and nothing of the feeling;
 *   8. his own conditions list reads "Depth 3 of 3", his latest reason and a Calm button;
 *   9. `/feel` alone lists what he feels and changes nothing: Fury still reads Blazing;
 *  10. a word with no reason joins his mood, and his sheet's Mood row lists both words;
 *  11. Calm rolls and answers with one of its four lines (the roll is not forced here; each
 *      result is forced in the request-level check the PR reports);
 *  12. the staff record keeps both reasons, and the word with no reason wrote no row.
 *
 * The coordinator also sets, on the hidden condition: a Break free mode, a Break free check
 * (Composure), a Break Free row for a Success and a Critical Success, and a row on Calm's
 * removal list.
 */

const VIEWPORT = { width: 1440, height: 900 };
const FIRST_POSE = 'sets his cup down very carefully and does not look at the man who laughed.';
const FIRST_REASON = 'He laughed when Daven named the dead.';
const SECOND_POSE = 'smiles, and keeps smiling, and turns the knife over once under the table.';
const SECOND_REASON = 'The man is still laughing.';

interface Seed {
  player_password: string;
  staff_username: string;
  staff_password: string;
  witness_username: string;
  daven_sheet_id: number;
  daven_entry_id: number;
  fury_id: number;
  hidden_condition: string;
  shown_condition: string;
}

function readSeed(): Seed {
  return JSON.parse(readFileSync(process.env.FEELING_SEED as string, 'utf8')) as Seed;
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

async function enterGame(page: Page, name: string) {
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${name}"], button[title="Switch to ${name}"], ` +
        `button[title="${name}"], button:has-text("${name}")`
    )
    .first()
    .click({ timeout: 30000 });
  await expect(page.locator('textarea').first()).toBeVisible({ timeout: 60000 });
}

async function shot(testInfo: TestInfo, name: string, page: Page) {
  await page.screenshot({ path: testInfo.outputPath(name) });
}

/** Pick a row in a Django admin autocomplete box by typing part of its name. */
async function pickCondition(page: Page, name: string) {
  await page.locator('.field-condition .select2-selection').click();
  await page.locator('.select2-search__field').fill(name);
  await page.locator('.select2-results__option', { hasText: name }).first().click();
}

async function addWord(
  page: Page,
  word: { name: string; description?: string; condition?: string; order: number }
) {
  await page.goto('/admin/arxii/moodoption/add/');
  await page.locator('#id_name').fill(word.name);
  if (word.description) await page.locator('#id_description').fill(word.description);
  await page.locator('#id_sort_order').fill(String(word.order));
  if (word.condition) {
    await pickCondition(page, word.condition);
    await page.locator('#id_fatigue_category').selectOption('mental');
  }
}

/** The pose box: the composer's own text area, never the Feeling row's Why box. */
function poseBox(page: Page) {
  return page.locator('textarea').first();
}

async function openFeeling(page: Page, word: string) {
  const row = page.getByTestId('feeling-row');
  if (!(await row.isVisible())) {
    await page.getByRole('button', { name: 'Context' }).click();
  }
  await expect(row).toBeVisible({ timeout: 15000 });
  if (!(await page.getByTestId('feeling-select').isVisible())) {
    await page.getByTestId('feeling-toggle').click();
  }
  await page.getByTestId('feeling-select').selectOption({ label: word });
}

async function send(page: Page, text: string) {
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(
    page
      .getByTestId('pose-unit')
      .filter({ hasText: text.slice(0, 30) })
      .last()
  ).toBeVisible({ timeout: 30000 });
}

test.describe.configure({ mode: 'serial' });

test('1 staff write the words in the admin (#5614)', async ({ browser }, testInfo) => {
  test.setTimeout(180_000);
  const seed = readSeed();
  const page = await signedInPage(browser, seed.staff_username, seed.staff_password);

  // A condition others can see is refused.
  await addWord(page, { name: 'Seething', condition: seed.shown_condition, order: 1 });
  await page.locator('input[name="_save"]').click();
  await expect(page.locator('.errorlist').first()).toContainText(
    'This condition is visible to others. Pick a hidden one.'
  );
  await shot(testInfo, '01-admin-visible-condition-refused.png', page);

  // The hidden one saves.
  await addWord(page, {
    name: 'Seething',
    description: 'Anger held behind the teeth.',
    condition: seed.hidden_condition,
    order: 1,
  });
  await shot(testInfo, '02-admin-word-form.png', page);
  await page.locator('input[name="_save"]').click();
  await expect(page.locator('.messagelist .success')).toBeVisible();

  await addWord(page, { name: 'Quiet Fury', condition: seed.hidden_condition, order: 2 });
  await page.locator('input[name="_save"]').click();
  await expect(page.locator('.messagelist .success')).toBeVisible();

  // A plain word names no condition and no fatigue kind.
  await addWord(page, { name: 'Content', order: 3 });
  await page.locator('input[name="_save"]').click();
  await expect(page.locator('.messagelist .success')).toBeVisible();
  await shot(testInfo, '03-admin-word-list.png', page);
});

test('2 a player says what he feels and why (#5614)', async ({ browser }, testInfo) => {
  test.setTimeout(300_000);
  const seed = readSeed();
  const page = await signedInPage(browser, 'e2e_test_account', seed.player_password);
  await enterGame(page, 'Daven');
  const furyState = page.getByTestId(`kindled-resonance-state-${seed.fury_id}`);
  const fury = page.getByTestId(`kindled-resonance-${seed.fury_id}`);

  // Before he declares.
  await expect(furyState).toHaveText('Not kindled', { timeout: 30000 });

  // The row, with a word picked and a reason written.
  await poseBox(page).fill(FIRST_POSE);
  await openFeeling(page, 'Seething');
  await expect(page.getByTestId('feeling-kindles')).toHaveText('Kindles Fury');
  await expect(page.getByTestId('feeling-help')).toHaveText('Anger held behind the teeth.');
  await expect(page.getByTestId('feeling-depth')).toHaveText('Depth 0 of 3 · 3 mental fatigue');
  await page.getByTestId('feeling-why').fill(FIRST_REASON);
  await shot(testInfo, '04-feeling-row-before-send.png', page);
  await send(page, FIRST_POSE);

  await expect(furyState).toHaveText('Faint', { timeout: 30000 });
  await expect(fury).toContainText(`Seething: ${FIRST_REASON}`);
  await shot(testInfo, '05-fury-reads-faint-with-his-reason.png', page);

  // A second word for the same feeling, two levels deeper.
  await poseBox(page).fill(SECOND_POSE);
  await openFeeling(page, 'Quiet Fury');
  await expect(page.getByTestId('feeling-depth')).toHaveText('Depth 1 of 3 · 3 mental fatigue');
  await page.getByTestId('feeling-add').fill('2');
  await expect(page.getByTestId('feeling-depth')).toHaveText('Depth 1 of 3 · 6 mental fatigue');
  await page.getByTestId('feeling-why').fill(SECOND_REASON);
  await shot(testInfo, '06-second-word-two-levels.png', page);
  await send(page, SECOND_POSE);

  await expect(furyState).toHaveText('Blazing', { timeout: 30000 });
  await expect(fury).toContainText(`Quiet Fury: ${SECOND_REASON}`);
  await shot(testInfo, '07-fury-reads-blazing-with-the-new-reason.png', page);

  // At the cap.
  await openFeeling(page, 'Seething');
  await expect(page.getByTestId('feeling-depth')).toHaveText('Depth 3 of 3');
  await expect(page.getByTestId('feeling-why')).toBeDisabled();
  await expect(page.getByTestId('feeling-add')).toBeDisabled();
  await shot(testInfo, '08-at-the-cap.png', page);

  // What the server holds for him: depth 3 on both words that name the condition.
  const words = await page.request.get(
    `/api/magic/mood-choices/?character_sheet=${seed.daven_sheet_id}`
  );
  const rows = (await words.json()).results as { name: string; carried: number; cap: number }[];
  expect(rows.map((row) => [row.name, row.carried, row.cap])).toEqual([
    ['Seething', 3, 3],
    ['Quiet Fury', 3, 3],
    ['Content', 0, 0],
  ]);
});

test('3 another player in the room sees the poses and no feeling (#5614)', async ({
  browser,
}, testInfo) => {
  test.setTimeout(300_000);
  const seed = readSeed();
  const page = await signedInPage(browser, seed.witness_username, seed.player_password);
  await enterGame(page, 'Ilsa');
  await expect(
    page
      .getByTestId('pose-unit')
      .filter({ hasText: SECOND_POSE.slice(0, 30) })
      .last()
  ).toBeVisible({ timeout: 30000 });
  await expect(page.locator('body')).not.toContainText(FIRST_REASON);
  await expect(page.locator('body')).not.toContainText(SECOND_REASON);
  await expect(page.locator('body')).not.toContainText('Seething');
  await shot(testInfo, '09-second-player-sees-the-poses-only.png', page);

  // Asking for Daven's panel and words as Ilsa returns nothing.
  for (const path of ['kindled-resonances', 'mood-choices']) {
    const response = await page.request.get(
      `/api/magic/${path}/?character_sheet=${seed.daven_sheet_id}`
    );
    expect(response.status()).toBe(200);
    expect((await response.json()).results).toEqual([]);
  }
  // The stored poses carry no feeling either.
  const feed = await page.request.get('/api/interactions/?page_size=50');
  const body = await feed.text();
  expect(body).toContain(SECOND_POSE.slice(0, 30));
  expect(body).not.toContain(SECOND_REASON);
  expect(body).not.toContain('mood');
});

test('4 he reads what he feels and calms down (#5614)', async ({ browser }, testInfo) => {
  test.setTimeout(300_000);
  const seed = readSeed();
  const page = await signedInPage(browser, 'e2e_test_account', seed.player_password);
  await enterGame(page, 'Daven');
  const furyState = page.getByTestId(`kindled-resonance-state-${seed.fury_id}`);
  await expect(furyState).toHaveText('Blazing', { timeout: 30000 });

  // His own conditions list: the depth, his latest reason and a Calm button.
  const feeling = page.locator('[data-testid^="condition-detail-"]', { hasText: 'Depth 3 of 3' });
  await expect(feeling).toBeVisible({ timeout: 30000 });
  await expect(page.locator('[data-testid^="feeling-reason-"]').first()).toHaveText(SECOND_REASON);
  const calm = page.locator('[data-testid^="calm-"]').first();
  await expect(calm).toBeVisible();
  await expect(page.locator('[data-testid^="break-free-"]')).toHaveCount(0);
  await calm.scrollIntoViewIfNeeded();
  await shot(testInfo, '10-his-conditions-show-depth-reason-and-calm.png', page);

  // `/feel` alone lists what he feels and changes nothing.
  await poseBox(page).fill('/feel');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.locator('body')).toContainText(`Quiet Fury: depth 3 of 3. ${SECOND_REASON}`, {
    timeout: 30000,
  });
  await expect(furyState).toHaveText('Blazing');
  await shot(testInfo, '11-feel-alone-lists-and-changes-nothing.png', page);

  // A word with no reason is a free feeling: it joins his mood and costs nothing.
  await poseBox(page).fill('/feel Content');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.locator('body')).toContainText('You feel content.', { timeout: 30000 });
  const sheet = await page.request.get(`/api/character-sheets/${seed.daven_sheet_id}/`);
  expect((await sheet.json()).identity.mood).toEqual(['Quiet Fury', 'Content']);
  const sheetPage = await signedInPage(browser, 'e2e_test_account', seed.player_password);
  await sheetPage.goto(`/characters/${seed.daven_entry_id}`);
  await sheetPage.getByRole('button', { name: 'Physical', exact: true }).click();
  const moodRow = sheetPage.getByText('Quiet Fury, Content');
  await expect(moodRow).toBeVisible({ timeout: 30000 });
  await moodRow.scrollIntoViewIfNeeded();
  await shot(testInfo, '12-his-sheet-lists-his-mood.png', sheetPage);

  // Calm rolls his Composure and answers with one of its four lines.
  await calm.click();
  await expect(
    page.getByText(
      /You are calm again\.|You calm down a little\.|You do not calm down\.|You only feel it more\./
    )
  ).toBeVisible({ timeout: 30000 });
  // The roll changed the depth or left it, and the kindled panel follows the depth.
  await page.waitForTimeout(1500);
  await shot(testInfo, '13-calm-rolled.png', page);

  // The staff record keeps both reasons, and the word with no reason wrote no row.
  const staff = await signedInPage(browser, seed.staff_username, seed.staff_password);
  await staff.goto('/admin/arxii/mooddeclaration/');
  await expect(staff.locator('#result_list tbody tr')).toHaveCount(2);
  await shot(testInfo, '14-admin-declarations-kept.png', staff);
});
