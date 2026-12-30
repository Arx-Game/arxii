import { expect, test } from '@playwright/test';

import {
  makeCharacterResonance,
  makePullPreview,
  makeThread,
  makeThreadHubSummary,
} from '../../src/test/utils/threadFixtures';
import { listOf, open, SHEET_ID } from '../support/sheetHarness';

/** Pictures for #6115, against made-up rows. Regression for #6115. */

test('01 the imbue amount can be typed', async ({ page }, info) => {
  await open(page, '/threads/1', {
    '/api/magic/threads/1/': makeThread({ owner: SHEET_ID, name: 'Lorem' }),
    '/api/magic/character-resonances/': [makeCharacterResonance({ balance: 197 })],
    '/api/magic/thread-hub-summary/': makeThreadHubSummary(),
    '/api/magic/thread-pull-preview/': makePullPreview(),
    '/api/magic/thread-perks/': {
      points: { earned: 0, spent: 0, free: 0 },
      owned: [],
      available: [],
      refund_ap_cost: 0,
    },
  });
  const amount = page.getByLabel('Amount', { exact: true });
  await amount.fill('150');
  await expect(amount).toHaveValue('150');
  await page.getByTestId('imbue-panel').scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('01-imbue-amount.png') });
});

test("02 the weave wizard lists only the character's own covenant roles", async ({
  page,
}, info) => {
  await open(page, '/threads', {
    '/api/magic/thread-hub-summary/': makeThreadHubSummary({
      weaving_eligibility: { COVENANT_ROLE: true },
    }),
  });
  // The server narrows by `character_sheet` and sends every member's roles without it.
  await page.route('**/api/covenants/character-roles/**', (route) => {
    const sheet = new URL(route.request().url()).searchParams.get('character_sheet');
    const rows = [
      { id: 1, character_sheet: SHEET_ID, covenant_role: { id: 1, name: 'Own Role' } },
      { id: 2, character_sheet: SHEET_ID + 1, covenant_role: { id: 2, name: 'Other Role' } },
    ];
    return route.fulfill({
      json: listOf(rows.filter((r) => sheet === null || String(r.character_sheet) === sheet)),
    });
  });
  await page
    .getByRole('button', { name: /^Weave New/ })
    .first()
    .click();
  await page.getByTestId('kind-button-COVENANT_ROLE').click();
  await expect(page.getByText('Own Role')).toBeVisible();
  await page.screenshot({ path: info.outputPath('02-own-roles.png') });
  await expect(page.getByText('Other Role')).toHaveCount(0);
});

test('03 the kudos dialog states the rate', async ({ page }, info) => {
  await open(page, '/xp-kudos', {
    '/api/progression/account/': {
      xp: { total_earned: 10, total_spent: 0, current_available: 10 },
      kudos: { total_earned: 1, total_claimed: 0, current_available: 1 },
      xp_transactions: [],
      kudos_transactions: [],
      claim_categories: [
        {
          id: 1,
          name: 'xp',
          display_name: 'XP',
          description: '',
          kudos_cost: 10,
          reward_amount: 5,
        },
      ],
    },
  });
  await page.getByRole('button', { name: 'Convert to XP' }).click();
  await expect(page.getByText('10 kudos give 5 XP.')).toBeVisible();
  await page.screenshot({ path: info.outputPath('03-kudos-rate.png') });
});
