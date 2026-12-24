import { expect, test, type Page, type TestInfo } from '@playwright/test';

import {
  CHARACTER,
  NYX,
  mockRestRoutes,
  reachReadySession,
  type Connection,
} from '../support/gameHarness';

/**
 * Pictures of the trade window on the game page (#5758): a proposal, an open trade, and a
 * trade whose other side left the room, on a wide screen and on a phone. The live twin, with a
 * real server and two browsers, is `e2e/trade-window.spec.ts`.
 */

const PROPOSED = {
  id: 3,
  viewer_is_initiator: false,
  initiator_name: NYX.name,
  counterparty_name: CHARACTER.name,
  partner_persona_id: NYX.persona_id,
  status: 'proposed',
  initiator_confirmed: false,
  counterparty_confirmed: false,
  initiator_coppers: 0,
  counterparty_coppers: 0,
  item_stakes: [] as object[],
  created_at: '2026-12-24T00:00:00Z',
  resolved_at: null,
};

const OPEN = {
  ...PROPOSED,
  status: 'active',
  initiator_confirmed: true,
  initiator_coppers: 125,
  counterparty_coppers: 30,
  item_stakes: [
    {
      id: 1,
      item_instance: 5,
      item_name: 'moth brooch',
      offered_by_me: false,
      offered_by_name: NYX.name,
      staked_at: '2026-12-24T00:00:00Z',
    },
  ],
};

/** The trade the fixtures answer with, and the frame that makes the page read it. */
async function serveTrade(page: Page) {
  let trade: typeof PROPOSED | null = null;
  await page.route('**/api/items/trade-sessions/**', async (route) => {
    const one = /trade-sessions\/\d+\//.test(route.request().url());
    const all = trade === null ? [] : [trade];
    await route.fulfill({ json: one ? trade : all });
  });
  const held = { id: 9, display_name: 'tin whistle', game_object_id: 90, carries: [] };
  await page.route('**/api/items/inventory/**', (route) => route.fulfill({ json: [held] }));
  return (connection: Connection, next: typeof PROPOSED, offered_by = '') => {
    trade = next;
    const payload = { session_id: next.id, status: next.status, offered_by };
    connection.route.send(JSON.stringify(['trade_state', [], payload]));
  };
}

async function picture(page: Page, testInfo: TestInfo, name: string) {
  await page.screenshot({ path: testInfo.outputPath(`${name}.png`) });
}

for (const [screen, viewport] of [
  ['wide', { width: 1280, height: 800 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test(`the trade window, ${screen}`, async ({ page }, testInfo) => {
    await mockRestRoutes(page);
    const push = await serveTrade(page);
    const [connection] = await reachReadySession(page);
    // After entering: the harness waits for words a phone does not show.
    await page.setViewportSize(viewport);
    const tradeWindow = page.getByTestId('trade-window');

    push(connection, PROPOSED, NYX.name);
    await expect(tradeWindow.getByRole('button', { name: 'Accept Trade' })).toBeVisible();
    await expect(page.getByText('Nyx offers Tehom a trade')).toBeInViewport({ ratio: 1 });
    // The notice ends above the line a player types on.
    const toast = page.locator('[data-sonner-toast]');
    await toast.hover({ trial: true }); // waits until it stands still
    const notice = (await toast.boundingBox())!;
    const typingLine = (await page.getByRole('textbox').last().boundingBox())!;
    expect(notice.y + notice.height).toBeLessThanOrEqual(typingLine.y);
    await picture(page, testInfo, `${screen}-1-proposed`);

    push(connection, OPEN);
    await expect(tradeWindow).toContainText('moth brooch');
    await expect(page.getByText('Nyx offers Tehom a trade')).toHaveCount(0);
    await expect(page.getByRole('textbox').last()).toBeInViewport({ ratio: 1 });
    await expect(tradeWindow.getByRole('button', { name: 'Confirm' })).toBeInViewport({ ratio: 1 });
    // At most 45% of the screen's height; what does not fit scrolls inside the window.
    const { shown, held } = await tradeWindow.evaluate((element) => ({
      shown: element.clientHeight,
      held: element.scrollHeight,
    }));
    expect(shown).toBeLessThanOrEqual(viewport.height * 0.45);
    if (screen === 'phone') expect(held).toBeGreaterThan(shown);
    testInfo.annotations.push({ type: 'height', description: `${shown} of ${held} px shown` });
    console.log(`      ${screen}: ${shown} of ${held} px shown, screen ${viewport.height} px`);
    await picture(page, testInfo, `${screen}-2-open`);

    connection.route.send(
      JSON.stringify([
        'room_state',
        [],
        {
          room: { dbref: '#2', name: 'Quiet courtyard', description: 'Rain rests on the stones.' },
          characters: [],
          objects: [],
          exits: [],
          scene: null,
        },
      ])
    );
    await expect(tradeWindow).toContainText('Nyx is not here.');
    await picture(page, testInfo, `${screen}-3-away`);
  });
}
