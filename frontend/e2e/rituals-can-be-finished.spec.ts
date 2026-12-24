import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Page, type TestInfo } from '@playwright/test';

/**
 * Rituals for several people, begun and finished on the web (#5765), against a live server
 * (no mocked /api/**). Runs with `--config e2e.backend.config.ts`.
 *
 * Two players, one browser session each. Needs the rows
 * `integration_tests.live_seeds.seed_rituals_spec` writes (the real-test workflow seeds them
 * after the server starts and writes what it made to the JSON file named by RITUALS_SEED):
 * e2e_rituals_ysmay plays Ysmay, who leans Abyssal and holds two resonances, and
 * e2e_rituals_corvin plays Corvin, who leans Primal.
 *
 * The expected results are the issue's: a ritual that needs more than one person opens the
 * dialog that invites them; the player who begins it makes their own choices there; a covenant
 * can be founded; a Soul Tether can be completed and uses the resonance that was picked.
 */

const YSMAY_ACCOUNT = 'e2e_rituals_ysmay';
const CORVIN_ACCOUNT = 'e2e_rituals_corvin';
const PASSWORD = 'TestPass123!';

interface Seed {
  ysmay: string;
  corvin: string;
  ysmay_sheet_id: number;
  shield: string;
  blade: string;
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
  await expect(page.getByTestId('fire-button')).toBeDisabled();

  await partner.goto(new URL(page.url()).pathname);
  await partner.getByTestId('respond-button').click();
  await pick(partner, answer.label, answer.option);
  await shot(partner, 'the-invitation-answered');
  await partner.getByTestId('accept-button').click();
  await expect(partner.getByRole('dialog')).toBeHidden();

  // The page of the player who began it asks the server again every five seconds.
  await expect(page.getByTestId('fire-button')).toBeEnabled({ timeout: 15000 });
  await page.getByTestId('fire-button').click();
  await page.waitForURL(/\/rituals$/);
}

test('two players found a covenant from the Rituals page', async ({ browser }, info) => {
  const seed = readSeed();
  const ysmay = await signedIn(browser, YSMAY_ACCOUNT);
  const corvin = await signedIn(browser, CORVIN_ACCOUNT);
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
  const main = ysmay.getByRole('main');
  for (const words of [covenant, seed.ysmay, seed.shield, seed.corvin, seed.blade]) {
    await expect(main.getByText(words).first()).toBeVisible();
  }
  await picture(ysmay, info, 'the-covenant-they-founded');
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
  await expect(cardOf(ysmay, 'Renew the Oath').getByRole('link')).toHaveText('Covenants');
  await picture(ysmay, info, 'the-rituals-page');

  // The longest form still reaches its last button on a phone.
  await ysmay.setViewportSize({ width: 390, height: 664 });
  await openDialog(ysmay, 'Covenant Formation');
  await pick(ysmay, 'Covenant type', 'Covenant of Battle');
  await expect(ysmay.getByRole('combobox', { name: 'Battle binding' })).toBeVisible();
  await ysmay.getByTestId('draft-submit-button').scrollIntoViewIfNeeded();
  await expect(ysmay.getByTestId('draft-submit-button')).toBeInViewport({ ratio: 0.9 });
  await picture(ysmay, info, 'the-whole-form-on-a-phone');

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
  expect(await refused.json()).toEqual({ detail: 'This ritual takes more than one person.' });
});
