import { expect, test, type Page } from '@playwright/test';

import { mockRestRoutes, reachReadySession } from '../support/gameHarness';

/**
 * Pictures of the card of a mission step that waits for an act, against fixtures: what it says
 * where the character stands in the step's place, and what it says anywhere else.
 */

const ENTRY = {
  instance_id: 7,
  template_name: '[PLACEHOLDER] First Spark',
  status: 'active',
  current_node_key: 'start',
  is_contract_holder: true,
  deeds: [],
  summary: '[PLACEHOLDER] A first mission.',
  epilogue: '',
  current_node_flavor: '',
  compass_rooms: ['[PLACEHOLDER] The Practice Yard'],
  compass_anywhere: false,
  pending_invites: [],
  participant_count: 1,
  tale: null,
  can_tell_tale: false,
  last_unseen_count: 0,
};

async function openCard(page: Page, waitsForAct: boolean, actAsked = '') {
  await page.setViewportSize({ width: 1440, height: 1100 });
  await mockRestRoutes(page);
  await page.route('**/api/missions/journal/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/journal/')) {
      await route.fulfill({ json: { count: 1, next: null, previous: null, results: [ENTRY] } });
    } else if (path.endsWith('/7/beat/')) {
      await route.fulfill({
        json: {
          instance_id: 7,
          template_name: ENTRY.template_name,
          node_key: 'start',
          flavor_text: '[PLACEHOLDER] The yard is quiet.',
          options: [],
          is_paused: false,
          track: null,
          waits_for_act: waitsForAct,
          act_asked: actAsked,
        },
      });
    } else {
      await route.fulfill({ json: [] });
    }
  });
  await reachReadySession(page);
  await page.getByRole('button', { name: 'Stories', exact: true }).click();
  await page.getByRole('button', { name: /First Spark/ }).click();
  return page.getByTestId('beat-not-here');
}

test('a step that waits for an act, in its own place', async ({ page }, info) => {
  const line = await openCard(page, true);
  await expect(line).toHaveText('This step ends when your character does what it asks.');
  await page.screenshot({ path: info.outputPath('01-waits-for-an-act.png') });
});

test('the same step, somewhere else', async ({ page }, info) => {
  const line = await openCard(page, false);
  await expect(line).toHaveText(
    'There is nothing to do here. This mission goes on in another place.'
  );
  await page.screenshot({ path: info.outputPath('02-somewhere-else.png') });
});

test('the same step, with the line staff wrote on it', async ({ page }, info) => {
  const line = await openCard(page, true, 'Lorem ipsum dolor.');
  await expect(line).toHaveText('Lorem ipsum dolor.');
  await page.screenshot({ path: info.outputPath('03-staff-line.png') });
});
