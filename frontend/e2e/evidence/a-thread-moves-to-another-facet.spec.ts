import { expect, test } from '@playwright/test';

import {
  makeCharacterResonance,
  makePullPreview,
  makeThread,
  makeThreadHubSummary,
} from '../../src/test/utils/threadFixtures';
import { open, SHEET_ID } from '../support/sheetHarness';

/**
 * Pictures for #6164: moving a thread to another facet, with its price. Made-up rows; what the
 * real server answers is shown in `test_a_thread_moves_to_another_facet_journeys.py`.
 */

/** The server's own line, as its journey reads it (`test_a_level_20_thread_costs_1000_gold_to_move`). */
const REFUSAL = 'Moving this thread costs 1000g, more than you have.';

test('a thread is moved to another facet for gold', async ({ page }, testInfo) => {
  await open(page, '/threads/1', {
    '/api/magic/threads/1/': makeThread({
      owner: SHEET_ID,
      name: 'Lorem',
      target_kind: 'FACET',
      level: 20,
      move_cost: 100000,
    }),
    '/api/magic/facets/': [
      { id: 7, name: 'Raven' },
      { id: 8, name: 'Wolf' },
    ],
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
  const sent: unknown[] = [];
  let refuse = true;
  await page.route('**/api/magic/threads/1/move/', (route) => {
    sent.push(route.request().postDataJSON());
    if (refuse) {
      refuse = false;
      return route.fulfill({ status: 400, json: { detail: REFUSAL } });
    }
    return route.fulfill({ json: makeThread({ owner: SHEET_ID, target_kind: 'FACET' }) });
  });

  await page.getByRole('button', { name: 'Move to another facet' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByTestId('move-thread-cost')).toHaveText('Cost 1,000g');
  await dialog.getByRole('button', { name: 'Choose a facet' }).click();
  await page.getByRole('option', { name: 'Wolf' }).click();
  await page.screenshot({ path: testInfo.outputPath('move-thread.png'), animations: 'disabled' });

  await dialog.getByRole('button', { name: 'Move thread' }).click();
  await expect(dialog.getByRole('alert')).toHaveText(REFUSAL);
  await page.screenshot({ path: testInfo.outputPath('refused.png'), animations: 'disabled' });
  await dialog.getByRole('button', { name: 'Move thread' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText('Thread moved to Wolf.')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('moved.png'), animations: 'disabled' });
  expect(sent).toEqual([{ facet: 8 }, { facet: 8 }]);
});
