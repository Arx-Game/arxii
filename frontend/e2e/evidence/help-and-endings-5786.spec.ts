import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures of what #5786 and #5686 changed on screen, against fixtures: the ways to help on
 * the card of a shared mission, the card after the player helped, how it ended, and the
 * mission journal with the closing text while the mission waits for its report.
 */

const ENTRY = {
  instance_id: 7,
  template_name: '[PLACEHOLDER] The Broken Weir',
  status: 'active',
  current_node_key: 'weir',
  is_contract_holder: false,
  deeds: [],
  summary: '[PLACEHOLDER] The weir broke in the night.',
  epilogue: '',
  current_node_flavor: '',
  compass_rooms: [],
  compass_anywhere: true,
  pending_invites: [],
  participant_count: 3,
  tale: null,
  can_tell_tale: false,
  last_unseen_count: 0,
};

const CLOSING = '[PLACEHOLDER] The weir will be mended. The clerk wants to hear of it.';

const OPTION = {
  option_id: 31,
  approach_id: null,
  label: '[PLACEHOLDER] Wade across',
  kind: 'branch',
  check_type_name: null,
  base_risk: 0,
  reasons: [],
  rolls_check: false,
  feeds: [],
  check_card: null,
};

const result = (success_level: number, name: string, chance_percent: number, label?: string) => ({
  success_level,
  name,
  chance_percent,
  can_kill: false,
  outcomes: label ? [{ label, hidden: false, can_kill: false, weight_percent: 100 }] : [],
});

const ROPE = {
  source_kind: 'gem',
  source_id: 9,
  label: '[PLACEHOLDER] Hold the rope',
  flavor: '',
  casts: '',
  check_card: {
    check_name: 'Athletics',
    difficulty_word: 'Hard',
    rank_gap: -1,
    can_kill: false,
    results: [result(1, 'Success', 55), result(-1, 'Failure', 45, '[PLACEHOLDER] Soaked')],
    modifiers: [],
  },
};

const member = (participant_id: number, character_name: string, answer: string) => ({
  participant_id,
  character_name,
  answer,
});

const PICKING = {
  instance_id: 7,
  node_key: 'weir',
  flavor_text: '[PLACEHOLDER] The river is over the stones.',
  conflict_mode: 'group_vote',
  phase: 'pick',
  options: [OPTION],
  members: [
    member(1, CHARACTER.name, 'none'),
    member(2, 'Nyx', 'picked'),
    member(3, 'Wren', 'none'),
  ],
  asks_reader: true,
  support_moves: [ROPE, { rumor_text: '[PLACEHOLDER] An old ford is spoken of.' }],
  declared_supports: [],
  expires_at: null,
  is_paused: false,
  track: null,
};

const HELPED = {
  ...PICKING,
  members: [member(1, CHARACTER.name, 'helped'), ...PICKING.members.slice(1)],
  asks_reader: false,
  support_moves: [],
  declared_supports: [
    {
      participant_id: 1,
      character_name: CHARACTER.name,
      label: ROPE.label,
      outcome_name: 'Success',
    },
  ],
};

const ENDED = {
  instance_id: 7,
  outcome_name: null,
  story_text: '[PLACEHOLDER] The water takes your boots and gives you the far bank.',
  is_terminal: true,
  next_beat: null,
  epilogue: CLOSING,
  invocation: null,
  check_line: null,
};

/** The mission as the server tells it: before the help, after it, and once `end` is called. */
async function mockMission(page: Page, picking: object = PICKING): Promise<() => void> {
  let helped = false;
  let ended = false;
  await page.route('**/api/missions/journal/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/journal/')) {
      const entry = ended ? { ...ENTRY, status: 'resolved', epilogue: CLOSING } : ENTRY;
      await route.fulfill({ json: { count: 1, next: null, previous: null, results: [entry] } });
    } else if (path.endsWith('/7/support/')) {
      expect(route.request().postDataJSON()).toEqual({ source_kind: 'gem', source_id: 9 });
      helped = true;
      await route.fulfill({ json: { group_beat: HELPED, resolved: null } });
    } else if (path.endsWith('/7/group-beat/')) {
      const group_beat = helped ? HELPED : picking;
      await route.fulfill({
        json: ended ? { group_beat: null, resolved: ENDED } : { group_beat, resolved: null },
      });
    } else if (path.endsWith('/7/beat/')) {
      const { flavor_text, node_key, options } = PICKING;
      const beat = { instance_id: 7, node_key, flavor_text, options, is_paused: false };
      await route.fulfill({ json: { ...beat, template_name: ENTRY.template_name, track: null } });
    } else {
      await route.fulfill({ json: [] });
    }
  });
  return () => {
    ended = true;
  };
}

test('a player helps from the group card, and reads how the mission ended', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  await mockRestRoutes(page);
  const end = await mockMission(page);
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.getByRole('button', { name: /The Broken Weir/ }).click();
  const card = page.getByTestId('group-beat-card');
  await expect(card.getByTestId('group-beat-support')).toContainText('Help instead');
  await expect(card.getByTestId('group-beat-participants')).toContainText('Wren: no pick yet');
  await page.screenshot({ path: info.outputPath('01-ways-to-help.png') });

  await card.getByRole('button', { name: /Hold the rope/ }).click();
  await expect(card.getByTestId('group-beat-help-given')).toContainText('Help from Tehom');
  await expect(card.getByRole('button', { name: /Wade across/ })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('02-help-given.png') });

  end();
  await expect(page.getByText(CLOSING)).toBeVisible({ timeout: 15_000 });
  await page.screenshot({ path: info.outputPath('03-how-it-ended.png') });

  // The journal page opens for an account that has a character.
  await page.route('**/api/user/', (route) =>
    route.fulfill({
      json: {
        id: 1,
        username: 'test-player',
        display_name: 'Test player',
        email: '',
        email_verified: true,
        is_staff: false,
        is_gm: false,
        available_characters: [CHARACTER],
        pending_applications: [],
        selected_entry_id: 1,
        selected_entry: CHARACTER,
      },
    })
  );
  await page.goto('/missions/journal');
  await expect(page.getByText('Awaiting report')).toBeVisible();
  await expect(page.getByText(CLOSING)).toBeVisible();
  await page.screenshot({ path: info.outputPath('04-journal-awaiting-report.png') });
});

test('a mission that goes on in another place says so on its card', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  await mockRestRoutes(page);
  await mockMission(page, { ...PICKING, options: [], support_moves: [] });
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.getByRole('button', { name: /The Broken Weir/ }).click();
  await expect(page.getByTestId('group-beat-not-here')).toHaveText(
    'There is nothing to do here. This mission goes on in another place.'
  );
  await page.screenshot({ path: info.outputPath('05-nothing-to-do-here.png') });
});
