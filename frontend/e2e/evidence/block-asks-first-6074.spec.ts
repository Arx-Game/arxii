import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { open } from '../support/sheetHarness';

/**
 * Pictures for #6074: blocking a journal's writer warns, then asks for a reason and a tick,
 * and shows a refusal; and the lists of blocks and mutes. Made-up rows; what the real server
 * answers is shown in `test_faces_silences_and_the_floor_journeys.py`.
 */

const listOf = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

const HOBBS = {
  id: 3,
  author: 21,
  author_name: 'Hobb',
  author_persona_id: 9,
  title: 'The cog from the north',
  body: 'It came in low in the water.',
  is_public: true,
  kind: 'entry',
  response_type: null,
  parent: null,
  created_at: '2026-12-20T19:00:00Z',
  edited_at: null,
  ic_timestamp: null,
  ic_timestamp_display: null,
  tags: [],
  response_count: 0,
  posthumous_override: 'inherit',
  revealed_at: null,
  is_posthumous: false,
  about: null,
  about_persona: null,
  about_name: null,
  can_retort: true,
  is_own: false,
};

const block = (id: number, name: string, over: object) => ({
  id,
  blocker_persona: 7,
  blocked_persona: id,
  blocked_persona_name: name,
  account_level: true,
  reason: 'Threats in private messages.',
  created_at: '2026-12-20T19:00:00Z',
  pending_removal_at: null,
  ...over,
});

const REFUSAL =
  'You lifted a block on Hobb recently, so you cannot block them again until January 5. ' +
  'Until then you can mute them, or report them to staff if they are harassing you.';

async function picture(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' });
}

test('blocking a writer warns, asks why, and shows a refusal', async ({ page }, info) => {
  await open(page, '/journals', {
    '/api/journals/entries/': {
      ...listOf([HOBBS]),
      since_visit_count: 0,
      visited_at: null,
    },
    '/api/journals/entries/3/': { ...HOBBS, responses: [] },
  });
  await page.route('**/api/blocks/', (route) => route.fulfill({ status: 400, json: [REFUSAL] }));

  await page.getByText('It came in low in the water.').click();
  await page.getByRole('button', { name: 'Block writer' }).click();
  await expect(page.getByRole('heading', { name: 'Block Hobb?' })).toBeVisible();
  await picture(page, info, 'the-warning');

  await page.getByRole('button', { name: 'Continue to block' }).click();
  const confirm = page.getByRole('button', { name: 'Block', exact: true });
  await expect(confirm).toBeDisabled();
  await page.getByLabel('Reason').fill('Threats in private messages.');
  await expect(confirm).toBeDisabled();
  await page.getByRole('checkbox').check();
  await picture(page, info, 'the-reason');

  await confirm.click();
  await expect(page.getByRole('alert')).toHaveText(REFUSAL);
  await picture(page, info, 'blocked-again-too-soon');

  await page.route('**/api/blocks/', (route) =>
    route.fulfill({ status: 201, json: block(9, 'Hobb', {}) })
  );
  await confirm.click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByText('You have blocked Hobb.')).toBeVisible();
  await picture(page, info, 'blocked');
});

test('the lists of blocks and mutes name only what was named', async ({ page }, info) => {
  await open(page, '/profile/blocks', {
    '/api/blocks/': listOf([
      block(1, 'Hobb', {}),
      block(2, 'The Stag', { account_level: false }),
      block(3, 'Wat', { pending_removal_at: '2026-12-29T19:00:00Z' }),
    ]),
    '/api/mutes/': listOf([
      { id: 1, muted_persona: 4, muted_persona_name: 'Bram', mute_ic: true, mute_ooc: true },
    ]),
  });
  await expect(page.getByText('Hobb')).toBeVisible();
  await picture(page, info, 'the-blocks');
  await page.getByRole('button', { name: 'Share' }).click();
  await expect(page.getByRole('heading', { name: 'Block The Stag?' })).toBeVisible();
  await picture(page, info, 'sharing-warns-too');

  await page.goto('/profile/mutes');
  await expect(page.getByText('Bram')).toBeVisible();
  await picture(page, info, 'the-mutes');
});
