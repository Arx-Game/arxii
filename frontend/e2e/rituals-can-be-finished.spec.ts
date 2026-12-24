import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page, type TestInfo } from '@playwright/test';

/**
 * Rituals for several people, begun and finished on the web (#5765), against a live server
 * (no mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Three players, one browser session each. Needs the rows
 * `integration_tests.live_seeds.seed_rituals_spec` writes (the real-test workflow seeds them
 * after the server starts and writes what it made to the JSON file named by RITUALS_SEED):
 * e2e_rituals_ysmay plays Ysmay, who leans Abyssal and holds two resonances,
 * e2e_rituals_corvin plays Corvin, and e2e_rituals_wren plays Wren, who both lean Primal.
 * Twenty rites named "A Ritualspec rite ..." stand first in the list of rituals.
 *
 * The expected results are the issue's: a ritual that needs more than one person opens the
 * dialog that invites them; the player who begins it makes their own choices there; a covenant
 * can be founded; a Soul Tether can be completed and uses the resonance that was picked.
 */

const YSMAY_ACCOUNT = 'e2e_rituals_ysmay';
const CORVIN_ACCOUNT = 'e2e_rituals_corvin';
const WREN_ACCOUNT = 'e2e_rituals_wren';
const PASSWORD = 'TestPass123!';

interface Seed {
  ysmay: string;
  corvin: string;
  wren: string;
  ysmay_sheet_id: number;
  shield: string;
  blade: string;
  lantern: string;
  banner: string;
  resonance: string;
  resonance_id: number;
  other_resonance: string;
}

// Two sign-ins, and a page that asks the server again every five seconds.
test.setTimeout(90_000);

const readSeed = (): Seed =>
  JSON.parse(readFileSync(process.env.RITUALS_SEED ?? '/tmp/rituals-seed.json', 'utf8')) as Seed;

async function signedIn(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(username);
  await page.getByPlaceholder('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  return page;
}

/** The card of one ritual on the Rituals page. */
const cardOf = (page: Page, name: string) =>
  page
    .getByTestId('known-rituals-section')
    .locator('xpath=./div/div')
    .filter({ has: page.getByText(name, { exact: true }) });

async function openDialog(page: Page, ritual: string) {
  await page.goto('/rituals');
  await cardOf(page, ritual).getByRole('button', { name: 'Begin Session' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
}

async function invite(page: Page, name: string) {
  await page.getByTestId('invitee-search-input').fill(name);
  await page.getByRole('dialog').getByRole('button', { name, exact: true }).click();
  await expect(page.getByTestId('invitee-chips')).toContainText(name);
}

async function pick(page: Page, label: string, option: string) {
  await page.getByRole('combobox', { name: label }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}

const picture = (page: Page, info: TestInfo, name: string) =>
  page.screenshot({ path: info.outputPath(`${name}.png`) });

/** Sends the invitation, and has the other player answer it with one pick. */
async function sendAndAccept(
  page: Page,
  partner: Page,
  answer: { label: string; option: string },
  shot: (page: Page, name: string) => Promise<unknown>
) {
  await page.getByTestId('draft-submit-button').click();
  await page.waitForURL(/\/rituals\/sessions\/\d+$/);
  // Nobody but the player who began it has answered yet.
  const answers = page.getByTestId('participants-list');
  await expect(answers.getByText('Invited', { exact: true })).toHaveCount(1);

  await partner.goto(new URL(page.url()).pathname);
  await partner.getByTestId('respond-button').click();
  await pick(partner, answer.label, answer.option);
  await shot(partner, 'the-invitation-answered');
  await partner.getByTestId('accept-button').click();
  await expect(partner.getByRole('dialog')).toBeHidden();

  // The page of the player who began it asks the server again every five seconds.
  await expect(answers.getByText('Accepted', { exact: true })).toHaveCount(2, { timeout: 15000 });
  await expect(page.getByTestId('fire-button')).toBeEnabled();
  await page.getByTestId('fire-button').click();
  await page.waitForURL(/\/rituals$/);
}

/** Ysmay and Corvin found a covenant; Ysmay ends on its page. Returns its name. */
async function foundCovenant(ysmay: Page, corvin: Page, info: TestInfo): Promise<string> {
  const seed = readSeed();
  const covenant = `The Lantern Oath ${Date.now()}`;
  await openDialog(ysmay, 'Covenant Formation');
  await invite(ysmay, seed.corvin);
  await ysmay.getByLabel('Covenant name').fill(covenant);
  await pick(ysmay, 'Covenant type', 'Covenant of the Durance');
  await ysmay.getByLabel('Sworn objective').fill('Keep the light.');
  await expect(ysmay.getByTestId('draft-submit-button')).toBeDisabled();
  await pick(ysmay, 'Chosen covenant role', seed.shield);
  await picture(ysmay, info, 'the-founder-chooses-a-role');
  await sendAndAccept(
    ysmay,
    corvin,
    { label: 'Chosen covenant role', option: seed.blade },
    (page, name) => picture(page, info, name)
  );

  await ysmay.goto('/covenants');
  await ysmay
    .locator('div.rounded-xl')
    .filter({ hasText: covenant })
    .getByRole('link', { name: 'Detail' })
    .click();
  await ysmay.waitForURL(/\/covenants\/\d+$/);
  return covenant;
}

test('two players found a covenant from the Rituals page', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  const corvin = await signedIn(browser, CORVIN_ACCOUNT);
  const covenant = await foundCovenant(ysmay, corvin, info);
  const main = ysmay.getByRole('main');
  for (const words of [covenant, seed.ysmay, seed.shield, seed.corvin, seed.blade]) {
    await expect(main.getByText(words).first()).toBeVisible();
  }
  await picture(ysmay, info, 'the-covenant-they-founded');
});

test('a third player is inducted from the covenant page', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  const corvin = await signedIn(browser, CORVIN_ACCOUNT);
  const wren = await signedIn(browser, WREN_ACCOUNT);
  await foundCovenant(ysmay, corvin, info);
  const page = new URL(ysmay.url()).pathname;
  await expect(ysmay.getByTestId('member-row')).toHaveCount(2);

  await ysmay.getByTestId('induct-member-button').click();
  await expect(ysmay.getByRole('dialog')).toBeVisible();
  await invite(ysmay, seed.wren);
  await sendAndAccept(
    ysmay,
    wren,
    { label: 'Chosen covenant role', option: seed.lantern },
    (page, name) => picture(page, info, name)
  );

  // Each of the three reads the same three members, each with the role that player picked.
  for (const player of [ysmay, corvin, wren]) {
    await player.goto(page);
    const rows = player.getByTestId('member-row');
    await expect(rows).toHaveCount(3);
    for (const [name, role] of [
      [seed.ysmay, seed.shield],
      [seed.corvin, seed.blade],
      [seed.wren, seed.lantern],
    ]) {
      await expect(rows.filter({ hasText: name })).toContainText(role);
    }
  }
  await expect(wren.getByRole('main')).toContainText('3 members');
  await picture(wren, info, 'three-members');
});

test('a Soul Tether is bound with the resonance that was picked', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  const corvin = await signedIn(browser, CORVIN_ACCOUNT);

  await openDialog(ysmay, 'accept_soul_tether');
  await invite(ysmay, seed.corvin);
  await pick(ysmay, 'Resonance', seed.resonance);
  await expect(ysmay.getByTestId('draft-submit-button')).toBeDisabled();
  await pick(ysmay, 'Your Role', 'Sinner');
  await picture(ysmay, info, 'the-sinner-chooses-a-role');
  await sendAndAccept(ysmay, corvin, { label: 'Your Role', option: 'Sineater' }, (page, name) =>
    picture(page, info, name)
  );

  const response = await ysmay.request.get('/api/magic/threads/', {
    headers: { 'X-Character-ID': String(seed.ysmay_sheet_id) },
  });
  expect(response.ok(), await response.text()).toBe(true);
  const body = (await response.json()) as {
    results: { target_kind: string; resonance: number; resonance_name: string }[];
  };
  const bond = body.results.filter((thread) => thread.target_kind === 'RELATIONSHIP_CAPSTONE');
  console.log(`[seen] the tether's thread: ${JSON.stringify(bond)}`);
  expect(bond.map((thread) => thread.resonance)).toEqual([seed.resonance_id]);
});

test('a ritual for several people is not performed alone', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  await ysmay.goto('/rituals');
  for (const name of ['Covenant Formation', "Mentor's Vow", 'accept_soul_tether']) {
    await expect(cardOf(ysmay, name).getByRole('button')).toHaveText('Begin Session');
  }
  await picture(ysmay, info, 'the-rituals-page');

  const listed = await ysmay.request.get('/api/magic/rituals/?page_size=100');
  const { results } = (await listed.json()) as { results: { id: number; name: string }[] };
  const formation = results.find((ritual) => ritual.name === 'Covenant Formation');
  const cookies = await ysmay.context().cookies();
  const refused = await ysmay.request.post(
    `/api/magic/rituals/perform/?character_sheet=${seed.ysmay_sheet_id}`,
    {
      data: { ritual_id: formation?.id, kwargs: {} },
      headers: {
        'X-CSRFToken': cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? '',
        Referer: ysmay.url(),
      },
    }
  );
  expect(refused.status()).toBe(400);
  expect(await refused.json()).toEqual({
    detail:
      'That cannot be done now. This ritual takes more than one person. ' +
      'Invite someone to perform it with you.',
  });
});

test('the rites of a covenant lead to the covenants', async ({ browser }) => {
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  for (const name of ['Covenant Induction', 'Call the Banners', 'Renew the Oath']) {
    await ysmay.goto('/rituals');
    const card = cardOf(ysmay, name);
    // The link stands in place of a button that would begin the rite here.
    await expect(card.getByRole('button')).toHaveCount(0);
    const link = card.getByRole('link', { name: 'Covenants', exact: true });
    await expect(link).toHaveAttribute('href', '/covenants');
    await link.click();
    await ysmay.waitForURL(/\/covenants$/);
    await expect(ysmay.getByRole('heading', { name: 'Covenants', exact: true })).toBeVisible();
  }
});

test('the Rituals page shows the rituals after the 20th', async ({ browser }, info) => {
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  // What the API sends when it is not asked for more: the first 20 in the list's order.
  const unasked = await ysmay.request.get('/api/magic/rituals/');
  const first = (await unasked.json()) as { count: number; results: { name: string }[] };
  expect(first.results).toHaveLength(20);
  expect(first.count).toBeGreaterThan(20);

  await ysmay.goto('/rituals');
  for (const name of ['Covenant Formation', "Mentor's Vow", 'Renew the Oath']) {
    expect(first.results.map((ritual) => ritual.name)).not.toContain(name);
    await cardOf(ysmay, name).scrollIntoViewIfNeeded();
    await expect(cardOf(ysmay, name)).toBeInViewport();
  }
  await picture(ysmay, info, 'after-the-twentieth');
});

test('the longest form is scrolled and sent on a phone', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  await ysmay.setViewportSize({ width: 390, height: 664 });
  await openDialog(ysmay, 'Covenant Formation');
  await invite(ysmay, seed.corvin);
  await ysmay.getByLabel('Covenant name').fill(`The Iron Muster ${Date.now()}`);
  await pick(ysmay, 'Covenant type', 'Covenant of Battle');
  await pick(ysmay, 'Battle binding', 'Standing (unit or banner — can rise again)');
  await ysmay.getByLabel('Sworn objective').fill('Hold the pass.');
  await pick(ysmay, 'Chosen covenant role', seed.banner);

  // Filling the form in moved the dialog, so it goes back to the top by the wheel first.
  const dialog = ysmay.getByRole('dialog');
  const button = ysmay.getByTestId('draft-submit-button');
  await ysmay.mouse.move(195, 332);
  await ysmay.mouse.wheel(0, -3000);
  await expect.poll(() => dialog.evaluate((box) => box.scrollTop)).toBe(0);
  await expect(button).not.toBeInViewport();
  const behind = await ysmay.evaluate(() => window.scrollY);
  await picture(ysmay, info, 'the-form-on-a-phone-at-the-top');

  // The wheel inside the dialog is the only thing that moves from here on.
  await ysmay.mouse.wheel(0, 3000);
  await expect(button).toBeInViewport({ ratio: 1 });
  expect(await dialog.evaluate((box) => box.scrollTop)).toBeGreaterThan(0);
  expect(await ysmay.evaluate(() => window.scrollY)).toBe(behind);
  await picture(ysmay, info, 'the-form-on-a-phone-at-the-end');

  // Pressed at its place in the window: locator.click() would scroll to it by itself.
  const place = await button.boundingBox();
  if (place === null) throw new Error('the button has no place in the window');
  await ysmay.mouse.click(place.x + place.width / 2, place.y + place.height / 2);
  await ysmay.waitForURL(/\/rituals\/sessions\/\d+$/);
});
