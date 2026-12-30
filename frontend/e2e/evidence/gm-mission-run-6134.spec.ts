import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures of what #6134 changed for a mission a GM runs, against fixtures: the player is told
 * that it started, and its card waits while the fight runs; the GM picks the challenge of an
 * option.
 */

const list = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});

const GROUP_BEAT = {
  instance_id: 7,
  node_key: 'cellar',
  flavor_text: '[PLACEHOLDER] Bandits wait below.',
  is_paused: true,
  conflict_mode: 'group_vote',
  phase: 'pick',
  options: [],
  members: [],
  asks_reader: true,
  support_moves: [],
  declared_supports: [],
  expires_at: null,
  track: null,
};

test('a player is told that the mission started, and its card waits for the fight', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  await page.route('**/api/missions/journal/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/journal/')) {
      const entry = {
        instance_id: 7,
        template_name: '[PLACEHOLDER] The Cellar Job',
        status: 'active',
        current_node_key: 'cellar',
        is_contract_holder: false,
        deeds: [],
        summary: '',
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
      await route.fulfill({ json: list([entry]) });
    } else if (path.endsWith('/7/beat/')) {
      await route.fulfill({ json: { ...GROUP_BEAT, template_name: '' } });
    } else if (path.endsWith('/group-beat/')) {
      await route.fulfill({ json: { group_beat: GROUP_BEAT, resolved: null } });
    } else {
      await route.fulfill({ json: [] });
    }
  });
  const [connection] = await reachReadySession(page);
  connection.route.send(
    JSON.stringify([
      'text',
      ['The mission [PLACEHOLDER] The Cellar Job has started. It is in Stories.'],
      { type: 'narrative', category: 'story', missions_changed: true },
    ])
  );
  await expect(page.getByText(/The Cellar Job has started/)).toBeVisible();
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.getByRole('button', { name: /The Cellar Job/ }).click();
  await expect(page.getByTestId('mission-paused')).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-player-told-and-card-waits.png') });
});

test('a GM picks the challenge of an option', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page, { staff: true });
  await page.route('**/api/missions/options/9/', (route) =>
    route.fulfill({
      json: {
        id: 9,
        node: 5,
        order: 1,
        key: '',
        option_kind: 'check',
        source_kind: 'challenge',
        visibility_rule: {},
        authored_base_risk: 0,
        authored_ic_framing: '',
        challenge: 5,
        opponent_lines: [],
      },
    })
  );
  await page.route('**/api/mechanics/challenge-templates/**', (route) =>
    route.fulfill({
      json: list([
        { id: 5, name: '[PLACEHOLDER] Broken stair' },
        { id: 6, name: '[PLACEHOLDER] Locked gate' },
      ]),
    })
  );
  await page.goto('/staff/missions/1/nodes/5/options/9');
  await expect(page.getByLabel('Challenge')).toHaveText(/Broken stair/);
  await expect(page.getByLabel('Base risk')).toHaveCount(0);
  await page.getByLabel('Challenge').click();
  await expect(page.getByRole('option', { name: /Locked gate/ })).toBeVisible();
  await page.screenshot({ path: info.outputPath('02-gm-picks-the-challenge.png') });
});
