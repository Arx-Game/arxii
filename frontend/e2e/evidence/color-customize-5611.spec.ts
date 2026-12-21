import { readFileSync } from 'node:fs';

import { test, expect, type Locator, type Page, type TestInfo } from '@playwright/test';

/**
 * #5611 evidence against a live server (no mocked /api/**): the Customize panel of a
 * color on the Appearance stage, and a customized coloring on a finished sheet.
 *
 * Needs the rows `integration_tests.live_seeds.seed_color_customize_spec` writes into an
 * `rt_` database, with its answer saved as JSON in the file COLOR_SEED names (seed again
 * before each run). Run with `just shot --spec` on this file; it is not part of CI.
 *
 * Every expected word comes from the issue: its Walkthrough table ("Auburn, deep",
 * "Auburn, deep, with light blonde streaks", "Green (left), grey (right)", "Teal
 * (sea-glass)") and its rulings (a color's name matches the color; a description clears
 * when the color moves to another band; a color the character may not have is refused).
 * The wheel colors were placed by hand against the seed's listed colors:
 *   #8a4433 is 17.9 from Auburn (close is under 26) and lighter than it;
 *   #3f9c8c and #35938a are far from every listed color, hue 170 and 174 (teal);
 *   #7d3fb0 is far from every listed color, hue 273 (violet);
 *   #3358a8 is 3.6 from Cobalt, a listed color this species does not list.
 */

const PASSWORD = 'TestPass123!';
const ACCOUNT = 'e2e_test_account';
const REFUSAL = 'Invalid color for current heritage.';

interface Seed {
  draft_id: number;
  uncanny_username: string;
  uncanny_draft_id: number;
  hair_trait_id: number;
  eye_trait_id: number;
  veteran_sheet_id: number;
  veteran_entry_id: number;
  veteran_name: string;
}

const seed = (): Seed =>
  JSON.parse(readFileSync(process.env.COLOR_SEED ?? '/tmp/color-seed.json', 'utf8')) as Seed;

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function openAppearance(page: Page, username: string) {
  await logIn(page, username);
  await page.setViewportSize({ width: 1440, height: 1500 });
  await page.goto('/characters/create');
  await expect(page.getByRole('heading', { name: 'Physical features' })).toBeVisible({
    timeout: 20000,
  });
}

/** One feature's line: its name, words, swatches and panel. */
const feature = (page: Page, name: string): Locator =>
  page.locator('.trait', { has: page.locator('.trait-h', { hasText: name }) });

const words = (row: Locator): Locator => row.locator('.trait-chosen');

/** The swatches of a feature's own row, or of its second color's row. */
const swatch = (row: Locator, group: RegExp, name: string): Locator =>
  row.getByRole('group', { name: group }).getByRole('button', { name, exact: true });

// Each test is one long walk on a real server.
test.setTimeout(120_000);

async function shot(info: TestInfo, name: string, target: Locator) {
  await target.screenshot({ path: info.outputPath(name) });
}

test('a player sets a shade, streaks, an eye each, and a refused color stays out', async ({
  page,
}, info) => {
  const s = seed();
  await openAppearance(page, ACCOUNT);
  const features = page.locator('.feature-grid');
  const hair = feature(page, 'Hair color');
  const eyes = feature(page, 'Eye color');
  const skin = feature(page, 'Skin tone');

  // Nothing chosen: the row of swatches as it was, and no Customize link.
  await expect(hair.getByRole('button', { name: 'Customize' })).toHaveCount(0);
  await shot(info, '01-nothing-chosen.png', features);

  // One swatch and nothing else: the name, and a Customize link at the end of the row.
  await swatch(hair, /Hair color/, 'Auburn').click();
  await expect(words(hair)).toHaveText('Auburn');
  await expect(hair.getByRole('button', { name: 'Customize' })).toBeVisible();
  await expect(hair.getByText('Shade')).toHaveCount(0);
  await shot(info, '02-one-swatch.png', features);

  // The deep shade keeps the color's name.
  await hair.getByRole('button', { name: 'Customize' }).click();
  await hair.getByRole('button', { name: 'Hair color: Deep' }).click();
  await expect(words(hair)).toHaveText('Auburn, deep');
  await shot(info, '03-shade.png', features);

  // Streaks of light blonde read with their place.
  await hair.getByRole('combobox').selectOption('streaks');
  await swatch(hair, /Streaks/, 'Blonde').click();
  await hair.getByRole('button', { name: 'Streaks: Light' }).click();
  await expect(words(hair)).toHaveText('Auburn, deep, with light blonde streaks');
  await shot(info, '04-streaks.png', features);

  // A teal off the wheel: this character has no parent with such a color.
  await hair.getByLabel('Hair: Color', { exact: true }).fill('#3f9c8c');
  await expect(hair.getByRole('alert')).toHaveText(REFUSAL);
  await expect(words(hair)).toHaveText('Auburn, deep, with light blonde streaks');
  await shot(info, '05-refused.png', features);
  // And a color close to another line's listed color.
  await hair.getByLabel('Hair: Color', { exact: true }).fill('#3358a8');
  await expect(hair.getByRole('alert')).toHaveText(REFUSAL);
  // The API refuses the same two, whatever the page does.
  const token =
    (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
  for (const color of ['#3f9c8c', '#3358a8']) {
    const refused = await page.request.post('/api/character-creation/draft-colorings/', {
      headers: { 'X-CSRFToken': token },
      data: { trait: s.hair_trait_id, base: { color_hex: color } },
    });
    expect(refused.status()).toBe(400);
    expect(await refused.json()).toEqual({ color: [REFUSAL] });
  }

  // A color off the wheel that lands near Auburn is named Auburn, by where it falls.
  await hair.getByLabel('Hair: Color', { exact: true }).fill('#8a4433');
  await expect(words(hair)).toHaveText('Auburn, light, with light blonde streaks');
  await expect(hair.getByRole('alert')).toHaveCount(0);
  await hair.getByRole('button', { name: 'Done' }).click();
  await shot(info, '06-wheel-near-auburn.png', features);

  // An eye each reads left and right. The swatch, the link and the pattern are pressed
  // without a pause: the swatch's own save is still out when the pattern is chosen.
  await swatch(eyes, /Eye color/, 'Green').click();
  await eyes.getByRole('button', { name: 'Customize' }).click();
  await eyes.getByRole('combobox').selectOption('each_eye');
  await swatch(eyes, /Right eye/, 'Grey').click();
  await expect(words(eyes)).toHaveText('Green (left), grey (right)');
  await shot(info, '07-an-eye-each.png', features);
  // Colored Pupil Rings, in the same two colors.
  await eyes.getByRole('combobox').selectOption('ring');
  await expect(words(eyes)).toHaveText('Green, with a grey ring');
  await eyes.getByRole('combobox').selectOption('each_eye');
  await expect(words(eyes)).toHaveText('Green (left), grey (right)');
  await eyes.getByRole('button', { name: 'Done' }).click();

  // Skin takes a shade and no pattern.
  await swatch(skin, /Skin tone/, 'Olive').click();
  await skin.getByRole('button', { name: 'Customize' }).click();
  await expect(skin.getByRole('combobox')).toHaveCount(0);
  await skin.getByRole('button', { name: 'Skin tone: Light' }).click();
  await expect(words(skin)).toHaveText('Olive, light');
  await shot(info, '08-skin-shade.png', features);
  await skin.getByRole('button', { name: 'Done' }).click();

  // The page as a player who is finished leaves it, and the side panel in the same words.
  const rail = page.locator('aside');
  await expect(rail).toContainText('Auburn, light, with light blonde streaks');
  await expect(rail).toContainText('Green (left), grey (right)');
  await expect(rail).toContainText('Olive, light');
  await page.screenshot({ path: info.outputPath('09-whole-stage.png') });

  // What the server holds, read back after a reload.
  await page.reload();
  await expect(words(feature(page, 'Hair color'))).toHaveText(
    'Auburn, light, with light blonde streaks'
  );
  const draft = (await (
    await page.request.get(`/api/character-creation/drafts/${s.draft_id}/`)
  ).json()) as { colorings: { trait_name: string; words: string }[] };
  expect(draft.colorings.map((row) => [row.trait_name, row.words]).sort()).toEqual([
    ['eye_color', 'Green (left), grey (right)'],
    ['hair_color', 'Auburn, light, with light blonde streaks'],
    ['skin_tone', 'Olive, light'],
  ]);

  // Review lays the whole draft out as its sheet will read: the same three lines.
  const stageLink = (name: string) =>
    page.locator('.interview .toc-list a').filter({ hasText: name });
  await stageLink('Review').click();
  const reviewed = page.getByRole('region', { name: 'Appearance', exact: true });
  await expect(reviewed).toContainText('Auburn, light, with light blonde streaks', {
    timeout: 20000,
  });
  await expect(reviewed).toContainText('Green (left), grey (right)');
  await expect(reviewed).toContainText('Olive, light');
  await shot(info, '09b-review.png', reviewed);
  await stageLink('Appearance').click();
  await expect(page.getByRole('heading', { name: 'Physical features' })).toBeVisible({
    timeout: 20000,
  });

  // Pressing the chosen swatch again clears the feature and everything set on it.
  const skinAgain = feature(page, 'Skin tone');
  await swatch(skinAgain, /Skin tone/, 'Olive').click();
  await expect(words(skinAgain)).toHaveText('');
  await expect(skinAgain.getByRole('button', { name: 'Customize' })).toHaveCount(0);
});

test('a finished character’s sheet reads and draws the coloring', async ({ page }, info) => {
  const s = seed();
  await logIn(page, ACCOUNT);
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto(`/characters/${s.veteran_entry_id}`);
  await page.getByRole('button', { name: 'Physical', exact: true }).click();
  const row = (label: string) =>
    page
      .locator('dt', { hasText: new RegExp(`^${label}$`) })
      .locator('xpath=following-sibling::dd[1]');
  await expect(row('Hair color')).toContainText('Auburn, deep, with light blonde streaks');
  await expect(row('Eye color')).toContainText('Green (left), grey (right)');
  await expect(row('Skin tone')).toContainText('Olive, light');
  // The mix is drawn after the words: one disc for the hair, two for the eyes.
  await expect(row('Hair color').getByTestId('coloring').locator('.rounded-full')).toHaveCount(1);
  await expect(row('Eye color').getByTestId('coloring').locator('.rounded-full')).toHaveCount(2);
  await shot(info, '10-sheet.png', page.locator('.refsheet-columns-even').first());
});

test('a character with an uncanny parent names, describes and moves such a color', async ({
  page,
}, info) => {
  const s = seed();
  await openAppearance(page, s.uncanny_username);
  const features = page.locator('.feature-grid');
  const hair = feature(page, 'Hair color');

  // The option that stands for such a color is no swatch of its own: it has no color.
  await expect(swatch(hair, /Hair color/, 'Multihued')).toBeVisible();
  await expect(swatch(hair, /Hair color/, 'Uncanny')).toHaveCount(0);
  await swatch(hair, /Hair color/, 'Auburn').click();
  await hair.getByRole('button', { name: 'Customize' }).click();

  // The same teal the other character was refused is named by its band and tagged.
  await hair.getByLabel('Hair color: Color', { exact: true }).fill('#3f9c8c');
  await expect(words(hair)).toHaveText('Teal');
  await expect(hair.getByText('Uncanny', { exact: true })).toBeVisible();
  await expect(hair.getByRole('button', { name: 'Teal', exact: true })).toBeVisible();

  // The player's own words follow the name in brackets.
  const describe = hair.getByLabel('Hair color: Enter Uncanny color description');
  await expect(describe).toHaveAttribute('placeholder', 'Hair color:');
  await describe.fill('sea-glass');
  await expect(words(hair)).toHaveText('Teal (sea-glass)');
  await shot(info, '11-uncanny-described.png', features);

  // A small move inside the band keeps the description.
  await hair.getByLabel('Hair color: Color', { exact: true }).fill('#35938a');
  await expect(describe).toHaveValue('sea-glass');
  await describe.blur();
  await expect(words(hair)).toHaveText('Teal (sea-glass)');

  // A move to another band clears it: the words were written for the teal.
  await hair.getByLabel('Hair color: Color', { exact: true }).fill('#7d3fb0');
  await expect(words(hair)).toHaveText('Violet');
  await expect(describe).toHaveValue('');
  await shot(info, '12-uncanny-moved.png', features);

  const draft = (await (
    await page.request.get(`/api/character-creation/drafts/${s.uncanny_draft_id}/`)
  ).json()) as { colorings: { words: string; base_color: { description: string } }[] };
  expect(draft.colorings.map((row) => [row.words, row.base_color.description])).toEqual([
    ['Violet', ''],
  ]);
});
