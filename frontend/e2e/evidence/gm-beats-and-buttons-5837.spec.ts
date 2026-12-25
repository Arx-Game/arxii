import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5837: the GM table's buttons, the question before a story is removed,
 * the participant counts on Browse Stories, "Send OOC notice" for those who may send one, and
 * the sentence for a second offer. The production build, with prepared data.
 */

const TABLE = {
  id: 1,
  gm: 10,
  gm_username: 'Ravenna',
  name: "Ravenna's Table",
  description: '',
  status: 'active',
  created_at: '2026-01-01T00:00:00Z',
  archived_at: null,
  member_count: 2,
  story_count: 1,
  viewer_role: 'gm',
  viewer_memberships: [],
};

const listed = (id: number, title: string, participants_count: number) => ({
  id,
  title,
  status: 'active',
  privacy: 'public',
  owner: 'group',
  scope: 'table',
  owners_count: 0,
  active_gms_count: 0,
  participants_count,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
});

const story = (overrides: object) => ({
  id: 1,
  title: 'The Ashfall Gate',
  description: '',
  status: 'active',
  privacy: 'public',
  owner: 'group',
  owners: [],
  active_gms: [],
  character_sheet: null,
  tenure_id: null,
  primary_table: 1,
  chapters_count: 1,
  progress: null,
  can_send_ooc: false,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  completed_at: null,
  ...overrides,
});

const page_of = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** Answers the given paths; `mockRestRoutes` answers the rest. */
async function answer(page: Page, answers: Record<string, unknown>) {
  await mockRestRoutes(page);
  await page.route('**/api/**', async (route) => {
    const body = answers[new URL(route.request().url()).pathname];
    if (body === undefined) await route.fallback();
    else await route.fulfill({ json: body });
  });
}

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
});

test('a GM sees no Archive and is asked before a story is removed', async ({ page }, testInfo) => {
  await answer(page, {
    '/api/gm/tables/1/': TABLE,
    '/api/stories/': page_of([listed(1, 'The Ashfall Gate', 2)]),
  });
  await page.goto('/tables/1');
  await expect(page.getByRole('button', { name: 'Invite' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Archive' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('table-as-gm.png') });

  await page.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('The story will have no GM.');
  await page.screenshot({ path: testInfo.outputPath('remove-story.png'), animations: 'disabled' });
});

test('Browse Stories prints each count', async ({ page }, testInfo) => {
  await answer(page, {
    '/api/stories/': page_of([listed(1, 'The Ashfall Gate', 2), listed(2, 'The Old Road', 0)]),
  });
  await page.goto('/stories/browse');
  await expect(page.getByText('2 participants')).toBeVisible();
  await expect(page.getByText('0 participants')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('browse-counts.png') });
});

for (const [who, canSend] of [
  ['the Lead GM', true],
  ['a member', false],
] as const) {
  test(`the story page as ${who}`, async ({ page }, testInfo) => {
    await answer(page, { '/api/stories/1/': story({ can_send_ooc: canSend }) });
    await page.goto('/stories/1');
    await expect(page.getByRole('heading', { name: 'The Ashfall Gate' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Send OOC notice' })).toHaveCount(
      canSend ? 1 : 0
    );
    await page.screenshot({ path: testInfo.outputPath(`story-can-send-${canSend}.png`) });
  });
}

test('a second offer to the same GM says one is waiting', async ({ page }, testInfo) => {
  const errand = story({
    id: 3,
    title: "Wick's Errand",
    owner: 'character',
    primary_table: null,
  });
  await answer(page, {
    '/api/stories/3/': errand,
    '/api/stories/3/detach-from-table/': errand,
    '/api/stories/my-active/': {
      character_stories: [
        {
          story_id: 3,
          story_title: "Wick's Errand",
          owner: 'character',
          current_episode_id: null,
          current_episode_title: null,
          chapter_title: null,
          status: 'on_hold',
          status_label: 'On hold',
          progress_status: 'active',
          chapter_order: null,
          episode_order: null,
          open_session_request_id: null,
          scheduled_event_id: null,
          scheduled_real_time: null,
        },
      ],
      group_stories: [],
      global_stories: [],
    },
    '/api/gm/profiles/': page_of([{ id: 4, account_username: 'Ravenna', level: 'senior' }]),
  });
  await page.route('**/api/stories/3/offer-to-gm/', (route) =>
    route.fulfill({
      status: 400,
      json: { non_field_errors: ['An offer of this story to this GM is already waiting.'] },
    })
  );
  await page.goto('/stories/3');
  await page.getByRole('button', { name: 'Offer to a GM' }).click();
  const dialog = page.getByRole('dialog');
  const withdraw = dialog.getByRole('button', { name: 'Withdraw' });
  await expect(withdraw.or(dialog.getByTestId('gm-search-input'))).toBeVisible();
  if (await withdraw.isVisible()) await withdraw.click();
  await dialog.getByTestId('gm-search-input').fill('Rav');
  await dialog.getByTestId('gm-option-4').click();
  await dialog.getByRole('button', { name: 'Send Offer' }).click();
  await expect(dialog).toContainText('An offer of this story to this GM is already waiting.');
  await page.screenshot({
    path: testInfo.outputPath('second-offer.png'),
    animations: 'disabled',
  });
});
