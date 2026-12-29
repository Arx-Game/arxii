import { expect, test } from '@playwright/test';

import { makeThread } from '../../src/test/utils/threadFixtures';
import { listOf, open, SHEET_ID } from '../support/sheetHarness';

/**
 * Regression for #6072.
 * Review evidence: the Threads page lists only the browsing character's threads. The stand-in
 * server narrows by `owner` as the real one does, and sends the whole account's list without it.
 */
const SUMMARY = {
  balances: [],
  ready_thread_ids: [],
  near_xp_lock_thread_ids: [],
  blocked_thread_ids: [],
  weaving_eligibility: {},
  weavable_traits: [],
  weavable_techniques: [],
  weavable_relationship_type_ids: [],
};

const THREADS = [
  makeThread({ id: 1, owner: SHEET_ID, name: 'Own Thread' }),
  makeThread({ id: 2, owner: SHEET_ID + 1, name: 'Second Character Thread' }),
];

test("the Threads page leaves out another character's threads", async ({ page }, testInfo) => {
  await open(page, '/threads', { '/api/magic/thread-hub-summary/': SUMMARY });
  await page.route('**/api/magic/threads/**', (route) => {
    const owner = new URL(route.request().url()).searchParams.get('owner');
    return route.fulfill({
      json: listOf(THREADS.filter((thread) => owner === null || String(thread.owner) === owner)),
    });
  });
  await page.reload();
  await expect(page.getByText('Own Thread')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('threads-one-character.png') });
  await expect(page.getByText('Second Character Thread')).toHaveCount(0);
});
