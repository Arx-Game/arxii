import { readFileSync } from 'node:fs';

import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
  type WebSocketRoute,
} from '@playwright/test';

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
  line: Line;
}

/**
 * The page's connection to the game, which a test can lose and give back. `drop` ends it for
 * both ends, so the server sees the player go. `fade` ends it for the page alone, as when a
 * phone loses its signal: the server goes on sending to a socket nobody reads.
 */
interface Line {
  drop: () => void;
  fade: () => void;
  restore: () => void;
  /** The `trade_state` frames the server sent to a faded socket. */
  unread: string[];
}

async function lineOf(page: Page): Promise<Line> {
  let down = false;
  let current: { page: WebSocketRoute; server: WebSocketRoute } | null = null;
  const faded: WebSocketRoute[] = [];
  const unread: string[] = [];
  await page.routeWebSocket(/.*/, (socket) => {
    if (down) {
      socket.close();
      return;
    }
    const server = socket.connectToServer();
    current = { page: socket, server };
    // A close reaches the server too, except the close that `fade` makes.
    socket.onClose((code, reason) => {
      if (!faded.includes(server)) server.close({ code, reason });
    });
    server.onMessage((message) => {
      if (!faded.includes(server)) socket.send(message);
      else if (String(message).startsWith('["trade_state"')) unread.push(String(message));
    });
  });
  return {
    unread,
    drop: () => {
      down = true;
      current!.server.close();
      current!.page.close();
    },
    fade: () => {
      down = true;
      faded.push(current!.server);
      current!.page.close();
    },
    restore: () => {
      down = false;
    },
  };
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
  const line = await lineOf(page);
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
  return { page, sockets, line };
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

/** Right-click the name in the room list. */
async function openMenuOn(page: Page, shownName: RegExp | string) {
  const row = page.locator('.play-sidebar-pane').getByRole('button', { name: shownName }).first();
  await expect(row).toBeVisible({ timeout: 30000 });
  await row.click({ button: 'right' });
}

function tradeRow(page: Page): Locator {
  return page.getByRole('menuitem', { name: /^Trade/ });
}

async function proposeTo(page: Page, shownName: RegExp | string) {
  await openMenuOn(page, shownName);
  await tradeRow(page).click();
}

/** The milliseconds from now until `seen` holds, kept with the test's result. */
async function timed(what: string, seen: Promise<void>): Promise<number> {
  const from = Date.now();
  await seen;
  const took = Date.now() - from;
  test.info().annotations.push({ type: 'time', description: `${what}: ${took} ms` });
  console.log(`      ${what}: ${took} ms`);
  return took;
}

async function offerCoin(page: Page, coppers: string) {
  await page.getByTestId('trade-coin-input').fill(coppers);
  await page.getByRole('button', { name: 'Offer Coin' }).click();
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

/** The toast has slid in, is all on screen, and ends above the line a player types on. */
async function expectNoticeClear(page: Page, words: string) {
  const notice = page.locator('[data-sonner-toast]').filter({ hasText: words });
  await notice.hover({ trial: true }); // waits until it stands still
  await expect(notice).toBeInViewport({ ratio: 1 });
  const noticeBox = (await notice.boundingBox())!;
  const lineBox = (await typingLine(page).boundingBox())!;
  expect(noticeBox.y + noticeBox.height).toBeLessThanOrEqual(lineBox.y);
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
    await expectNoticeClear(corvin, `${SEED.trader_name} offers ${SEED.partner_name} a trade`);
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
    await expectNoticeClear(corvin, `${SEED.mask_name} offers ${SEED.partner_name} a trade`);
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

  test('a player whose connection is lost reads the trade as it stands when it is back', async ({
    browser,
  }) => {
    test.setTimeout(240_000);
    const trader = await enter(browser, 'e2e_trade_account', SEED.trader_name, DESKTOP);
    players.push(trader);
    const partner = await enter(browser, 'e2e_trade_partner', SEED.partner_name, DESKTOP);
    players.push(partner);
    const [tessaly, corvin] = [trader.page, partner.page];
    // After the first test's swap Tessaly has the whistle and 520, Corvin the brooch and 480.
    let loads = 0;
    corvin.on('load', () => (loads += 1));

    await proposeTo(tessaly, SEED.partner_name);
    await tradeWindow(corvin).getByRole('button', { name: 'Accept Trade' }).click();
    await tradeWindow(tessaly).getByRole('button', { name: SEED.partner_item }).click();
    await expect(side(corvin, 'theirs')).toContainText(SEED.partner_item);
    await tradeWindow(corvin).getByRole('button', { name: SEED.trader_item }).click();
    await expect(side(tessaly, 'theirs')).toContainText(SEED.trader_item);
    await corvin.getByRole('button', { name: 'Items', exact: true }).click();
    const corvinsPane = corvin.locator('.play-sidebar-pane');
    await expect(corvinsPane).toContainText(SEED.trader_item);

    // Nothing happens for 15 seconds, and neither page asks after the trade.
    const asked: string[] = [];
    for (const page of [tessaly, corvin]) {
      page.on('request', (request) => {
        if (request.url().includes('/trade-sessions/')) asked.push(request.url());
      });
    }
    await tessaly.waitForTimeout(15_000);
    expect(asked).toEqual([]);

    // Corvin drops out. Tessaly changes the offer, which he reads once he is back.
    partner.line.drop();
    await expect(tradeWindow(tessaly)).toContainText(`${SEED.partner_name} is not here.`, {
      timeout: 15000,
    });
    await offerCoin(tessaly, '20');
    await expect(side(tessaly, 'mine')).toContainText('2s');
    await expect(side(corvin, 'theirs')).not.toContainText('2s');
    partner.line.restore();
    await expect(side(corvin, 'theirs')).toContainText('2s', { timeout: 40000 });
    await expect(tradeWindow(tessaly)).not.toContainText('is not here.');
    await picture(corvin, '09-back-to-a-changed-trade');

    // His signal fades with his word given. The server has not seen him go, so Tessaly's word
    // finishes the trade, and the news of it goes to a socket nobody reads.
    await tradeWindow(corvin).getByRole('button', { name: 'Confirm' }).click();
    await expect(side(tessaly, 'theirs')).toContainText(/^\D*Confirmed/);
    partner.line.fade();
    await tradeWindow(tessaly).getByRole('button', { name: 'Confirm' }).click();
    await expect(tradeWindow(tessaly)).toHaveCount(0);
    await expect.poll(() => partner.line.unread.join()).toContain('"completed"');
    await expect(tradeWindow(corvin)).toHaveCount(1);
    await expect(corvinsPane).toContainText(SEED.trader_item);
    partner.line.restore();
    await expect(tradeWindow(corvin)).toHaveCount(0, { timeout: 40000 });
    await expect(corvinsPane).toContainText(SEED.partner_item);
    await expect(corvinsPane).not.toContainText(SEED.trader_item);
    await picture(corvin, '10-back-to-a-finished-trade');

    // The same with the purse on screen: 480 + 20, then 10 of it to Tessaly.
    await corvin.getByRole('button', { name: 'Status', exact: true }).click();
    const corvinsPurse = corvin.getByRole('region', { name: 'Purse' });
    await expect(corvinsPurse).toContainText('5g');
    await proposeTo(tessaly, SEED.partner_name);
    await tradeWindow(corvin).getByRole('button', { name: 'Accept Trade' }).click();
    await offerCoin(corvin, '10');
    await expect(side(tessaly, 'theirs')).toContainText('1s');
    await tradeWindow(corvin).getByRole('button', { name: 'Confirm' }).click();
    await expect(side(tessaly, 'theirs')).toContainText(/^\D*Confirmed/);
    partner.line.fade();
    await tradeWindow(tessaly).getByRole('button', { name: 'Confirm' }).click();
    await expect(tradeWindow(tessaly)).toHaveCount(0);
    await expect(corvinsPurse).toContainText('5g');
    partner.line.restore();
    await expect(corvinsPurse).toContainText('4g 9s', { timeout: 40000 });
    await expect(tradeWindow(corvin)).toHaveCount(0);
    await picture(corvin, '11-back-to-the-right-purse');
    expect(loads).toBe(0);
  });

  test('the menu on a name follows the trade, and the scene page says a trade was offered', async ({
    browser,
  }) => {
    const trader = await enter(browser, 'e2e_trade_account', SEED.trader_name, DESKTOP);
    players.push(trader);
    const partner = await enter(browser, 'e2e_trade_partner', SEED.partner_name, DESKTOP);
    players.push(partner);
    const [tessaly, corvin] = [trader.page, partner.page];

    // The page keeps a menu's answer for five seconds. Inside them, Corvin proposes.
    await openMenuOn(tessaly, SEED.partner_name);
    await expect(tradeRow(tessaly)).toBeEnabled();
    await proposeTo(corvin, SEED.trader_name);
    const refused = tradeRow(tessaly).filter({ hasText: 'You already have an open trade' });
    expect(
      await timed('Trade is refused in the open menu', expect(refused).toBeVisible())
    ).toBeLessThan(3000);
    await expect(refused).toBeDisabled();
    await picture(tessaly, '12-the-open-menu-follows');
    await tradeWindow(corvin).getByTestId('decline-trade-button').click();
    await timed('Trade is offered again', expect(refused).toHaveCount(0));
    await expect(tradeRow(tessaly)).toBeEnabled();
    await tessaly.keyboard.press('Escape');

    // The scene page has the menu and not the window. The link keeps her in the world.
    await tessaly.getByRole('button', { name: 'Start Scene' }).click();
    const sceneLink = tessaly.locator('a[href^="/scenes/"]', { hasText: 'Scene:' }).first();
    await expect(sceneLink).toBeVisible();
    await typingLine(corvin).fill('Corvin turns a coin over.');
    await typingLine(corvin).press('Enter');
    await sceneLink.click();
    await tessaly.waitForURL(/\/scenes\/\d+$/);
    // His pose opens with his first name alone, and that is the name with the menu.
    await tessaly.getByRole('button', { name: 'Corvin', exact: true }).click();
    await tradeRow(tessaly).click();
    const offered = tessaly.locator('[data-sonner-toast]').filter({ hasText: 'Trade offered' });
    await expect(offered).toHaveText(`Trade offered to ${SEED.partner_name}`);
    await offered.hover({ trial: true });
    await picture(tessaly, '13-offered-from-the-scene-page');
    await expect(tradeWindow(corvin)).toContainText(`Trade with ${SEED.trader_name}`);
    await tradeWindow(corvin).getByTestId('decline-trade-button').click();
    await expect(tradeWindow(corvin)).toHaveCount(0);
  });
});
