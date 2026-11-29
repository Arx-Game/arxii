import { readFileSync } from 'node:fs';
import { Socket } from 'node:net';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test';

/**
 * Review evidence for #5346, against a live server (no mocked /api/**), run by
 * `just shot --spec e2e/evidence/help-entries-5346.spec.ts` on the `rt_5346` database.
 *
 * Needs the rows `integration_tests.live_seeds.seed_help_entries_spec` writes (its result
 * is the JSON file named by HELP_ENTRIES_SEED): a player and a staff account, each with a
 * creation draft open on the Heritage stage; the headings "Your Heritage" (with a paragraph
 * under it), "Beginnings" and "Gender"; the help entries "Beginnings" (mouse-over text, two
 * paragraphs of main text, the alias "beginning"), "Your Heritage" and one named after the
 * beginning the stage lists, whose text is a script tag. No entry is named "Gender".
 *
 * The staff test rewords a heading, empties a paragraph and writes a new entry, so run the
 * seed again before a second run. Every expectation here comes from the owner's rulings in
 * the issue, never from what the page happens to print.
 */

const VIEWPORT = { width: 1440, height: 900 };

interface Seed {
  player_username: string;
  player_password: string;
  staff_username: string;
  staff_password: string;
  gm_username: string;
  gm_password: string;
  read_locked_entry_id: number;
  view_locked_entry_id: number;
  beginnings_entry_id: number;
  heritage_entry_id: number;
  beginnings_row_name: string;
  area_name: string;
  beginnings_hover: string;
  beginnings_text: string;
  heritage_paragraph: string;
  hostile_text: string;
}

function readSeed(): Seed {
  return JSON.parse(
    readFileSync(process.env.HELP_ENTRIES_SEED ?? '/tmp/help-entries-seed.json', 'utf8')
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

/** The Heritage stage of the signed-in account's draft, once its headings have drawn. */
async function openHeritage(page: Page): Promise<Locator> {
  await page.goto('/characters/create');
  const main = page.locator('.chapter-main');
  await expect(main.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 20000 });
  await expect(main.locator('#beginnings')).toBeVisible();
  return main;
}

/** A linked heading or label: the button a word becomes when it has a help entry. */
function word(scope: Locator, name: string): Locator {
  return scope.locator('button.help-word', { hasText: new RegExp(`^${name}$`) });
}

async function csrf(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '';
}

test.describe.configure({ mode: 'serial' });
test.use({ viewport: VIEWPORT });

test.describe('Help entries on headings and field labels (#5346)', () => {
  test('a player reads help from the word, and nothing without an entry changed', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.player_username, seed.player_password);
    const main = await openHeritage(page);
    const aside = page.locator('.chapter > aside');
    const beginnings = word(main, 'Beginnings');

    // Screen 4: which words are linked. "Your Heritage" and "Beginnings" have entries.
    await expect(word(main, 'Your Heritage')).toBeVisible();
    await expect(beginnings).toBeVisible();
    // "Gender" has no entry: the heading holds its words and nothing else.
    const gender = main.locator('#gender');
    await expect(gender).toHaveText('Gender');
    expect(await gender.evaluate((el) => el.children.length)).toBe(0);
    expect(await gender.evaluate((el) => getComputedStyle(el).cursor)).not.toBe('help');
    // The beginning the stage lists is already clickable. An entry carries its name, and
    // it is still not linked.
    await expect(main.getByText(seed.beginnings_row_name).first()).toBeVisible();
    await expect(word(main, seed.beginnings_row_name)).toHaveCount(0);
    // No Edit switch and no Edit mark for a player.
    await expect(page.getByRole('switch', { name: 'Edit' })).toHaveCount(0);
    await expect(page.locator('.help-edit-mark')).toHaveCount(0);
    await shot(testInfo, '04-which-words-are-linked.png', page);

    // Screen 2: the mouse rests on the word.
    await beginnings.hover();
    const hover = page.locator('.help-hover');
    await expect(hover).toHaveText(seed.beginnings_hover);
    await shot(testInfo, '02-mouse-over.png', page);
    await page.mouse.move(5, 5);
    await expect(hover).toHaveCount(0);
    // The same text on keyboard focus.
    await beginnings.focus();
    await expect(hover).toHaveText(seed.beginnings_hover);
    await page.keyboard.press('Escape');

    // Screen 3: a click opens the entry at the top of the side panel, and it stays.
    await beginnings.click();
    const card = aside.locator('.help-card');
    await expect(card.locator('.help-text')).toHaveCount(2);
    await expect(card).toContainText('where your character was raised and by whom');
    await expect(card).not.toContainText(seed.beginnings_hover);
    expect(await aside.evaluate((el) => el.firstElementChild?.className)).toBe('help-card');
    await page.mouse.move(5, 5);
    await expect(hover).toHaveCount(0);
    await shot(testInfo, '03-entry-in-the-side-panel.png', page);
    // The page behind stays usable: choosing the beginning leaves the entry open.
    await main.getByText(seed.beginnings_row_name).first().click();
    await expect(card).toBeVisible();
    // A second word replaces it, and clicking that word again closes it.
    await word(main, 'Your Heritage').click();
    await expect(card).toContainText('What your character is, before anything else.');
    await expect(aside.locator('.help-card')).toHaveCount(1);
    await word(main, 'Your Heritage').click();
    await expect(aside.locator('.help-card')).toHaveCount(0);

    // Stage one: the heading is linked, and the realm it lists is not, although a help
    // entry carries the realm's name. A realm is already clickable and opens its own lore.
    const stages = page.getByRole('navigation', { name: 'Character creation stages' });
    await stages.getByText('Origin', { exact: true }).click();
    await expect(word(main, 'Choose Your Origin')).toBeVisible();
    await expect(main.getByText(seed.area_name).first()).toBeVisible();
    await expect(word(main, seed.area_name)).toHaveCount(0);
    await word(main, 'Choose Your Origin').hover();
    await expect(hover).toHaveText('The realm your character starts in.');
    await shot(testInfo, '05-stage-one-heading-linked-realm-not.png', page);
    await page.mouse.move(5, 5);
    // Back to stage two, where the other tests open the draft.
    await stages.getByText('Heritage', { exact: true }).click();
    await expect(main.locator('#beginnings')).toBeVisible();
  });

  test('a player cannot save anything, whatever request they send', async ({ browser }) => {
    const seed = readSeed();
    const page = await signedInPage(browser, seed.player_username, seed.player_password);
    await openHeritage(page);
    const headers = { 'X-CSRFToken': await csrf(page), 'Content-Type': 'application/json' };
    const words = { name: 'Beginnings', text: 'Defaced.', hover_text: 'Defaced.', aliases: [] };
    const attempts: [string, string, object][] = [
      ['POST', '/api/help/entries/', { ...words, name: 'Defaced' }],
      ['PUT', `/api/help/entries/${seed.beginnings_entry_id}/`, words],
      ['PATCH', `/api/help/entries/${seed.beginnings_entry_id}/`, words],
      ['DELETE', `/api/help/entries/${seed.beginnings_entry_id}/`, {}],
      ['POST', `/api/help/entries/${seed.beginnings_entry_id}/restore/`, { version: 1 }],
      ['GET', `/api/help/entries/${seed.beginnings_entry_id}/versions/`, {}],
      ['PUT', '/api/character-creation/copy/heritage_heading/', { text: 'Defaced.' }],
      ['PUT', '/api/character-creation/copy/heritage_intro/', { text: '' }],
      ['POST', '/api/character-creation/copy/heritage_intro/restore/', { version: 1 }],
      ['GET', '/api/character-creation/copy/heritage_heading/versions/', {}],
      ['GET', '/api/character-creation/copy/', {}],
    ];
    for (const [method, url, data] of attempts) {
      const response = await page.request.fetch(url, {
        method,
        headers,
        data: method === 'GET' ? undefined : data,
      });
      expect([403, 405], `${method} ${url}`).toContain(response.status());
    }
    // Nothing changed: the entry and the page's own copy read as they were seeded.
    const entry = await (
      await page.request.get(`/api/help/entries/${seed.beginnings_entry_id}/`)
    ).json();
    expect(entry.text).toBe(seed.beginnings_text);
    const copy = await (await page.request.get('/api/character-creation/explanations/')).json();
    expect(copy.heritage_heading).toBe('Your Heritage');
    expect(copy.heritage_intro).toBe(seed.heritage_paragraph);
  });

  test('what the server answers: hidden entries, refused saves, a game master', async ({
    browser,
  }) => {
    const seed = readSeed();
    // Each line printed here is one request and what the live server answered, for the
    // PR's evidence. The assertions hold the same facts.
    const said = (what: string, status: number, body: unknown) =>
      console.log(`EVIDENCE ${what} -> ${status} ${JSON.stringify(body)}`);

    // An entry staff hid by its read lock, and one hidden by its view lock.
    const player = await signedInPage(browser, seed.player_username, seed.player_password);
    await openHeritage(player);
    const list = await player.request.get('/api/help/entries/?page_size=200');
    const names = ((await list.json()).results as { name: string }[]).map((row) => row.name);
    said('player GET /api/help/entries/ (names)', list.status(), names);
    expect(names).not.toContain('Wardens');
    expect(names).not.toContain('Ledger');
    expect(names).toContain('Beginnings');
    for (const [label, id] of [
      ['read-locked "Wardens"', seed.read_locked_entry_id],
      ['view-locked "Ledger"', seed.view_locked_entry_id],
    ] as const) {
      const byId = await player.request.get(`/api/help/entries/${id}/`);
      said(`player GET the ${label} entry by id`, byId.status(), await byId.json());
      expect(byId.status()).toBe(404);
    }

    const staff = await signedInPage(browser, seed.staff_username, seed.staff_password);
    await openHeritage(staff);
    const staffList = await staff.request.get('/api/help/entries/?page_size=200');
    const staffNames = ((await staffList.json()).results as { name: string }[]).map(
      (row) => row.name
    );
    said('staff GET /api/help/entries/ (names)', staffList.status(), staffNames);
    expect(staffNames).toEqual(expect.arrayContaining(['Wardens', 'Ledger']));

    // Saves the server refuses even from staff, and the rows read back afterwards.
    const headers = { 'X-CSRFToken': await csrf(staff), 'Content-Type': 'application/json' };
    const entryUrl = `/api/help/entries/${seed.beginnings_entry_id}/`;
    const send = async (page: Page, method: string, url: string, data: object, h = headers) => {
      const response = await page.request.fetch(url, { method, headers: h, data });
      return { status: response.status(), body: await response.json().catch(() => null) };
    };
    const words = (name: string, aliases: string[] = []) => ({
      name,
      text: 'Other words.',
      hover_text: '',
      aliases,
    });

    const nameTaken = await send(staff, 'POST', '/api/help/entries/', words('beginnings'));
    said(
      'staff POST an entry named "beginnings" (a name another entry has)',
      nameTaken.status,
      nameTaken.body
    );
    expect(nameTaken.status).toBe(400);
    const aliasTaken = await send(
      staff,
      'POST',
      '/api/help/entries/',
      words('Fresh', ['Beginning'])
    );
    said(
      'staff POST an entry with the alias "Beginning" (another entry\'s alias)',
      aliasTaken.status,
      aliasTaken.body
    );
    expect(aliasTaken.status).toBe(400);
    const partial = await send(staff, 'PUT', entryUrl, { name: 'Beginnings', text: 'x' });
    said(
      'staff PUT that leaves out the mouse-over text and the aliases',
      partial.status,
      partial.body
    );
    expect(partial.status).toBe(400);
    const patched = await send(staff, 'PATCH', entryUrl, { text: 'x' });
    said('staff PATCH', patched.status, patched.body);
    expect(patched.status).toBe(405);
    const onto = await send(staff, 'PUT', '/api/character-creation/copy/heritage_heading/', {
      text: 'Beginnings',
    });
    said(
      'staff PUT the heading "Your Heritage" reworded to "Beginnings" (another entry\'s name)',
      onto.status,
      onto.body
    );
    expect(onto.status).toBe(400);

    // A game master who is not staff.
    const gm = await signedInPage(browser, seed.gm_username, seed.gm_password);
    await gm.goto('/');
    const gmHeaders = { 'X-CSRFToken': await csrf(gm), 'Content-Type': 'application/json' };
    const gmEntry = await send(gm, 'PUT', entryUrl, words('Beginnings'), gmHeaders);
    said('senior GM (not staff) PUT a help entry', gmEntry.status, gmEntry.body);
    expect(gmEntry.status).toBe(403);
    const gmCopy = await send(
      gm,
      'PUT',
      '/api/character-creation/copy/heritage_heading/',
      { text: 'Defaced.' },
      gmHeaders
    );
    said('senior GM (not staff) PUT a heading', gmCopy.status, gmCopy.body);
    expect(gmCopy.status).toBe(403);

    // Everything reads back as it was seeded.
    const entry = await (await staff.request.get(entryUrl)).json();
    said('read back: the "Beginnings" entry', 200, entry);
    expect(entry.text).toBe(seed.beginnings_text);
    expect(entry.hover_text).toBe(seed.beginnings_hover);
    expect(entry.aliases).toEqual(['beginning']);
    const all = await staff.request.get('/api/help/entries/?page_size=200');
    const after = ((await all.json()).results as { name: string }[]).map((row) => row.name);
    said('read back: every entry name', all.status(), after);
    expect(after).not.toContain('Fresh');
    const copy = await (await staff.request.get('/api/character-creation/explanations/')).json();
    said('read back: the heading', 200, copy.heritage_heading);
    expect(copy.heritage_heading).toBe('Your Heritage');
  });

  test('on a narrow window and on a phone the entry comes from the screen edge', async ({
    browser,
  }, testInfo) => {
    const seed = readSeed();
    for (const [name, viewport] of [
      ['11-narrow-window.png', { width: 1000, height: 800 }],
      ['12-phone.png', { width: 390, height: 844 }],
    ] as const) {
      const context = await browser.newContext({ viewport });
      const page = await context.newPage();
      await page.goto('/login');
      await page.getByPlaceholder('Username or Email').fill(seed.player_username);
      await page.getByPlaceholder('Password').fill(seed.player_password);
      await page.getByRole('button', { name: 'Log In', exact: true }).click();
      await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
      const main = await openHeritage(page);
      const beginnings = word(main, 'Beginnings');
      await beginnings.scrollIntoViewIfNeeded();
      await beginnings.click();
      // The stage's own side panel sits under the text at this width, so the entry is
      // not drawn inside it: it comes in a sheet, and the page behind stays usable.
      const sheet = page.locator('.help-sheet');
      await expect(sheet.locator('.help-text')).toHaveCount(2);
      await expect(page.locator('.chapter > aside .help-card')).toHaveCount(0);
      // Measure once the sheet has finished sliding in.
      await sheet.evaluate(async (el) => {
        await Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished));
      });
      const box = await sheet.boundingBox();
      expect(box).not.toBeNull();
      if (viewport.width <= 640) {
        // A phone: the sheet rises from the bottom and spans the screen.
        expect(Math.round(box!.y + box!.height)).toBe(viewport.height);
        expect(Math.round(box!.width)).toBe(viewport.width);
      } else {
        // A narrow window: the sheet comes from the right edge.
        expect(Math.round(box!.x + box!.width)).toBe(viewport.width);
      }
      await shot(testInfo, name, page);
      // Clicking the word again closes it; so does the sheet's own Close.
      await sheet.getByRole('button', { name: 'Close' }).click();
      await expect(page.locator('.help-sheet')).toHaveCount(0);
      await context.close();
    }
  });

  test('staff edit in place: the switch, a new entry, a reworded heading, the question and a restore', async ({
    browser,
  }, testInfo) => {
    test.setTimeout(180_000);
    const seed = readSeed();
    const page = await signedInPage(browser, seed.staff_username, seed.staff_password);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('dialog', (dialog) => {
      errors.push(`dialog: ${dialog.message()}`);
      void dialog.dismiss();
    });
    const main = await openHeritage(page);
    const aside = page.locator('.chapter > aside');

    // With the switch off, staff see the player's page.
    const editSwitch = page.getByRole('switch', { name: 'Edit' });
    await expect(editSwitch).toBeVisible();
    await expect(page.locator('.help-edit-mark')).toHaveCount(0);

    // Screen 5: Edit on. Every heading carries a mark, the ones with no entry included.
    await editSwitch.click();
    await expect(main.getByRole('button', { name: 'Edit Your Heritage' })).toBeVisible();
    await expect(main.getByRole('button', { name: 'Edit Gender' })).toBeVisible();

    // A first write asks nothing: "Gender" gets its entry and lights up at once.
    await main.getByRole('button', { name: 'Edit Gender' }).click();
    const editor = aside.locator('.help-editor');
    await expect(editor.getByLabel('Help: text')).toBeVisible();
    await expect(editor.getByLabel('Paragraph under it')).toHaveCount(0);
    await editor.getByLabel('Help: mouse-over text').fill('How your character is addressed.');
    await editor.getByLabel('Help: text').fill('Gender sets the words used for your character.');
    await editor.getByRole('button', { name: 'Save' }).click();
    await expect(editor.getByRole('status')).toHaveText('Saved.');
    await expect(editor.getByRole('alertdialog')).toHaveCount(0);
    await expect(word(main, 'Gender')).toBeVisible();

    // Help text is letters, never code: a script saved as an entry's two texts shows as it
    // was typed, on the mouse-over and in the panel, and nothing runs.
    await editor.getByLabel('Help: mouse-over text').fill(seed.hostile_text);
    await editor.getByLabel('Help: text').fill(seed.hostile_text);
    await editor.getByRole('button', { name: 'Save' }).click();
    await editor.getByRole('button', { name: 'Replace and save' }).click();
    await expect(editor.getByRole('status')).toHaveText('Saved.');
    await word(main, 'Gender').hover();
    await expect(page.locator('.help-hover')).toHaveText(seed.hostile_text);
    await word(main, 'Gender').click();
    const hostile = aside.locator('.help-card');
    await expect(hostile.locator('.help-text')).toHaveText(seed.hostile_text);
    expect(await hostile.locator('script, img').count()).toBe(0);
    expect(await page.evaluate(() => (window as { helpHacked?: boolean }).helpHacked)).toBe(
      undefined
    );
    expect(errors).toEqual([]);
    await page.mouse.move(5, 5);
    await expect(page.locator('.help-hover')).toHaveCount(0);
    await shot(testInfo, '10-a-script-shown-as-letters.png', page);
    await word(main, 'Gender').click();
    await expect(aside.locator('.help-card')).toHaveCount(0);

    // The heading editor holds the heading, its paragraph and its help entry, and no
    // lock, category or delete control.
    await main.getByRole('button', { name: 'Edit Your Heritage' }).click();
    await expect(editor.getByLabel('Heading')).toHaveValue('Your Heritage');
    await expect(editor.getByLabel('Paragraph under it')).toHaveValue(seed.heritage_paragraph);
    await expect(editor.getByLabel('Help: text')).toHaveValue(
      'What your character is, before anything else.'
    );
    await expect(editor.getByLabel(/lock|category/i)).toHaveCount(0);
    await expect(editor.getByRole('button', { name: /delete|remove/i })).toHaveCount(0);
    await shot(testInfo, '06-edit-switched-on.png', page);

    // Reword the heading and empty the paragraph. The save asks first and shows what was
    // there; Cancel leaves the page as it was.
    await editor.getByLabel('Heading').fill('Heritage');
    await editor.getByLabel('Paragraph under it').fill('');
    await editor.getByRole('button', { name: 'Save' }).click();
    const ask = editor.getByRole('alertdialog');
    await expect(ask).toContainText('Your Heritage');
    await expect(ask).toContainText(seed.heritage_paragraph);
    await shot(testInfo, '07-the-question-before-a-save.png', page);
    await ask.getByRole('button', { name: 'Cancel' }).click();
    await expect(main.getByRole('heading', { level: 1 })).toContainText('Your Heritage');
    await expect(main.getByText(seed.heritage_paragraph)).toBeVisible();

    await editor.getByRole('button', { name: 'Save' }).click();
    await editor.getByRole('button', { name: 'Replace and save' }).click();
    await expect(editor.getByRole('status')).toHaveText('Saved.');
    // The heading reads "Heritage", is still linked, and the paragraph left no gap.
    await expect(word(main, 'Heritage')).toBeVisible();
    await expect(main.getByText(seed.heritage_paragraph)).toHaveCount(0);
    await expect(main.locator('.leaf-body')).toHaveCount(0);
    // The entry was renamed with it and kept the old words as an alias.
    const renamed = await (
      await page.request.get(`/api/help/entries/${seed.heritage_entry_id}/`)
    ).json();
    expect(renamed.name).toBe('Heritage');
    expect(renamed.aliases).toEqual(['your heritage']);
    expect(renamed.text).toBe('What your character is, before anything else.');
    await aside.evaluate((el) => el.scrollTo(0, 0));
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(testInfo, '08-heading-reworded-help-kept.png', page);

    // The emptied paragraph is listed under its field. Restoring puts it back on the page.
    const versions = editor.getByRole('list', { name: 'Earlier versions' });
    await expect(versions.first()).toBeVisible();
    await expect(editor.getByText('Earlier versions').first()).toBeVisible();
    await editor.getByLabel('Help: mouse-over text').scrollIntoViewIfNeeded();
    await shot(testInfo, '09-earlier-versions.png', editor);
    await versions.nth(1).getByRole('button', { name: 'Restore' }).click();
    await expect(main.getByText(seed.heritage_paragraph)).toBeVisible();
    await expect(editor.getByLabel('Paragraph under it')).toHaveValue(seed.heritage_paragraph);

    // The admin's Help entries page holds the same entries, with the staff account
    // recorded on the one written in place.
    await page.goto('/admin/help/helpentry/');
    await expect(page.getByRole('link', { name: 'Gender', exact: true })).toBeVisible();
    await page.getByRole('link', { name: 'Gender', exact: true }).click();
    await expect(page.getByLabel('Mouse-over text')).toHaveValue(seed.hostile_text);
    await expect(page.getByLabel('Aliases')).toBeVisible();
    await shot(testInfo, '01-the-admin-help-entry.png', page);

    // Nothing deletes from the web, staff included, and a save changes words only.
    const headers = { 'X-CSRFToken': await csrf(page), 'Content-Type': 'application/json' };
    for (const url of [
      `/api/help/entries/${seed.beginnings_entry_id}/`,
      '/api/character-creation/copy/heritage_heading/',
    ]) {
      const refused = await page.request.fetch(url, { method: 'DELETE', headers });
      expect(refused.status(), `DELETE ${url}`).toBe(405);
    }
    const before = await (
      await page.request.get(`/api/help/entries/${seed.beginnings_entry_id}/`)
    ).json();
    const sneaky = await page.request.fetch(`/api/help/entries/${seed.beginnings_entry_id}/`, {
      method: 'PUT',
      headers,
      data: {
        name: 'Beginnings',
        text: before.text,
        hover_text: before.hover_text,
        aliases: before.aliases,
        category: 'Changed',
        locks: 'read:perm(Developer)',
        db_lock_storage: 'read:perm(Developer)',
        db_help_category: 'Changed',
      },
    });
    expect(sneaky.status()).toBe(200);
    expect((await sneaky.json()).category).toBe(before.category);
  });

  test('telnet help prints the main text and not the mouse-over text', async () => {
    const seed = readSeed();
    const port = Number(process.env.ARX_PORT_BASE ?? 4100);
    const said = await new Promise<string>((resolve, reject) => {
      const socket = new Socket();
      let heard = '';
      socket.on('data', (chunk) => {
        heard += chunk.toString('latin1');
      });
      socket.on('error', reject);
      socket.connect(port, '127.0.0.1', () => {
        setTimeout(() => {
          socket.write(`connect ${seed.player_username} ${seed.player_password}\r\n`);
        }, 1500);
        setTimeout(() => socket.write('help beginnings\r\n'), 4500);
        setTimeout(() => {
          socket.destroy();
          resolve(heard);
        }, 8000);
      });
    });
    expect(said).toContain('where your character was raised and by whom');
    expect(said).not.toContain(seed.beginnings_hover);
  });
});
