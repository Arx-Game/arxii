import { expect, test, type TestInfo } from '@playwright/test';

import { listOf, MINE, open } from '../support/sheetHarness';

/**
 * Review evidence for #6109: three pages that failed for a visitor or a player with no
 * character picked, on the production bundle with made-up rows from the server.
 */
const SCENE = {
  id: 1,
  name: 'Evening in the courtyard',
  description: '',
  date_started: '2026-12-24T10:42:10Z',
  date_finished: null,
  is_active: true,
  location: { id: 2, name: 'Quiet courtyard' },
  participants: [],
  is_owner: false,
  viewer_can_gm: false,
  viewer_can_name_tag_resonance: false,
  viewer_can_set_level: false,
  running_beat: null,
  privacy_mode: 'public',
  is_ephemeral: false,
  personas: [],
  positions: [],
  position_adjacency: [],
  position_nodes: [],
  position_edges: [],
  persona_positions: [],
  active_round: null,
  declared_risk: null,
  clock: null,
  art_url: null,
  level: null,
  beat_level: null,
  has_unseen_presence: false,
};

const picture = (info: TestInfo, name: string) => ({
  path: info.outputPath(`${name}.png`),
  animations: 'disabled' as const,
});

test('a visitor reads a public scene', async ({ page }, info) => {
  await open(page, '/scenes/1', {
    '/api/user/': null,
    '/api/scenes/1/': SCENE,
    '/api/scenes/1/highlight-reel/': { featured: null, index: [] },
    '/api/scenes/1/cast-list/': [],
    '/api/interactions/': { next: null, previous: null, results: [] },
  });
  await expect(page.getByText('Evening in the courtyard').first()).toBeVisible();
  await expect(page.getByText('Something went wrong')).toHaveCount(0);
  await page.screenshot(picture(info, 'visitor-reads-a-public-scene'));
});

test('a player with no character picked chooses one', async ({ page }, info) => {
  await open(page, '/magic/progression', {
    '/api/user/': {
      id: 1,
      username: 'ilsavet',
      display_name: 'Ilsavet',
      email: '',
      email_verified: true,
      last_login: null,
      can_create_characters: false,
      is_staff: false,
      is_gm: false,
      available_characters: [{ id: MINE.character_id, name: MINE.name }],
      pending_applications: [],
      selected_entry_id: null,
      selected_entry: null,
    },
    '/api/roster/entries/mine/': [MINE, { ...MINE, id: 2, character_id: 21, name: 'Nyx' }],
  });
  await expect(page.getByText('Choose a character')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Nyx' })).toBeVisible();
  await page.screenshot(picture(info, 'choose-a-character'));
});

test('the roster fits a phone', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, '/roster', {
    '/api/roster/rosters/': [
      { id: 1, name: 'Active', description: '', is_active: true, available_count: 1 },
      { id: 2, name: 'Available', description: '', is_active: true, available_count: 1 },
      { id: 3, name: 'Restricted', description: '', is_active: true, available_count: 1 },
      { id: 4, name: 'Inactive', description: '', is_active: true, available_count: 1 },
    ],
    '/api/roster/entries/': listOf([
      {
        id: 1,
        character: { id: 20, name: MINE.name, gender: 'Woman', galleries: [] },
        profile_picture: null,
        tenures: [],
        can_apply: false,
        fullname: MINE.name,
        quote: '',
        description: '',
      },
    ]),
  });
  await expect(page.getByRole('cell', { name: MINE.name }).first()).toBeVisible();
  await page.screenshot(picture(info, 'roster-on-a-phone'));
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
