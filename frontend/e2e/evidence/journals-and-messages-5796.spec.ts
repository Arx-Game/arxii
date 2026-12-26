import { expect, test, type Page, type TestInfo } from '@playwright/test';

import { ENTRY_ID, GROWTH_ANSWERS, listOf, MINE, open, SHEET_ID } from '../support/sheetHarness';

/**
 * Pictures for #5796: the Hall's row for story messages, the sheet it opens with a second
 * page added below, a Praise read under its entry, and a refused letter. Made-up rows; what
 * the real server answers is shown in `test_journals_and_story_messages_journeys.py`.
 */

const delivery = (id: number, body: string) => ({
  id,
  message: {
    id,
    body,
    category: 'story',
    sent_by_person: false,
    related_story: null,
    sent_at: '2026-12-20T19:00:00Z',
  },
  can_open_story: false,
  delivered_at: '2026-12-20T19:00:00Z',
  acknowledged_at: null,
});

const entry = (over: object) => ({
  id: 3,
  author: SHEET_ID,
  author_name: MINE.name,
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
  tags: [{ id: 1, name: 'harbour' }],
  response_count: 1,
  posthumous_override: 'inherit',
  revealed_at: null,
  is_posthumous: false,
  about: null,
  about_persona: null,
  about_name: null,
  can_retort: false,
  is_own: true,
  ...over,
});

const PRAISE = entry({
  id: 4,
  author: 21,
  author_name: 'Hobb',
  title: 'Well counted',
  body: 'Someone had to say it.',
  response_type: 'praise',
  parent: 3,
  tags: [],
  response_count: 0,
  is_own: false,
});

async function picture(page: Page, info: TestInfo, name: string) {
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
    animations: 'disabled',
  });
}

test('the Hall row opens the messages, and more are added below', async ({ page }, info) => {
  await open(page, '/', {
    ...GROWTH_ANSWERS,
    '/api/roster/entries/mine/': [
      { ...MINE, unread_narrative_count: 2, unread_direct: 0, has_ambient_unread: false },
    ],
    '/api/roster/mail/': listOf([]),
    '/api/roster/mail/unread-count/': { count: 0 },
    '/api/narrative/gemits/': listOf([]),
    '/api/events/invitations/': listOf([]),
    '/api/events/': listOf([]),
    '/api/clock/': null,
    '/api/weather/conditions/': null,
    '/api/downtime/next/': null,
  });
  await page.route('**/api/narrative/my-messages/**', (route) => {
    const second = new URL(route.request().url()).searchParams.get('page') === '2';
    return route.fulfill({
      json: {
        count: 2,
        next: second ? null : 'more',
        previous: null,
        results: [
          second ? delivery(2, 'The bell tolled twice.') : delivery(1, 'A light on the water.'),
        ],
      },
    });
  });

  const row = page.getByRole('link', { name: 'Story messages', exact: true });
  await expect(row).toBeVisible();
  await picture(page, info, 'the-hall-row');

  await row.click();
  await expect(page.getByRole('heading', { name: 'Messages' })).toBeInViewport();
  await page.getByRole('button', { name: /load more/i }).click();
  await expect(page.getByText('The bell tolled twice.')).toBeVisible();
  await expect(page.getByText('A light on the water.')).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/characters/${ENTRY_ID}\\?section=growth#messages`));
  await picture(page, info, 'the-messages-on-the-sheet');
});

test('a Praise is read under its entry', async ({ page }, info) => {
  await open(page, '/journals', {
    '/api/journals/entries/': {
      count: 1,
      next: null,
      previous: null,
      results: [entry({})],
      since_visit_count: 0,
      visited_at: null,
    },
    '/api/journals/entries/3/': { ...entry({}), responses: [PRAISE] },
  });

  await page.getByText('It came in low in the water.').click();
  await expect(page.getByText('Well counted')).toBeVisible();
  await picture(page, info, 'a-praise-under-its-entry');
});

test('a refused letter says why', async ({ page }, info) => {
  await open(page, '/profile/mail', {
    '/api/roster/mail/': { count: 0, next: null, previous: null, results: [] },
    '/api/roster/mail/unread-count/': { count: 0 },
    '/api/roster/tenures/': {
      count: 1,
      next: null,
      previous: null,
      results: [{ id: 5, display_name: '1st player of Hobb' }],
    },
    '/api/roster/tenures/mine/': [{ id: 6, display_name: `1st player of ${MINE.name}` }],
  });
  await page.route('**/api/roster/mail/', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 400, json: { subject: ['This field may not be blank.'] } })
      : route.fallback()
  );

  await page.getByPlaceholder('Search character').fill('Hobb');
  await page.getByText('1st player of Hobb').click();
  await page.getByRole('combobox').click();
  await page.getByRole('option', { name: new RegExp(MINE.name) }).click();
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText('subject: This field may not be blank.')).toBeVisible();
  await picture(page, info, 'a-refused-letter');
});
