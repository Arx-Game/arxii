import { expect, test, type Page } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures of what #5780 changed on screen, against fixtures: the card of a mission that
 * several players share, reached from a page that still showed one player's card, and the
 * mission journal of a player without a character.
 */

const ENTRY = {
  instance_id: 7,
  template_name: '[PLACEHOLDER] The Broken Weir',
  status: 'active',
  current_node_key: 'weir',
  is_contract_holder: false,
  deeds: [],
  summary: '',
  epilogue: '',
  current_node_flavor: '',
  compass_rooms: [],
  compass_anywhere: true,
  pending_invites: [],
  participant_count: 1,
  tale: null,
  can_tell_tale: false,
  last_unseen_count: 0,
};

const option = (option_id: number, label: string) => ({
  option_id,
  approach_id: null,
  label,
  kind: 'branch',
  check_type_name: null,
  base_risk: 0,
  reasons: [],
  rolls_check: false,
  feeds: [],
  check_card: null,
});

const OPTIONS = [
  option(31, '[PLACEHOLDER] Wade across'),
  option(32, '[PLACEHOLDER] Call the ferryman'),
];

const REFUSAL = "Mission #7 is a group decision — use 'mission pick 7 option=<n>'";

/** A friend joins the mission when `join` is called; the server then refuses a lone choice. */
async function mockSharedMission(page: Page): Promise<() => void> {
  let joined = false;
  await page.route('**/api/missions/journal/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    const beat = { instance_id: 7, node_key: 'weir', flavor_text: '', is_paused: false };
    if (path.endsWith('/journal/')) {
      const results = [{ ...ENTRY, participant_count: joined ? 2 : 1 }];
      await route.fulfill({ json: { count: 1, next: null, previous: null, results } });
    } else if (path.endsWith('/7/beat/')) {
      await route.fulfill({
        json: { ...beat, template_name: ENTRY.template_name, options: OPTIONS, track: null },
      });
    } else if (path.endsWith('/7/resolve/')) {
      await route.fulfill({ status: 400, json: [REFUSAL] });
    } else if (path.endsWith('/7/group-beat/')) {
      const group_beat = {
        ...beat,
        conflict_mode: 'group_vote',
        phase: 'vote',
        options: OPTIONS,
        members: [
          { participant_id: 1, character_name: CHARACTER.name, answer: 'picked', is_reader: true },
          { participant_id: 2, character_name: 'Nyx', answer: 'picked', is_reader: false },
        ],
        asks_reader: true,
        support_moves: [],
        declared_supports: [],
        expires_at: null,
        track: null,
      };
      await route.fulfill({ json: { group_beat, resolved: null } });
    } else {
      await route.fulfill({ json: [] });
    }
  });
  return () => {
    joined = true;
  };
}

test('a choice for the whole group is refused, and the group card takes its place', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  const join = await mockSharedMission(page);
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.getByRole('button', { name: /The Broken Weir/ }).click();
  await expect(page.getByTestId('beat-card')).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-one-player.png') });

  join();
  await page.getByRole('button', { name: /Wade across/ }).click();
  const card = page.getByTestId('group-beat-card');
  await expect(card).toBeVisible();
  await expect(card.getByTestId('group-beat-options').getByRole('button')).toHaveText([
    /Wade across/,
    /Call the ferryman/,
  ]);
  await expect(page.getByTestId('beat-card')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('02-the-group-votes.png') });
});

test('the mission journal of a player without a character', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await mockRestRoutes(page);
  await page.goto('/missions/journal');
  await expect(page.getByRole('link', { name: 'Browse the roster' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Create a character' })).toBeVisible();
  await expect(page.getByText("Couldn't load your journal.")).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('03-journal-without-a-character.png') });
});
