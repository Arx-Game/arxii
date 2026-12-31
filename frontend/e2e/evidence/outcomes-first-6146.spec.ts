import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes } from '../support/gameHarness';

/**
 * Review evidence for #6146: a GM decides a story's outcomes before it is played. A new beat asks
 * what is at stake and what a win and a loss lead to, a beat without them is marked, and the story
 * can be marked as non-lethal, which its players see.
 *
 * The answers are given here; that the server gives them is shown by
 * `src/integration_tests/test_story_outcomes_journeys.py`.
 */
const AT = '2026-12-01T12:00:00Z';
const STAMPS = { created_at: AT, updated_at: AT };
const EPISODE = {
  ...STAMPS,
  id: 71,
  chapter: 70,
  title: 'The First Knock',
  description: '',
  order: 1,
  scenes_count: 0,
  routing_problems: [],
};
const BEAT = {
  id: 72,
  episode: 71,
  story_id: 7,
  predicate_type: 'outcome_tier',
  outcome: 'unsatisfied',
  visibility: 'hinted',
  internal_description: 'The collector comes back with friends',
  order: 1,
  risk: 'moderate',
  can_mark: false,
  outcomes_unwritten: true,
};
const pageOf = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

async function signInAsTheGM(page: Page): Promise<void> {
  const story = {
    ...STAMPS,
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
    completed_at: null,
    primary_table: 12,
    progress: null,
    is_non_lethal: false,
  };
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
  await answer('gm/profiles/mine/', {
    id: 3,
    level: 'gm',
    level_display: 'GM',
    max_beat_risk: 'moderate',
    allow_custom_stakes: true,
  });
  await answer('roster/entries/mine/', []);
  await answer('stories/?*', pageOf([story]));
  await answer('stories/7/', story);
  await page.route('**/api/stories/7/set-non-lethal/', (route) => {
    story.is_non_lethal = route.request().postDataJSON().is_non_lethal;
    return route.fulfill({ json: story });
  });
  await answer('stories/7/log/', { entries: [] });
  await answer('stories/my-active/', {
    character_stories: [],
    group_stories: [],
    global_stories: [],
  });
  await answer('narrative/story-mutes/', pageOf([]));
  await answer('chapters/?*', pageOf([{ ...EPISODE, id: 70, story: 7, title: 'Debts' }]));
  await answer('episodes/?*', pageOf([EPISODE]));
  await answer('beats/?*', pageOf([BEAT]));
  await answer('transitions/?*', pageOf([]));
}

test('a GM writes the outcomes first and may mark a story as non-lethal', async ({
  page,
}, testInfo) => {
  await signInAsTheGM(page);
  await page.goto('/stories/author/7');
  await page.getByTestId('story-sidebar-item').click();
  await page.getByRole('button', { name: /^The First Knock/ }).click();
  await expect(page.getByText('Outcomes not written')).toBeVisible();

  await page.getByRole('button', { name: 'Beat', exact: true }).click();
  await page.getByLabel(/what is at stake/i).fill('The Lantern itself');
  await page.getByLabel('If the players win').fill('The collector leaves town.');
  await page.getByLabel('If the players lose').fill('The Lantern changes hands.');
  await page.waitForTimeout(500); // the dialog fades in
  await page.screenshot({ path: testInfo.outputPath('outcomes-in-a-new-beat.png') });
  await page.keyboard.press('Escape');

  const choice = page.getByRole('switch', { name: /non-lethal/i });
  await choice.click();
  await expect(choice).toBeChecked();
  await page.waitForTimeout(500); // the switch slides over
  await page.screenshot({ path: testInfo.outputPath('story-marked-non-lethal.png') });

  await page.goto('/stories/7');
  await expect(page.getByText('Non-lethal', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('players-see-non-lethal.png') });
});
