import { readFileSync } from 'node:fs';

import { test, expect, type Locator, type Page, type TestInfo } from '@playwright/test';

/**
 * Striking features (#5283), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_striking_features_spec` writes (the
 * real-test workflow seeds them after the server starts and writes the ids to the JSON
 * file named by STRIKING_SEED): only the three modifier targets for the qualities, with
 * no distinction or offer authored for them; e2e_striking_account's creation draft on the
 * Appearance stage with no feature chosen, no marking and no striking feature, on a
 * species that offers Hair color (Black and Auburn, with Cobalt outside its list) and Eye
 * color; Sable Marrow, a finished character that account plays, whose grey eyes are
 * alluring and menacing, whose burn scar is menacing under a mask and whose rope scar is
 * menacing and bare; and e2e_striking_viewer, who plays a stranger to her.
 *
 * The expected results are the owner's rulings on issue #5283 and its mock: a row is a
 * feature, a quality and a description; the first row costs nothing and each one after
 * costs 1 CG point; the price is said only in the hover on the button; a second row on a
 * feature shows the first row's description greyed; on the sheet a feature reads its value
 * with the description after it in brackets. Another player's page lists no marking,
 * covered or bare (ADR-5403-F; "No, only in room", 2026-12-08).
 */

const ACCOUNT = 'e2e_striking_account';
const VIEWER = 'e2e_striking_viewer';
const PASSWORD = 'TestPass123!';
const PRICE_LINE = 'Each additional striking feature after the first costs 1 CG point';
const EYE_WORDS = 'grey as a winter sea';

interface Seed {
  draft_id: number;
  hair_trait_id: number;
  eye_trait_id: number;
  black_option_id: number;
  blue_option_id: number;
  grey_option_id: number;
  veteran_sheet_id: number;
  veteran_entry_id: number;
}

interface StrikingRow {
  id: number;
  trait: number | null;
  trait_name: string;
  marking: number | null;
  quality: string;
}

interface Draft {
  cg_points_spent: number;
  striking_features: StrikingRow[];
  striking_qualities: { value: string; label: string }[];
  stage_errors: Record<string, string[]>;
  draft_data: {
    form_traits?: Record<string, number>;
    form_trait_descriptors?: Record<string, string>;
  };
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.STRIKING_SEED ?? '/tmp/striking-seed.json', 'utf8')
  ) as Seed;
}

async function logIn(page: Page, username: string) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
}

async function csrfToken(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
}

/** The draft as the server holds it now. */
async function savedDraft(page: Page, seed: Seed): Promise<Draft> {
  const res = await page.request.get(`/api/character-creation/drafts/${seed.draft_id}/`);
  expect(res.ok(), await res.text()).toBe(true);
  return (await res.json()) as Draft;
}

/** The draft's rows as the server holds them: "eye allure", "marking menace". */
const rowsOf = (draft: Draft, seed: Seed) =>
  draft.striking_features.map((row) => {
    let feature = 'marking';
    if (row.trait === seed.eye_trait_id) feature = 'eyes';
    if (row.trait === seed.hair_trait_id) feature = 'hair';
    return `${feature} ${row.quality}`;
  });

/** A row of the side panel, by its label. */
const railValue = (page: Page, label: string): Locator =>
  page
    .locator('.record-rail .row')
    .filter({ has: page.locator('dt', { hasText: label }) })
    .locator('dd');

/**
 * Writes one reading into the run's log. The evidence answer on a PR quotes what a run
 * saw, and a passing assertion alone does not say what the value was.
 */
const seen = (label: string, value: unknown) => {
  console.log(`[seen] ${label}: ${JSON.stringify(value)}`);
};

/**
 * How dark a field's text is drawn, from 0 (white) to 1 (black). Read by painting the
 * computed colour, so any CSS colour syntax works.
 */
async function inkDarkness(field: Locator): Promise<number> {
  return field.evaluate((el) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext('2d')!;
    const style = getComputedStyle(el);
    ctx.fillStyle = style.webkitTextFillColor || style.color;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
    return 1 - (r + g + b) / 765;
  });
}

async function shot(page: Page, info: TestInfo, name: string, target?: Locator) {
  const path = info.outputPath(name);
  if (target) {
    await target.screenshot({ path });
  } else {
    await page.screenshot({ path, fullPage: true });
  }
}

const rows = (page: Page): Locator => page.locator('.striking-row');
const addButton = (page: Page): Locator =>
  page.getByRole('button', { name: 'Add a striking feature', exact: true });

/** Wait until the server's rows read as expected, and return the draft. */
async function expectRows(page: Page, seed: Seed, expected: string[]): Promise<Draft> {
  await expect
    .poll(async () => rowsOf(await savedDraft(page, seed), seed), { timeout: 10000 })
    .toEqual(expected);
  return savedDraft(page, seed);
}

test.describe.configure({ mode: 'serial' });

test.describe('striking features', () => {
  test('a striking feature is one row, the first is free and each one after costs a point', async ({
    page,
  }, info) => {
    const seed = readSeed();
    await page.setViewportSize({ width: 1440, height: 900 });
    await logIn(page, ACCOUNT);
    await page.goto('/characters/create');
    const heading = page.getByRole('heading', { name: 'Striking features', exact: true });
    await expect(heading).toBeVisible({ timeout: 20000 });

    // Nothing is authored for a quality, and the three are on offer.
    const start = await savedDraft(page, seed);
    seen('qualities the server offers', start.striking_qualities);
    expect(start.striking_qualities.map((q) => q.label)).toEqual([
      'Alluring',
      'Menacing',
      'Majestic',
    ]);
    expect(start.striking_features).toEqual([]);
    const spent = start.cg_points_spent;
    seen('CG points spent before any row', spent);

    // With no row the block is its heading and one button; no counter, no tiers.
    await expect(rows(page)).toHaveCount(0);
    await expect(page.getByText(/feature points/i)).toHaveCount(0);
    await expect(page.locator('.tiers, .qualities')).toHaveCount(0);
    // No feature has a value yet, so there is nothing a row could sit on, and the
    // button that cannot be pressed says nothing of the price.
    await expect(addButton(page)).toBeDisabled();
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    await shot(page, info, '01-stage-no-feature-chosen-1440.png');

    // Choose the eyes and the hair. Cobalt is outside the species' list and not offered.
    await page.getByRole('button', { name: 'Grey', exact: true }).click();
    await page.getByRole('button', { name: 'Black', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Cobalt', exact: true })).toHaveCount(0);
    await expect(addButton(page)).toBeEnabled();

    // The price is said in the hover on the button, in the owner's words, and nowhere else.
    const tip = page.getByRole('tooltip');
    await expect(tip).toBeHidden();
    await addButton(page).hover();
    await expect(tip).toBeVisible();
    await expect(tip).toHaveText(PRICE_LINE);
    seen('hover text', await tip.innerText());
    // The box has finished fading in before it is read or photographed.
    await expect(tip).toHaveCSS('opacity', '1');
    const tipColours = await tip.evaluate((el) => {
      const style = getComputedStyle(el);
      return { background: style.backgroundColor, text: style.color };
    });
    seen('the hover box, as drawn', tipColours);
    expect(tipColours.background).not.toBe(tipColours.text);
    // The hover box hangs below the button, outside the block's own box.
    const buttonBox = (await addButton(page).boundingBox())!;
    const tipBox = (await tip.boundingBox())!;
    await page.screenshot({
      path: info.outputPath('02-hover-on-the-button.png'),
      clip: {
        x: buttonBox.x - 16,
        y: buttonBox.y - 56,
        width: Math.max(buttonBox.width, tipBox.width) + 32,
        height: tipBox.y + tipBox.height - buttonBox.y + 72,
      },
    });
    await page.mouse.move(0, 0);
    // Reaching the button by keyboard shows the same line.
    await addButton(page).focus();
    await expect(tip).toBeVisible();
    await page.locator('#age').focus();
    await expect(tip).toBeHidden();

    // The first row: free.
    await addButton(page).click();
    await expect(rows(page)).toHaveCount(1);
    await rows(page).first().getByRole('combobox', { name: 'Feature' }).selectOption({
      label: 'Eye color',
    });
    let draft = await expectRows(page, seed, ['eyes allure']);
    seen('after the first row', { rows: rowsOf(draft, seed), spent: draft.cg_points_spent });
    expect(draft.cg_points_spent).toBe(spent);

    // Its description is the eyes' own, saved when the field is left.
    const firstLine = rows(page).first().getByRole('textbox');
    await expect(firstLine).toHaveAttribute('placeholder', '<description>');
    await firstLine.fill(EYE_WORDS);
    await firstLine.blur();
    await expect
      .poll(async () => (await savedDraft(page, seed)).draft_data.form_trait_descriptors)
      .toEqual({ striking_eyes: EYE_WORDS });

    // The same feature again: the second row is Menacing, costs a point, and shows the
    // first row's words greyed.
    await addButton(page).click();
    await expect(rows(page)).toHaveCount(2);
    await rows(page).nth(1).getByRole('combobox', { name: 'Feature' }).selectOption({
      label: 'Eye color',
    });
    draft = await expectRows(page, seed, ['eyes allure', 'eyes menace']);
    seen('after the second row', { rows: rowsOf(draft, seed), spent: draft.cg_points_spent });
    expect(draft.cg_points_spent).toBe(spent + 1);
    const copy = rows(page).nth(1).getByRole('textbox');
    await expect(copy).toBeDisabled();
    await expect(copy).toHaveValue(EYE_WORDS);
    const greyed = await copy.evaluate((el) => {
      const style = getComputedStyle(el);
      return { fontStyle: style.fontStyle, borderBottomStyle: style.borderBottomStyle };
    });
    seen('the second row’s description, as drawn', greyed);
    expect(greyed).toEqual({ fontStyle: 'italic', borderBottomStyle: 'dotted' });
    // Greyed means grey: its ink is well short of the first row's (the mock draws it
    // at about half). Italic and dotted alone passed while it was nearly ink.
    const inks = {
      first: await inkDarkness(firstLine),
      copy: await inkDarkness(copy),
    };
    seen('darkness of the description ink, first row and greyed copy (0 to 1)', inks);
    expect(inks.copy).toBeLessThan(inks.first * 0.75);
    // It follows the first row as it is typed.
    await firstLine.fill('grey');
    await expect(copy).toHaveValue('grey');
    await firstLine.fill(EYE_WORDS);
    await firstLine.blur();
    // A quality the feature holds is not offered on it again.
    await expect(
      rows(page).nth(1).getByRole('combobox', { name: 'Quality' }).locator('option')
    ).toHaveText(['Menacing', 'Majestic']);

    // The side panel names each row, and its points line moved by one.
    await expect(railValue(page, 'Striking features')).toHaveText(
      'Alluring eye color, Menacing eye color'
    );
    seen('side panel', {
      striking: await railValue(page, 'Striking features').innerText(),
      points: await railValue(page, 'CG points').innerText(),
    });
    await shot(page, info, '03-stage-eyes-twice-1440.png');
    await shot(page, info, '04-block-eyes-twice.png', heading.locator('..'));

    // The server refuses the same feature and quality twice, and no point moves.
    const repeat = await page.request.post('/api/character-creation/draft-striking-features/', {
      data: { trait: seed.eye_trait_id, quality: 'allure' },
      headers: { 'X-CSRFToken': await csrfToken(page) },
    });
    seen('a repeated feature and quality', { status: repeat.status(), body: await repeat.json() });
    expect(repeat.status()).toBe(400);
    expect((await savedDraft(page, seed)).cg_points_spent).toBe(spent + 1);

    // A marking takes a row, and removing the marking takes the row and its point at once.
    // The marking's form is closed until "Add marking" opens it.
    await expect(page.locator('#mk-name')).toHaveCount(0);
    await page.getByRole('button', { name: 'Add marking', exact: true }).click();
    await page.locator('#mk-name').fill('Seam');
    await page.locator('#mk-kind').selectOption('scar');
    await page.locator('#mk-region').selectOption('face');
    await page.getByRole('button', { name: 'Save marking', exact: true }).click();
    await expect(page.locator('#mk-name')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Remove', exact: true })).toBeVisible();
    await addButton(page).click();
    await expect(rows(page)).toHaveCount(3);
    // A marking is listed with what and where it is.
    await rows(page).nth(2).getByRole('combobox', { name: 'Feature' }).selectOption({
      label: 'Seam (scar, face)',
    });
    draft = await expectRows(page, seed, ['eyes allure', 'eyes menace', 'marking allure']);
    seen('with a row on the marking', {
      rows: rowsOf(draft, seed),
      spent: draft.cg_points_spent,
    });
    expect(draft.cg_points_spent).toBe(spent + 2);
    await page.getByRole('button', { name: 'Remove', exact: true }).click();
    draft = await expectRows(page, seed, ['eyes allure', 'eyes menace']);
    seen('after the marking is removed', {
      rows: rowsOf(draft, seed),
      spent: draft.cg_points_spent,
    });
    expect(draft.cg_points_spent).toBe(spent + 1);
    await expect(rows(page)).toHaveCount(2);
    await expect(railValue(page, 'Striking features')).toHaveText(
      'Alluring eye color, Menacing eye color'
    );

    // A row on the hair opens every colour the trait has, and closes it when it goes.
    await addButton(page).click();
    await expect(rows(page)).toHaveCount(3);
    draft = await expectRows(page, seed, ['eyes allure', 'eyes menace', 'hair allure']);
    const cobalt = page.getByRole('button', { name: 'Cobalt', exact: true });
    await expect(cobalt).toBeVisible();
    await expect(cobalt).toHaveClass(/beyond/);
    await cobalt.click();
    await expect
      .poll(async () => (await savedDraft(page, seed)).draft_data.form_traits?.striking_hair)
      .toBe(seed.blue_option_id);
    draft = await savedDraft(page, seed);
    seen('with an off-species colour on a striking trait', {
      hair: draft.draft_data.form_traits?.striking_hair,
      appearanceErrors: draft.stage_errors['8'] ?? [],
    });
    expect((draft.stage_errors['8'] ?? []).join(' ')).not.toContain('not available');
    await shot(page, info, '05-stage-off-species-colour-1440.png');
    await page.getByRole('button', { name: 'Remove alluring hair color', exact: true }).click();
    draft = await expectRows(page, seed, ['eyes allure', 'eyes menace']);
    // The colour only a striking trait may hold is let go with its last row.
    await expect
      .poll(async () => (await savedDraft(page, seed)).draft_data.form_traits?.striking_hair)
      .toBeUndefined();
    await expect(cobalt).toHaveCount(0);

    // Removing the first row on a feature hands its description to the next row.
    await page.getByRole('button', { name: 'Remove alluring eye color', exact: true }).click();
    draft = await expectRows(page, seed, ['eyes menace']);
    seen('after the first row is removed', {
      rows: rowsOf(draft, seed),
      spent: draft.cg_points_spent,
    });
    expect(draft.cg_points_spent).toBe(spent);
    const handed = rows(page).first().getByRole('textbox');
    await expect(handed).toBeEnabled();
    await expect(handed).toHaveValue(EYE_WORDS);

    // Leave the stage as the next test finds it: the eyes twice.
    await addButton(page).click();
    await expect(rows(page)).toHaveCount(2);
    await rows(page).nth(1).getByRole('combobox', { name: 'Feature' }).selectOption({
      label: 'Eye color',
    });
    await expectRows(page, seed, ['eyes menace', 'eyes allure']);
  });

  test('the rows fit a phone', async ({ page }, info) => {
    const seed = readSeed();
    await page.setViewportSize({ width: 390, height: 844 });
    await logIn(page, ACCOUNT);
    await page.goto('/characters/create');
    const heading = page.getByRole('heading', { name: 'Striking features', exact: true });
    await expect(heading).toBeVisible({ timeout: 20000 });
    await expect(rows(page)).toHaveCount(2);
    const width = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    seen('page width at 390', width);
    expect(width.scroll).toBe(width.client);
    // The description takes its own line under the feature and the quality.
    const boxes = await rows(page)
      .first()
      .evaluate((row) => {
        const top = (selector: string) =>
          Math.round(row.querySelector(selector)!.getBoundingClientRect().top);
        return { feature: top('select'), line: top('input') };
      });
    seen('a row at 390: tops of the feature and the description', boxes);
    expect(boxes.line).toBeGreaterThan(boxes.feature);
    await heading.scrollIntoViewIfNeeded();
    await shot(page, info, '06-block-390.png', heading.locator('..'));
    // The side panel's long line fits inside the panel at this width.
    const panel = page.locator('.record-rail');
    await panel.scrollIntoViewIfNeeded();
    await expect(railValue(page, 'Striking features')).toBeVisible();
    await shot(page, info, '09-side-panel-390.png', panel);
    expect(await savedDraft(page, seed)).toBeTruthy();
  });

  test('the sheet reads the value, then the description, and lists the striking features', async ({
    page,
    browser,
  }, info) => {
    const seed = readSeed();
    await page.setViewportSize({ width: 1440, height: 900 });
    await logIn(page, ACCOUNT);

    // What the server says of Sable Marrow to her own player.
    const res = await page.request.get(`/api/character-sheets/${seed.veteran_sheet_id}/`);
    expect(res.ok(), await res.text()).toBe(true);
    const sheet = (await res.json()) as {
      appearance: {
        form_traits: { trait: string; value: string }[];
        striking_features: { feature: string; qualities: string[] }[];
      };
      bonuses: {
        rows: { target: string; total: number; sources: { label: string; value: number }[] }[];
      }[];
    };
    const bonuses = Object.fromEntries(
      sheet.bonuses.flatMap((group) => group.rows).map((row) => [row.target, row])
    );
    seen('owner: form traits', sheet.appearance.form_traits);
    seen('owner: striking features', sheet.appearance.striking_features);
    seen('owner: allure', bonuses.allure);
    seen('owner: menace', bonuses.menace);
    // +2 for each striking feature, with the feature as the source.
    expect(bonuses.allure.total).toBe(2);
    expect(bonuses.allure.sources).toEqual([{ label: 'Eye color', value: 2 }]);
    // The burn scar is under a mask and gives nothing: the eyes and the rope scar.
    expect(bonuses.menace.total).toBe(4);
    expect(bonuses.menace.sources.map((source) => source.label).sort()).toEqual([
      'Eye color',
      'Rope scar',
    ]);

    await page.goto(`/characters/${seed.veteran_entry_id}`);
    await page.getByRole('button', { name: 'Physical', exact: true }).click();
    const glance = (label: string): Locator =>
      page
        .locator('.refsheet-glance dt', { hasText: label })
        .locator('xpath=following-sibling::dd[1]');
    await expect(glance('Eye color').first()).toHaveText(`Grey (${EYE_WORDS})`);
    // A feature with no description reads its value alone.
    await expect(glance('Hair color')).toHaveText('Black');
    const block = page
      .getByRole('heading', { name: 'Striking features', exact: true })
      .locator('..');
    await expect(block).toBeVisible();
    const ownLines = await block
      .locator('.refsheet-glance')
      .evaluate((list) =>
        Array.from(list.querySelectorAll('dt')).map((dt) => [
          dt.textContent,
          dt.nextElementSibling?.textContent,
        ])
      );
    seen('owner: the Striking features block', ownLines);
    expect(ownLines).toEqual([
      ['Burn scar (face)', 'Menacing'],
      ['Eye color', 'Alluring, Menacing'],
      ['Rope scar (left arm)', 'Menacing'],
    ]);
    // The block does not repeat the description.
    await expect(block).not.toContainText(EYE_WORDS);
    await shot(page, info, '07-sheet-physical-owner-1440.png');

    // Another character's player reads the same page with no marking on it, covered or bare.
    const other = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const stranger = await other.newPage();
    await logIn(stranger, VIEWER);
    await stranger.goto(`/characters/${seed.veteran_entry_id}`);
    await stranger.getByRole('button', { name: 'Physical', exact: true }).click();
    const strangerGlance = stranger
      .locator('.refsheet-glance dt', { hasText: 'Eye color' })
      .first()
      .locator('xpath=following-sibling::dd[1]');
    await expect(strangerGlance).toHaveText(`Grey (${EYE_WORDS})`);
    const strangerBlock = stranger
      .getByRole('heading', { name: 'Striking features', exact: true })
      .locator('..');
    const theirLines = await strangerBlock
      .locator('.refsheet-glance')
      .evaluate((list) =>
        Array.from(list.querySelectorAll('dt')).map((dt) => [
          dt.textContent,
          dt.nextElementSibling?.textContent,
        ])
      );
    seen('another character: the Striking features block', theirLines);
    expect(theirLines).toEqual([['Eye color', 'Alluring, Menacing']]);
    await shot(stranger, info, '08-sheet-physical-stranger-1440.png');
    await other.close();

    // The owner's page on a phone: the long value fits its column.
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(glance('Eye color').first()).toHaveText(`Grey (${EYE_WORDS})`);
    const sheetWidth = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    seen('sheet width at 390', sheetWidth);
    expect(sheetWidth.scroll).toBe(sheetWidth.client);
    await shot(page, info, '10-sheet-physical-owner-390.png');
  });
});
