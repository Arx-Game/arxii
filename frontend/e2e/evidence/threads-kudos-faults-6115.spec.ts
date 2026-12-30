import { expect, test } from '@playwright/test';

import {
  makeCharacterResonance,
  makePullPreview,
  makeThread,
  makeThreadHubSummary,
} from '../../src/test/utils/threadFixtures';
import { CHARACTER, mockRestRoutes, NYX, reachReadySession } from '../support/gameHarness';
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

test('04 a long target list stays on the screen, and the feed stays readable', async ({
  page,
}, info) => {
  const crowd = Array.from({ length: 30 }, (_, i) => ({ persona_id: 200 + i, name: `Lorem ${i}` }));
  const flirt = {
    backend: 'registry',
    display_name: 'Flirt',
    description: '',
    prerequisite_met: true,
    prerequisite_reasons: [],
    ref: { backend: 'registry', registry_key: 'flirt' },
    target_spec: { kind: 'persona', cardinality: 'single' },
    enhancements: [],
    action_category: 'social',
    check_card: null,
  };
  const actions = `**/api/actions/characters/${CHARACTER.character_id}`;
  await mockRestRoutes(page);
  await page.route(`${actions}/available/**`, (route) =>
    route.fulfill({ json: { count: 1, next: null, previous: null, results: [flirt] } })
  );
  await page.route(`${actions}/people-here/`, (route) =>
    route.fulfill({
      json: [{ persona_id: CHARACTER.active_persona_id, name: CHARACTER.name }, NYX, ...crowd],
    })
  );
  await page.setViewportSize({ width: 1362, height: 760 });
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Attach action' }).click();
  await page.getByRole('button', { name: 'Flirt', exact: true }).click();

  const picker = page
    .locator('[data-radix-popper-content-wrapper]')
    .filter({ hasText: 'Select target' });
  await expect(picker.getByRole('button', { name: NYX.name })).toBeVisible();
  await expect(picker.getByRole('button', { name: CHARACTER.name })).toHaveCount(0);
  const box = (await picker.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(760);
  await page.screenshot({ path: info.outputPath('04-target-list.png'), animations: 'disabled' });

  await picker.getByRole('button', { name: 'Lorem 29' }).click();
  await expect(page.getByRole('button', { name: 'Detach action' })).toContainText('Lorem 29');
  await expect(page.getByTestId('composer-footer').getByText('Effort').first()).toBeInViewport();
  const feed = (await page.locator('.play-feed-body').boundingBox())!;
  await page.screenshot({ path: info.outputPath('05-feed-stays.png'), animations: 'disabled' });
  expect(feed.height).toBeGreaterThan(200);
});
