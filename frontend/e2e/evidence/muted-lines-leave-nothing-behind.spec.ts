import { expect, test } from '@playwright/test';

import { CHARACTER, mockRestRoutes, reachReadySession } from '../support/gameHarness';

/** Pictures for #6088: what a mute leaves in the scene, and what the menu answers. */

const row = (id: number, persona: string, content: string, over: object = {}) => ({
  id,
  persona: { id, name: persona, thumbnail_url: '' },
  content,
  line: content && `${persona} ${content}`,
  mode: 'pose',
  timestamp: `2026-12-29T22:0${id}:00Z`,
  scene: 1,
  visibility: 'default',
  reactions: [],
  is_favorited: false,
  is_muted: false,
  pose_kind: 'standard',
  endorsee_sheet_id: 70 + id,
  endorsable_resonances: [{ id: 4, name: 'Candor' }],
  pose_endorsers: [],
  my_pose_endorsement: null,
  entry_endorsers: [],
  entry_endorsed_by_me: false,
  check_lines: [],
  receiver_persona_ids: [],
  target_persona_ids: [],
  action_links: [],
  ...over,
});

// The hardest muted pose: it names the player who muted its writer, and it carries an action.
const MUTED = row(2, 'Hobb', 'taps the table until somebody looks.', {
  target_persona_ids: [7],
  action_links: [
    {
      id: 9,
      ordering: 0,
      action_interaction: {
        id: 4,
        content: '',
        mode: 'action',
        timestamp: '2026-12-29T22:04:00Z',
      },
    },
  ],
});

test('a muted pose leaves only the divider, and a muted action keeps its row', async ({
  page,
}, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/interactions/?scene=1**', (route) =>
    route.fulfill({
      json: {
        next: null,
        previous: null,
        results: [
          row(4, 'Hobb', '', { mode: 'action', is_muted: true }),
          row(3, 'Bram', 'pours a second cup.'),
          { ...MUTED, content: '', line: '', is_muted: true },
          row(1, 'Wat', 'sits by the fire.'),
        ],
      },
    })
  );
  await page.route('**/api/interactions/2/', (route) => route.fulfill({ json: MUTED }));
  await reachReadySession(page);

  await expect(page.getByText('Show 1 hidden')).toHaveCount(2);
  await expect(page.getByTestId('pose-unit')).toHaveCount(2);
  await expect(page.getByTestId('pose-unit-action-standalone')).toContainText('Hobb');
  await expect(page.getByText('This happened to you')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('folded.png'), animations: 'disabled' });

  await page.getByText('Show 1 hidden').first().click();
  const top = async (words: RegExp) => (await page.getByText(words).first().boundingBox())!.y;
  // The list measures the row it just opened, then moves the next one down.
  await expect
    .poll(async () => (await top(/pours a second/)) - (await top(/taps the table/)))
    .toBeGreaterThan(40);
  await page.screenshot({ path: info.outputPath('shown.png'), animations: 'disabled' });
});

test('Mute answers whether it worked', async ({ page }, info) => {
  await mockRestRoutes(page);
  await page.route('**/api/interactions/?scene=1**', (route) =>
    route.fulfill({ json: { next: null, previous: null, results: [MUTED] } })
  );
  await page.route(
    `**/api/actions/characters/${CHARACTER.character_id}/personas/2/menu/`,
    (route) =>
      route.fulfill({
        json: {
          persona_id: 2,
          is_self: false,
          scene_id: 1,
          viewer_persona_id: 7,
          notice: '',
          items: [{ key: 'mute', label: 'Mute', group: 'social', available: true, reason: '' }],
          groups: [{ key: 'social', empty_state: '' }],
          scene_actions: [],
        },
      })
  );
  let fail = false;
  await page.route('**/api/mutes/', (route) =>
    fail
      ? route.fulfill({ status: 500, json: {} })
      : route.fulfill({ status: 201, json: { id: 1, muted_persona: 2 } })
  );
  await reachReadySession(page);

  const mute = async () => {
    await page.getByRole('button', { name: 'Hobb', exact: true }).click();
    await page.getByRole('menuitem', { name: 'Mute' }).click();
  };
  // Each toast is pictured once it has slid in, and the first is gone before the second.
  const answers = async (words: string, picture: string) => {
    await mute();
    const toast = page.locator('[data-sonner-toast]').filter({ hasText: words });
    await expect(toast).toHaveCSS('opacity', '1');
    await page.screenshot({ path: info.outputPath(picture), animations: 'disabled' });
    await expect(toast).toHaveCount(0, { timeout: 10_000 });
  };
  await answers('You have muted Hobb.', 'muted.png');
  fail = true;
  await answers('Failed to mute', 'failed.png');
});
