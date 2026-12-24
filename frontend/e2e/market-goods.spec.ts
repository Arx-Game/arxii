import { readFileSync } from 'node:fs';

import { test, expect, type Page } from '@playwright/test';

/**
 * What is bought arrives (#5757), against a live server (no mocked /api/**). Runs with
 * `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_market_spec` writes for its own account,
 * e2e_market_account (the real-test workflow seeds it after the server starts and writes what
 * it made to the JSON file named by MARKET_SEED): "Linnet Vane" with 500 coppers in Lantern
 * Square, a cookshop that sells Hot Pies, and a Plain Coat on the bench of a tailor nobody
 * plays. Each test reads back what the server kept, so seed again before a second run.
 */
const MARKET_ACCOUNT = 'e2e_market_account';
const NEW_NAME = 'The Grey Rider';
const NEW_DESCRIPTION = 'Grey wool, cut for riding.';

interface Seed {
  character_id: number;
  purse: number;
  pie_name: string;
  pie_price: number;
  coat_name: string;
  coat_price: number;
}

interface HeldItem {
  id: number;
  display_name: string;
  display_description: string;
  charges: number;
}

let SEED: Seed;
test.beforeAll(() => {
  SEED = JSON.parse(
    readFileSync(process.env.MARKET_SEED ?? '/tmp/market-seed.json', 'utf8')
  ) as Seed;
});

async function openMarket(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(MARKET_ACCOUNT);
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  await page.goto('/market');
  await expect(page.getByRole('heading', { name: 'The Markets' })).toBeVisible();
}

async function held(page: Page): Promise<HeldItem[]> {
  const res = await page.request.get(`/api/items/inventory/?character=${SEED.character_id}`);
  expect(res.ok(), await res.text()).toBe(true);
  return ((await res.json()) as { results: HeldItem[] }).results;
}

async function purse(page: Page): Promise<number> {
  const res = await page.request.get(`/api/currency/purse/${SEED.character_id}/`);
  expect(res.ok(), await res.text()).toBe(true);
  return ((await res.json()) as { balance: number }).balance;
}

/** Press Buy on the row of `item`. */
async function buy(page: Page, item: string) {
  await page
    .getByRole('listitem')
    .filter({ hasText: item })
    .getByRole('button', { name: 'Buy', exact: true })
    .click();
}

test.describe.configure({ mode: 'serial' });

test.describe('what is bought arrives (#5757)', () => {
  test('a pie from a stall is in the inventory with its uses', async ({ page }, testInfo) => {
    await openMarket(page);
    expect(await held(page)).toEqual([]);
    await buy(page, SEED.pie_name);
    await expect(
      page.getByText(`You buy ${SEED.pie_name} for ${SEED.pie_price} coppers.`)
    ).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('01-pie-bought.png'), fullPage: true });

    expect((await held(page)).map((item) => [item.display_name, item.charges])).toEqual([
      [SEED.pie_name, 2],
    ]);
    expect(await purse(page)).toBe(SEED.purse - SEED.pie_price);
    await page.goto('/wardrobe');
    await expect(page.getByText(SEED.pie_name).first()).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('02-pie-held.png'), fullPage: true });
  });

  test('an unfinished coat asks for a name, and waits for it', async ({ page }, testInfo) => {
    await openMarket(page);
    await buy(page, SEED.coat_name);
    const form = page.getByRole('dialog', { name: SEED.coat_name });
    await expect(form).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('03-name-the-coat.png') });

    // Left for later, the piece is on the page after a fresh load.
    await page.keyboard.press('Escape');
    await expect(form).toBeHidden();
    await page.reload();
    await expect(page.getByText('Waiting for a name')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('04-waiting.png'), fullPage: true });

    await page.getByRole('button', { name: 'Name it' }).click();
    await form.getByLabel('Name', { exact: true }).fill(NEW_NAME);
    await form.getByLabel('Description').fill(NEW_DESCRIPTION);
    await form.getByRole('button', { name: 'Finish' }).click();
    await expect(form).toBeHidden();
    await expect(page.getByText('Waiting for a name')).toBeHidden();

    const coat = (await held(page)).find((item) => item.display_name === NEW_NAME);
    expect(coat?.display_description).toBe(NEW_DESCRIPTION);
    expect(await purse(page)).toBe(SEED.purse - SEED.pie_price - SEED.coat_price);
    await page.goto('/wardrobe');
    await expect(page.getByText(NEW_NAME).first()).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('05-coat-held.png'), fullPage: true });
  });
});
