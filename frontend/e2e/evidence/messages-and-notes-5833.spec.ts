import { expect, test } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';
import { ENTRY_ID, GROWTH_ANSWERS, listOf, open } from '../support/sheetHarness';

/**
 * Pictures for #5833: who a story message is from, the "View story" link, and GM notes signed
 * with a name. Made-up rows; what the real server answers is shown in
 * `test_messages_and_gm_notes_journeys.py`.
 */

const delivery = (id: number, body: string, over: object) => ({
  id,
  message: {
    id,
    body,
    category: 'story',
    sent_by_person: false,
    related_story: null,
    sent_at: '2026-12-20T19:00:00Z',
    ...over,
  },
  can_open_story: false,
  delivered_at: '2026-12-20T19:00:00Z',
  acknowledged_at: null,
});

test('a story message says who it is from and links to its story', async ({ page }, info) => {
  await open(page, `/characters/${ENTRY_ID}?section=growth#messages`, {
    ...GROWTH_ANSWERS,
    '/api/narrative/my-messages/': listOf([
      {
        ...delivery(1, 'No game this week.', { sent_by_person: true, related_story: 7 }),
        can_open_story: true,
      },
      delivery(2, 'The bell tolled twice.', {}),
    ]),
  });

  await expect(page.getByRole('link', { name: 'View story' })).toHaveAttribute(
    'href',
    '/stories/7'
  );
  await expect(page.getByRole('region', { name: 'Messages' })).toBeInViewport();
  await page.screenshot({
    path: info.outputPath('the-messages.png'),
    animations: 'disabled',
  });
});

const STORY = {
  id: 7,
  title: 'The Lantern Debt',
  description: 'Who knocked, and what is owed.',
  owner: 'group',
  status: 'active',
  privacy: 'private',
  owners: [],
  active_gms: [],
  character_sheet: null,
  chapters_count: 0,
  created_at: '2026-12-01T12:00:00Z',
  updated_at: '2026-12-01T12:00:00Z',
  completed_at: null,
  primary_table: 12,
  progress: null,
};

test('each GM note is signed with a name', async ({ page }, info) => {
  await mockRestRoutes(page);
  const answer = (path: string, json: unknown) =>
    page.route(`**/api/${path}`, (route) => route.fulfill({ json }));
  await answer('user/', {
    id: 1,
    username: 'Marlowe',
    display_name: 'Marlowe',
    email: '',
    email_verified: true,
    last_login: null,
    can_create_characters: false,
    is_staff: false,
    is_gm: true,
    available_characters: [],
    pending_applications: [],
    selected_entry_id: null,
    selected_entry: null,
  });
  await answer('roster/entries/mine/', []);
  await answer('stories/?*', listOf([STORY]));
  await answer('stories/7/', STORY);
  await answer('narrative/story-mutes/', listOf([]));
  await answer('chapters/?*', listOf([]));
  await answer('story-notes/?*', {
    ...listOf([]),
    count: 2,
    results: [
      {
        id: 2,
        story: 7,
        author_name: 'Marlowe',
        body: 'The oil is salted.',
        created_at: '2026-12-20T19:00:00Z',
      },
      {
        id: 1,
        story: 7,
        author_name: 'Tamsin',
        body: 'The collector is her uncle.',
        created_at: '2026-12-19T19:00:00Z',
      },
    ],
  });

  await page.goto(`/stories/author/${STORY.id}`);
  await page.getByTestId('story-sidebar-item').click();
  await page.getByRole('tab', { name: 'GM Notes' }).click();
  await expect(page.getByText('Tamsin', { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('the-gm-notes.png'), animations: 'disabled' });
});
