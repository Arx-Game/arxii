import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #5764: what a GM sees of a story they took on. On the author page a beat that
 * players are in is not deleted, and the page says why. On the story page a section that did not
 * load says so in its place, and the rest still shows.
 *
 * The answers are given here; that the server gives them is shown by
 * `src/integration_tests/test_running_a_story_journeys.py`.
 */
const REFUSAL = 'This was already played, so it stays in the story.';

const PROGRESS = {
  story_id: 7,
  story_title: 'The Lantern Debt',
  owner: 'group',
  current_episode_id: 71,
  current_episode_title: 'The First Knock',
  chapter_title: 'Debts',
  chapter_order: 1,
  episode_order: 1,
  status: 'waiting_on_beats',
  status_label: 'Waiting on beats',
  progress_status: 'active',
  open_session_request_id: null,
  scheduled_event_id: null,
  scheduled_real_time: null,
};

const STORY = {
  id: 7,
  title: 'The Lantern Debt',
  description: 'Who knocked, and what the Ash Compact owes.',
  owner: 'group',
  status: 'active',
  privacy: 'private',
  owners: [],
  active_gms: [],
  character_sheet: null,
  tenure_id: null,
  chapters_count: 1,
  created_at: '2026-12-01T12:00:00Z',
  updated_at: '2026-12-01T12:00:00Z',
  completed_at: null,
  primary_table: 12,
  progress: PROGRESS,
};

const EPISODE = {
  id: 71,
  chapter: 70,
  title: 'The First Knock',
  description: 'A collector stands at the door of the Lantern.',
  order: 1,
  scenes_count: 0,
  routing_problems: [],
  created_at: '2026-12-01T12:00:00Z',
  updated_at: '2026-12-01T12:00:00Z',
};

const BEAT = {
  id: 72,
  episode: 71,
  episode_title: 'The First Knock',
  chapter_title: 'Debts',
  story_id: 7,
  story_title: 'The Lantern Debt',
  predicate_type: 'gm_marked',
  outcome: 'unsatisfied',
  visibility: 'hinted',
  internal_description: 'The collector is paid or turned away',
  player_hint: 'Who sent the collector',
  player_resolution_text: '',
  order: 1,
  risk: 'none',
  can_mark: true,
};

const pageOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

/** Marlowe runs the story; players are in its one beat, and the story's log does not load. */
async function signInAsTheGM(page: Page): Promise<void> {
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
  await answer('stories/?*', pageOf([STORY]));
  await answer('stories/7/', STORY);
  await answer('stories/my-active/', {
    character_stories: [],
    group_stories: [],
    global_stories: [],
  });
  await answer('narrative/story-mutes/', pageOf([]));
  await answer('chapters/?*', pageOf([{ ...EPISODE, id: 70, story: 7, title: 'Debts' }]));
  await answer('episodes/', pageOf([EPISODE]));
  await answer('episodes/?*', pageOf([EPISODE]));
  await answer('episodes/71/', EPISODE);
  await answer('beats/?*', pageOf([BEAT]));
  await answer('transitions/?*', pageOf([]));
  await answer('aggregate-beat-contributions/', pageOf([]));
  await page.route('**/api/beats/72/', (route) =>
    route.request().method() === 'DELETE'
      ? route.fulfill({ status: 400, json: [REFUSAL] })
      : route.fulfill({ json: BEAT })
  );
  await page.route('**/api/stories/7/log/', (route) =>
    route.fulfill({ status: 500, json: { detail: 'Not provided by this fixture.' } })
  );
}

for (const [name, size] of [
  ['wide', { width: 1280, height: 900 }],
  ['phone', { width: 390, height: 844 }],
] as const) {
  test.describe(`a story its GM took on, ${name} screen`, () => {
    test.use({ viewport: size });
    test.beforeEach(({ page }) => signInAsTheGM(page));

    test('a beat that players are in is not deleted', async ({ page }, testInfo) => {
      await page.goto(`/stories/author/${STORY.id}`);
      await page.getByTestId('story-sidebar-item').click();
      await page.getByRole('button', { name: /^The First Knock/ }).click();
      await page.getByRole('button', { name: 'Delete Beat' }).click();
      await page
        .getByRole('alertdialog')
        .getByRole('button', { name: 'Delete', exact: true })
        .click();

      await expect(page.getByText(REFUSAL)).toBeVisible();
      await expect(page.getByTestId('beat-row-author')).toBeVisible();
      await expect(page.getByRole('alertdialog')).toHaveCount(0);
      await page.screenshot({ path: testInfo.outputPath(`beat-not-deleted-${name}.png`) });
    });

    test('a section that did not load', async ({ page }, testInfo) => {
      await page.goto(`/stories/${STORY.id}`);

      await expect(page.getByText('This part did not load.')).toBeVisible({ timeout: 20_000 });
      await expect(page.getByRole('heading', { name: STORY.title })).toBeVisible();
      await expect(page.getByText('Who sent the collector')).toBeVisible();
      await page.screenshot({
        path: testInfo.outputPath(`section-not-loaded-${name}.png`),
        fullPage: true,
      });
    });
  });
}
