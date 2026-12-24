import { readFileSync } from 'node:fs';

import { test, expect, type Browser, type Locator, type Page } from '@playwright/test';

import { recordWebSockets, type SocketLog } from './support/socketLog';

/**
 * Two players trade (#5758), against a live server (no mocked /api/**) and in two browsers.
 * Runs with `--config e2e.backend.config.ts`.
 *
 * Needs the rows `integration_tests.live_seeds.seed_trade_spec` writes for its own two
 * accounts (the real-test workflow seeds them after the server starts and writes the names to
 * the JSON file named by TRADE_SEED): in one yard, "Tessaly Vane" and the masked "Ilse Garrow"
 * of the first account and "Corvin Swale" of the second, each with 500 coppers and one thing.
 *
 * No page is reloaded except where a step says so: what one player does has to reach the other.
 */

interface Seed {
  trader_name: string;
  trader_id: number;
  trader_item: string;
  masked_name: string;
  masked_id: number;
  mask_name: string;
  masked_item: string;
  partner_name: string;
  partner_id: number;
  partner_item: string;
}

let SEED: Seed;
test.beforeAll(() => {
  SEED = JSON.parse(readFileSync(process.env.TRADE_SEED ?? '/tmp/trade-seed.json', 'utf8')) as Seed;
});

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 390, height: 844 };

interface Player {
  page: Page;
  sockets: SocketLog;
}

/** Sign one account in, in a browser of its own, and enter the world as `character`. */
async function enter(
  browser: Browser,
  account: string,
  character: string,
  viewport: { width: number; height: number }
): Promise<Player> {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  const sockets = recordWebSockets(page);
  await page.goto('/login');
  await page.getByPlaceholder('Username or Email').fill(account);
  await page.getByPlaceholder('Password').fill('TestPass123!');
  await page.getByRole('button', { name: 'Log In', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 15000 });
  await page.goto('/game');
  await page
    .locator(
      `button[title="Connect as ${character}"], button[title="Switch to ${character}"], ` +
        `button[title="${character}"]`
    )
    .first()
    .click({ timeout: 30000 });
  await expect(typingLine(page)).toBeVisible({ timeout: 30000 });
  return { page, sockets };
}

function typingLine(page: Page): Locator {
  return page.locator('.play-story-pane textarea').last();
}

function tradeWindow(page: Page): Locator {
  return page.getByTestId('trade-window');
}

function side(page: Page, whose: 'mine' | 'theirs'): Locator {
  return tradeWindow(page)
    .locator('[data-testid^="trade-side-"]')
    .nth(whose === 'mine' ? 0 : 1);
}

/** Right-click the name in the room list and pick Trade. */
async function proposeTo(page: Page, shownName: RegExp | string) {
  const row = page.locator('.play-sidebar-pane').getByRole('button', { name: shownName }).first();
  await expect(row).toBeVisible({ timeout: 30000 });
  await row.click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Trade' }).click();
}

/** The window is on screen and leaves the line a player types on clear. */
async function expectTypingLineClear(page: Page) {
  const line = typingLine(page);
  await expect(line).toBeInViewport({ ratio: 1 });
  const windowBox = (await tradeWindow(page).boundingBox())!;
  const lineBox = (await line.boundingBox())!;
  expect(windowBox.y + windowBox.height).toBeLessThanOrEqual(lineBox.y);
  // Nothing lies over the line: a click in its middle lands on it.
  await line.click({ trial: true });
}

async function picture(page: Page, name: string) {
  await page.screenshot({ path: test.info().outputPath(`${name}.png`) });
}

test.describe.configure({ mode: 'serial' });

test.describe('the trade window (#5758), live server', () => {
  // Two browsers sign in and enter the world in each test.
  test.setTimeout(120_000);

  const players: Player[] = [];
  test.afterEach(async () => {
    for (const { page, sockets } of players.splice(0)) {
      await sockets.attach(test.info());
      await page.context().close();
    }
  });

  test('two players swap things and coins, and each page follows the other', async ({
    browser,
  }) => {
    const trader = await enter(browser, 'e2e_trade_account', SEED.trader_name, DESKTOP);
    players.push(trader);
    const partner = await enter(browser, 'e2e_trade_partner', SEED.partner_name, DESKTOP);
    players.push(partner);
    const [tessaly, corvin] = [trader.page, partner.page];

    await proposeTo(tessaly, SEED.partner_name);
    await expect(tradeWindow(tessaly)).toContainText('Waiting for them to accept.');
    await expect(
      corvin.getByText(`${SEED.trader_name} offers ${SEED.partner_name} a trade`)
    ).toBeVisible();
    await expect(tradeWindow(corvin)).toContainText(`Trade with ${SEED.trader_name}`);
    await expectTypingLineClear(corvin);
    await picture(corvin, '01-the-other-player-is-told');

    await tradeWindow(corvin).getByRole('button', { name: 'Accept Trade' }).click();
    await expect(side(tessaly, 'mine')).toBeVisible();
    await tradeWindow(tessaly).getByRole('button', { name: SEED.trader_item }).click();
    await expect(side(corvin, 'theirs')).toContainText(SEED.trader_item);
    await tradeWindow(corvin).getByRole('button', { name: SEED.partner_item }).click();
    await expect(side(tessaly, 'theirs')).toContainText(SEED.partner_item);
    await tessaly.getByTestId('trade-coin-input').fill('30');
    await tessaly.getByRole('button', { name: 'Offer Coin' }).click();
    await expect(side(corvin, 'theirs')).toContainText('3s');
    await corvin.getByTestId('trade-coin-input').fill('125');
    await corvin.getByRole('button', { name: 'Offer Coin' }).click();
    await expect(side(tessaly, 'theirs')).toContainText('1g 2s 5c');

    // Tessaly confirms; Corvin then changes the offer, which takes that back.
    await tradeWindow(tessaly).getByRole('button', { name: 'Confirm' }).click();
    await expect(side(corvin, 'theirs')).toContainText(/^\D*Confirmed/);
    await corvin.getByTestId('trade-coin-input').fill('50');
    await corvin.getByRole('button', { name: 'Offer Coin' }).click();
    await expect(side(tessaly, 'mine')).toContainText('Not confirmed');
    await expect(side(tessaly, 'theirs')).toContainText('5s');
    await expectTypingLineClear(tessaly);
    await picture(tessaly, '02-an-open-trade');

    // A reload brings the open trade back as it stood.
    await corvin.reload();
    await expect(side(corvin, 'mine')).toContainText(SEED.partner_item, { timeout: 30000 });
    await expect(side(corvin, 'theirs')).toContainText(SEED.trader_item);

    // What each page shows of its own things and coins, open while the swap happens.
    await tessaly.getByRole('button', { name: 'Items', exact: true }).click();
    const tessalysThings = tessaly.locator('.play-sidebar-pane');
    await expect(tessalysThings).toContainText(SEED.trader_item);
    await corvin.getByRole('button', { name: 'Status', exact: true }).click();
    const corvinsPurse = corvin.getByRole('region', { name: 'Purse' });
    await expect(corvinsPurse).toContainText('5g');

    await tradeWindow(tessaly).getByRole('button', { name: 'Confirm' }).click();
    await expect(side(corvin, 'theirs')).toContainText(/^\D*Confirmed/);
    await tradeWindow(corvin).getByRole('button', { name: 'Confirm' }).click();
    await expect(tradeWindow(corvin)).toHaveCount(0);
    await expect(tradeWindow(tessaly)).toHaveCount(0);

    // 500 - 50 + 30 for Corvin, 500 - 30 + 50 for Tessaly.
    await expect(tessalysThings).toContainText(SEED.partner_item);
    await expect(tessalysThings).not.toContainText(SEED.trader_item);
    await expect(corvinsPurse).toContainText('4g 8s');
    await picture(tessaly, '03-the-trade-is-done');
    await picture(corvin, '04-the-other-purse');
    await corvin.getByRole('button', { name: 'Items', exact: true }).click();
    await expect(corvin.locator('.play-sidebar-pane')).toContainText(SEED.trader_item);
    await tessaly.getByRole('button', { name: 'Status', exact: true }).click();
    await expect(tessaly.getByRole('region', { name: 'Purse' })).toContainText('5g 2s');
  });

  test('on a phone, a masked player trades as the mask, leaves, and the trade is called off', async ({
    browser,
  }) => {
    const partner = await enter(browser, 'e2e_trade_partner', SEED.partner_name, PHONE);
    players.push(partner);
    const masked = await enter(browser, 'e2e_trade_account', SEED.masked_name, DESKTOP);
    players.push(masked);
    const [corvin, ilse] = [partner.page, masked.page];

    // Corvin reads the home page, still in the world, when the offer comes.
    await corvin.getByRole('link', { name: 'Arx II' }).first().click();
    await corvin.waitForURL((url) => url.pathname === '/');
    await proposeTo(ilse, SEED.partner_name);
    const notice = corvin.getByText(`${SEED.mask_name} offers ${SEED.partner_name} a trade`);
    await expect(notice).toBeVisible();
    await notice.locator('xpath=ancestor::li').getByRole('button', { name: 'View' }).click();
    await corvin.waitForURL('**/game');
    await expect(tradeWindow(corvin)).toContainText(`Trade with ${SEED.mask_name}`);
    await expectTypingLineClear(corvin);
    await picture(corvin, '05-phone-the-mask-offers');
    await tradeWindow(corvin).getByRole('button', { name: 'Accept Trade' }).click();
    await tradeWindow(ilse).getByRole('button', { name: SEED.masked_item }).click();
    await expect(side(corvin, 'theirs')).toContainText(SEED.masked_item);
    await expect(notice).toHaveCount(0);
    await corvin.getByTestId('trade-coin-input').fill('10');
    await corvin.getByRole('button', { name: 'Offer Coin' }).click();
    await expect(side(ilse, 'theirs')).toContainText('1s');
    await expectTypingLineClear(corvin);
    // The answer is in reach without scrolling the window.
    await expect(tradeWindow(corvin).getByRole('button', { name: 'Confirm' })).toBeInViewport({
      ratio: 1,
    });
    await picture(corvin, '06-phone-an-open-trade');

    // Ilse's browser closes, so she leaves the room. The trade stays, and Corvin is told.
    await masked.sockets.attach(test.info());
    await ilse.context().close();
    players.pop();
    const away = tradeWindow(corvin).getByText(`${SEED.mask_name} is not here.`);
    await expect(away).toBeVisible({ timeout: 15000 });
    await picture(corvin, '07-phone-the-mask-left');

    // She comes back to the open trade, and Corvin calls it off. Nothing has moved.
    const back = await enter(browser, 'e2e_trade_account', SEED.masked_name, DESKTOP);
    players.push(back);
    await expect(side(back.page, 'mine')).toContainText(SEED.masked_item, { timeout: 30000 });
    await expect(away).toHaveCount(0);
    expect(await corvin.locator('body').innerText()).not.toContain(SEED.masked_name);
    await tradeWindow(corvin).getByRole('button', { name: 'Cancel' }).click();
    await expect(tradeWindow(corvin)).toHaveCount(0);
    await expect(tradeWindow(back.page)).toHaveCount(0);
    await back.page.getByRole('button', { name: 'Items', exact: true }).click();
    await expect(back.page.locator('.play-sidebar-pane')).toContainText(SEED.masked_item);
    await picture(back.page, '08-called-off');
  });
});
