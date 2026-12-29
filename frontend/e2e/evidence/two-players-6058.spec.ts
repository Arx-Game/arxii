import { expect, test } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures for #6058, against made-up rows: the Stories panel with an invitation to answer and
 * a mission its holder can invite to, and a ritual invitation that shows what was proposed.
 */

test('Stories shows an invitation, and lets the holder invite', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockRestRoutes(page);
  const options = [
    {
      option_id: 31,
      approach_id: null,
      label: '[PLACEHOLDER] Path A',
      kind: 'branch',
      check_type_name: null,
      base_risk: 0,
      reasons: [],
      rolls_check: false,
      feeds: [],
      check_card: null,
    },
  ];
  const entry = {
    instance_id: 7,
    template_name: '[PLACEHOLDER] The Broken Weir',
    status: 'active',
    current_node_key: 'weir',
    is_contract_holder: true,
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
  await page.route('**/api/missions/journal/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/journal/')) {
      await route.fulfill({ json: { count: 1, next: null, previous: null, results: [entry] } });
    } else if (path.endsWith('/pending-invites/')) {
      await route.fulfill({
        json: [
          {
            invite_id: 3,
            instance_id: 8,
            template_name: '[PLACEHOLDER] The Lost Ledger',
            invited_as: 'Tehom',
          },
        ],
      });
    } else if (path.endsWith('/7/beat/')) {
      await route.fulfill({
        json: {
          instance_id: 7,
          node_key: 'weir',
          flavor_text: '',
          is_paused: false,
          template_name: entry.template_name,
          options,
          track: null,
        },
      });
    } else {
      await route.fulfill({ json: [] });
    }
  });
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await expect(page.getByTestId('invite-accept-3')).toBeVisible();
  await page.getByRole('button', { name: /The Broken Weir/ }).click();
  await expect(page.getByText('Invite a companion')).toBeVisible();
  await page.screenshot({ path: info.outputPath('01-stories.png') });
});

test('a ritual invitation shows what the other player chose', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await mockRestRoutes(page);
  await page.route('**/api/magic/rituals/sessions/5/', (route) =>
    route.fulfill({
      json: {
        id: 5,
        ritual_name: 'Rite of the Soul Tether',
        participation_rule: 'BILATERAL',
        initiator_id: 99,
        initiator_name: 'Nyx',
        proposed_terms: '',
        session_kwargs: {},
        expires_at: '2027-01-05T00:00:00Z',
        created_at: '2026-12-29T00:00:00Z',
        participants: [
          { id: 1, character_id: 99, character_name: 'Nyx', state: 'ACCEPTED', responded_at: null },
          {
            id: 2,
            character_id: 18,
            character_name: 'Tehom',
            state: 'INVITED',
            responded_at: null,
          },
        ],
        session_references: [],
        participant_fields: [],
        terms: [{ label: 'Nyx', value: 'Sinner' }],
        anima_requirement: 0,
        anima_pool_total: 0,
      },
    })
  );
  await page.goto('/rituals/sessions/5');
  await expect(page.getByTestId('session-terms')).toContainText('Sinner');
  await page.screenshot({ path: info.outputPath('02-ritual-terms.png') });
});
